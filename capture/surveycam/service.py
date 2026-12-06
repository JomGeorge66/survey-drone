"""The capture service: ties MAVLink, camera, writer and bookkeeping together."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    from backports.zoneinfo import ZoneInfo

from pymavlink import mavutil

from . import report
from .camera import brightness, make_camera, mask_png
from .geo import battery_rest_pct, sun_elevation_deg
from .mav import MavLink
from .storage import SessionManager, Writer, append_csv

log = logging.getLogger("service")
SEV = mavutil.mavlink

IMG_HEADER = ["file", "seq", "trigger", "time_utc", "time_local", "lat", "lon", "alt_msl", "rel_alt",
              "roll", "pitch", "yaw", "heading", "groundspeed", "pose_gap_ms", "frame_delay_ms", "mode",
              "exposure_time_us", "analog_gain", "digital_gain", "white_balance_k", "sun_elev", "brightness"]
TEL_HEADER = ["time_utc", "time_local", "mode", "armed", "lat", "lon", "rel_alt", "alt_msl", "heading",
              "groundspeed", "batt_v", "batt_a", "batt_mah", "batt_pct", "batt2_v", "gps_fix", "sats", "hdop",
              "wind_dir", "wind_speed", "mission_seq", "images"]
FB_HEADER = ["time_utc", "img_idx", "lat", "lon", "alt_msl", "alt_rel", "roll", "pitch", "yaw", "completed_captures"]


GROUND_ALT_M = 2.0   # an arming that never climbed above this, never in AUTO, no photos: not a flight
LIGHT_LOW_S = 5.0    # auto-exposure at its limits this long on the ground: too dark to survey
DARK_SAMPLE = 5      # judge a flight's brightness on its first photos


def _r(v, n=7):
    return "" if v is None else round(v, n)


class Service:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.tz = ZoneInfo(cfg.get("timezone", "Asia/Kolkata"))
        self.root = Path(cfg["data_root"])
        self.sessions = SessionManager(str(self.root), cfg["session"], self.tz)
        self.cam = make_camera(cfg["camera"])
        self.writer = Writer()
        self.mav = MavLink(cfg["mavlink"], self.on_trigger, self.on_feedback)
        self.panel_rc = int(cfg["reminders"].get("panel_rc_channel", 8) or 0)
        self.mav.watch_params = ["CAM1_TYPE"] + ([f"RC{self.panel_rc}_OPTION"] if self.panel_rc else [])
        if cfg["battery"].get("set_fc_charge", True):
            self.mav.watch_params += ["BATT_MONITOR", "BATT_CAPACITY", "BATT_OPTIONS"]
        self.flight = None
        self.lock = threading.RLock()
        self.flags = set()
        self.rest_v = None
        self.connected_since = None
        self.clock_checked = False
        self._session_ready = False
        self._last_tel = 0.0
        self._last_disk = 0.0
        self._rc_hold = None
        self._swap_low = None
        self._swap_out = False
        self._swap_back = None
        self._cam_warn = 0.0
        self._reboots_seen = 0
        self._fcset_sent = None          # monotonic time of the last MAV_CMD_BATTERY_RESET, awaiting its ACK
        self._fcset_tries = 0
        self._fcset_pct = None
        self._report_lock = threading.Lock()
        self._preview = (0.0, None)
        self._mask = None                # ((width, height), PNG bytes) of the image mask
        self._light_low_since = None

    # ------------------------------------------------------------------ helpers
    def now(self):
        return datetime.now(self.tz)

    def say(self, text, sev=SEV.MAV_SEVERITY_NOTICE):
        if self.cfg["reminders"].get("enabled", True):
            self.mav.statustext(text, sev)
        else:
            log.info("(muted) %s", text)

    def free_gb(self):
        try:
            return shutil.disk_usage(self.root).free / 1e9
        except OSError:
            return -1.0

    def field_id(self):
        return self.sessions.data["field_id"] if self.sessions.data else "-"

    # ------------------------------------------------------------------ run
    def run(self):
        report.write_processing_guide(self.root)
        self.writer.start()
        self.cam.start()
        self.mav.start()
        if self.cfg["http"].get("enabled", True):
            from .web import serve
            serve(self, int(self.cfg["http"].get("port", 8080)))
        log.info("surveycam running, data in %s", self.root)
        try:
            while True:
                try:
                    self.tick()
                except Exception:
                    log.exception("tick failed")
                time.sleep(0.25)
        finally:
            log.info("stopping: closing the camera")
            self.cam.stop()

    def tick(self):
        st = self.mav.state
        now = time.monotonic()
        if not st.connected:
            self.connected_since = None
            return
        if self.connected_since is None:
            self.connected_since = now

        if self.mav.reboots != self._reboots_seen:
            self._reboots_seen = self.mav.reboots
            self._autopilot_rebooted(now)

        self._check_clock(st, now)
        if st.has_fix() and not self._session_ready and not st.armed:
            self.sessions.ensure(st.lat, st.lon, True)
            self._session_ready = True
        if not st.armed and 1.0 < st.batt_v and st.batt_a < 1.5 and now - st.batt_v_t < 2:
            self.rest_v = st.batt_v

        if st.armed and self.flight is None:
            self.start_flight()
        elif not st.armed and self.flight is not None:
            self.end_flight()

        if self.flight:
            self._flight_checks(st, now)
        if self.flight and now - self._last_tel >= 1.0 / self.cfg.get("telemetry_hz", 2):
            self._last_tel = now
            self._log_telemetry(st)

        if "ready" not in self.flags and self.cam.ok and now - self.connected_since > 3:
            self.flags.add("ready")
            self.say(f"CAM READY {self.field_id()} {self.free_gb():.0f}GB free")
        if (st.armed and not self.cam.ok) and now - self._cam_warn > 30:
            self._cam_warn = now
            self.say("CAM: CAMERA NOT WORKING - " + (self.cam.error or "")[:24], SEV.MAV_SEVERITY_CRITICAL)
        self._check_light(st, now)
        if "batt" not in self.flags and not st.armed and now - self.connected_since > 5 and self.rest_v:
            self.flags.add("batt")
            self._battery_message(self.rest_v)
        self._check_fc_camera(st)
        if not self._last_disk or now - self._last_disk > self.cfg["reminders"].get("disk_warn_every_s", 600):
            self._last_disk = now
            free = self.free_gb()
            if 0 <= free < self.cfg["storage"].get("min_free_gb", 20):
                self.say(f"CAM: DISK LOW {free:.0f} GB free", SEV.MAV_SEVERITY_WARNING)
        self._check_rc_shutdown(st, now)
        if self.cfg["battery"].get("hot_swap"):
            self._check_hot_swap(st, now)
        elif self.cfg["battery"].get("set_fc_charge", True):
            self._check_fc_charge(st, now)

    # ------------------------------------------------------------------ flights
    def start_flight(self):
        st = self.mav.state
        with self.lock:
            sdir = self.sessions.ensure(st.lat, st.lon, st.has_fix(), flight=True)
            n = self.sessions.next_flight_no()
            fdir = sdir / f"F{n:02d}"
            (fdir / "images").mkdir(parents=True, exist_ok=True)
            rec = {"n": n, "takeoff": self.now().isoformat(timespec="seconds"), "images": 0,
                   "batt_rest_v": round(self.rest_v, 2) if self.rest_v else None,
                   "batt_rest_pct": self._rest_pct(self.rest_v),
                   "mah_start": st.batt_mah, "pre_panel": self.sessions.has_pre_panel(n), "post_panel": False,
                   "sun_elev": round(sun_elevation_deg(st.lat, st.lon, datetime.now(timezone.utc)), 1) if st.has_fix() else None,
                   "geotag_gaps": 0, "home": [st.lat, st.lon]}
            self.sessions.data["flights"].append(rec)
            self.sessions.save()
            swap_before = self.sessions.state.get("swap_since_disarm", False)
            self.sessions.state["swap_since_disarm"] = False
            self.sessions.save_state()
            self.flight = {"n": n, "dir": fdir, "rec": rec, "t0": time.monotonic(), "auto_since": None,
                           "seq": 0, "warned": False, "auto_ever": False, "max_alt": 0.0,
                           "swap_before": swap_before, "exp_lock": None, "first_bright": []}
        log.info("flight F%02d started -> %s", n, fdir)
        self.sessions.event(f"F{n:02d} armed")
        if rec["pre_panel"]:
            self.say(f"CAM: F{n:02d} armed, recording")
        else:
            self.say(f"CAM: F{n:02d} - NO pre-flight panel shot!", SEV.MAV_SEVERITY_WARNING)
        if self._light_low(time.monotonic()):
            self.say(f"CAM: F{n:02d} LIGHT TOO LOW - photos dark", SEV.MAV_SEVERITY_WARNING)
            self.sessions.event(f"F{n:02d} armed in light too low for the camera (auto-exposure at its limits)")
        self.mav.request_mission(lambda items, f=self.flight: self._mission_done(f, items))

    def _mission_done(self, f, items):
        if f.get("discarded"):
            return
        if items is None:
            self.sessions.event(f"F{f['n']:02d} mission download failed")
            return
        report.write_waypoints(f["dir"] / "mission.waypoints", items)
        s = report.mission_summary(items)
        with self.lock:
            f["rec"].update(mission_items=s["items"], mission_alt_m=s["alt_m"], trigger_dist_m=s["trigger_dist_m"])
            self.sessions.grow_field(s["points"])
            self.sessions.save()
        if s["items"] and s["trigger_dist_m"] is None:
            self.say("CAM: mission has NO camera trigger cmd!", SEV.MAV_SEVERITY_WARNING)

    def end_flight(self):
        st = self.mav.state
        with self.lock:
            f, self.flight = self.flight, None
        self.cam.unlock_exposure()           # auto again for the panel shot and the next flight
        self.writer.drain(30)
        rec = f["rec"]
        if not f["auto_ever"] and rec["images"] == 0 and f["max_alt"] < GROUND_ALT_M:
            self._discard_flight(f)
            return
        with self.lock:
            rec["landing"] = self.now().isoformat(timespec="seconds")
            rec["minutes"] = round((time.monotonic() - f["t0"]) / 60.0, 1)
            rec["batt_land_v"] = round(st.batt_v, 2)
            if rec.get("mah_start") is not None and st.batt_mah:
                rec["mah_used"] = int(round(st.batt_mah - rec["mah_start"]))
            self.sessions.state["last_disarm_boot"] = self.sessions.boot
            self.sessions.state["swap_since_disarm"] = False
            self.sessions.save_state()
            self.sessions.save()
        self.sessions.event(f"F{f['n']:02d} disarmed, {rec['images']} images")
        self.say(f"CAM: F{f['n']:02d} done {rec['images']} img. Do post panel")
        threading.Thread(target=self._finalize_flight, args=(f,), daemon=True).start()

    def _discard_flight(self, f):
        """Armed and disarmed on the ground without AUTO and without photos (e.g. disarmed to take
        a forgotten pre-flight panel shot): not a flight. Drop it so the next panel shot is still
        pre_Fnn and the next arm is Fnn again."""
        n = f["n"]
        f["discarded"] = True
        with self.lock:
            fl = self.sessions.data["flights"]
            if fl and fl[-1].get("n") == n:
                fl.pop()
            self.sessions.state["swap_since_disarm"] = f["swap_before"]
            self.sessions.save_state()
            self.sessions.save()
        shutil.rmtree(f["dir"], ignore_errors=True)
        log.info("F%02d discarded: armed and disarmed on the ground", n)
        self.sessions.event(f"F{n:02d} armed and disarmed on the ground (no AUTO, no photos): not counted")
        self.say(f"CAM: disarmed on ground, F{n:02d} not used")

    def _finalize_flight(self, f):
        try:
            report.write_geo_txt(f["dir"], self.cfg["camera"].get("mount_yaw_deg", 0))
            report.exif_geotag(f["dir"], self.cam.info, self.cfg["camera"])
        except Exception:
            log.exception("finalize failed")
        self.write_reports()

    def write_reports(self):
        with self._report_lock:
            try:
                sd, data = self.sessions.dir, self.sessions.data
                if sd is None or data is None:
                    return
                report.write_session_md(sd, data, self.sessions.field(), self.cam.info, self.cam.settings)
                report.write_map_html(sd, data, self.sessions.field())
            except Exception:
                log.exception("report failed")

    def _flight_checks(self, st, now):
        f = self.flight
        f["max_alt"] = max(f["max_alt"], st.rel_alt)
        if st.mode == "AUTO":
            f["auto_ever"] = True
            f["auto_since"] = f["auto_since"] or now
            alt = f["rec"].get("mission_alt_m")
            if alt and st.rel_alt >= alt - self.cfg["camera"].get("lock_alt_margin_m", 2.0):
                self._lock_exposure(f, "at survey altitude")
            lim = self.cfg["reminders"].get("no_trigger_warn_s", 90)
            if not f["warned"] and f["rec"]["images"] == 0 and now - f["auto_since"] > lim:
                f["warned"] = True
                self.say(f"CAM: {lim}s in AUTO, no triggers! check CAM1", SEV.MAV_SEVERITY_WARNING)
        else:
            f["auto_since"] = None

    def _log_telemetry(self, st):
        f = self.flight
        t = self.now()
        append_csv(f["dir"] / "telemetry.csv", TEL_HEADER, {
            "time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "time_local": t.isoformat(timespec="milliseconds"), "mode": st.mode, "armed": int(st.armed),
            "lat": _r(st.lat), "lon": _r(st.lon), "rel_alt": _r(st.rel_alt, 2), "alt_msl": _r(st.alt_msl, 2),
            "heading": _r(st.heading, 1), "groundspeed": _r(st.groundspeed, 2), "batt_v": _r(st.batt_v, 2),
            "batt_a": _r(st.batt_a, 2), "batt_mah": _r(st.batt_mah, 0), "batt_pct": st.batt_pct,
            "batt2_v": _r(st.batt2_v, 2), "gps_fix": st.gps_fix, "sats": st.sats, "hdop": st.hdop,
            "wind_dir": _r(st.wind_dir, 0), "wind_speed": _r(st.wind_speed, 1), "mission_seq": st.mission_seq,
            "images": f["rec"]["images"]})

    # ------------------------------------------------------------------ triggers
    def on_trigger(self, t_rx, trig_no):
        """Called from the MAVLink thread for every camera trigger from the autopilot."""
        st = self.mav.state
        f = self.flight
        kind = "survey" if (st.armed and f is not None) else "panel"
        if not self.cam.ok:
            log.error("trigger %d but camera not ok: %s", trig_no, self.cam.error)
            return
        if kind == "survey":
            self._lock_exposure(f, "at the first photo")     # no-op once locked at survey altitude
        want_right = bool(self.cfg["camera"].get("save_right")) and kind == "survey"
        self.cam.request_capture(lambda fr: self._on_frame(fr, kind, t_rx, trig_no), want_right)

    def _on_frame(self, fr, kind, t_rx, trig_no):
        st = self.mav.state
        pose = self.mav.poses.at(fr.mono) or {}
        utc = datetime.fromtimestamp(fr.wall, timezone.utc)
        sun = sun_elevation_deg(pose["lat"], pose["lon"], utc) if pose.get("lat") else None
        cs = fr.settings or self.cam.settings
        mask = self.cfg["camera"].get("mask_px") or []
        bright = brightness(fr.left, mask)
        row = {"trigger": trig_no, "time_utc": utc.isoformat(timespec="milliseconds"),
               "time_local": utc.astimezone(self.tz).isoformat(timespec="milliseconds"),
               "lat": _r(pose.get("lat")), "lon": _r(pose.get("lon")), "alt_msl": _r(pose.get("alt_msl"), 2),
               "rel_alt": _r(pose.get("rel_alt"), 2), "roll": _r(pose.get("roll"), 2),
               "pitch": _r(pose.get("pitch"), 2), "yaw": _r(pose.get("yaw"), 2),
               "heading": _r(pose.get("heading"), 1), "groundspeed": _r(pose.get("groundspeed"), 2),
               "pose_gap_ms": pose.get("pose_gap_ms", ""), "frame_delay_ms": round((fr.mono - t_rx) * 1000, 1),
               "mode": st.mode, "exposure_time_us": cs.get("exposure_time_us", ""),
               "analog_gain": cs.get("analog_gain", ""), "digital_gain": cs.get("digital_gain", ""),
               "white_balance_k": cs.get("white_balance_k", ""), "sun_elev": _r(sun, 1),
               "brightness": round(bright, 1)}
        f = self.flight
        if kind == "survey" and f is not None:
            with self.lock:
                f["seq"] += 1
                k = f["seq"]
            name = f"F{f['n']:02d}_{k:04d}.tif"
            row.update(file=f"images/{name}", seq=k)
            gap = isinstance(row["pose_gap_ms"], (int, float)) and row["pose_gap_ms"] > 250
            job = {"left": fr.left, "left_path": f["dir"] / "images" / name,
                   "right": fr.right, "right_path": (f["dir"] / "images_right" / name) if fr.right is not None else None,
                   "csv_path": f["dir"] / "images.csv", "csv_header": IMG_HEADER, "csv_row": row,
                   "done": lambda j, ff=f, g=gap, b=bright: self._image_saved(ff, g, b)}
            if mask:
                job.update(mask_path=f["dir"] / "images" / f"{name[:-4]}_mask.png", mask_png=self._mask_bytes(fr.left))
        else:
            with self.lock:
                sdir = self.sessions.ensure(st.lat, st.lon, st.has_fix())
                tag = self.sessions.calibration_tag()
                idx = 1 + sum(1 for c in self.sessions.data["calibration"] if c["tag"] == tag)
                name = f"{tag}_{idx:02d}.tif"
                # reserve the slot now so rapid repeat shots get distinct names
                self.sessions.data["calibration"].append({"file": name, "tag": tag, "time": row["time_local"],
                                                          "lat": row["lat"], "lon": row["lon"],
                                                          "sun_elev": row["sun_elev"], "saved": False})
            row.update(file=f"calibration/{name}", seq=idx)
            job = {"left": fr.left, "left_path": sdir / "calibration" / name,
                   "csv_path": sdir / "calibration" / "calibration.csv", "csv_header": IMG_HEADER, "csv_row": row,
                   "done": lambda j, t=tag, nm=name, d=sdir: self._panel_saved(t, nm, d, j["csv_row"])}
        self.writer.submit(job)

    def _mask_bytes(self, img):
        h, w = img.shape[:2]
        if self._mask is None or self._mask[0] != (w, h):
            self._mask = ((w, h), mask_png(self.cfg["camera"]["mask_px"], w, h))
        return self._mask[1]

    def _image_saved(self, f, gap, bright):
        rec = f["rec"]
        judge = False
        with self.lock:
            rec["images"] += 1
            if gap:
                rec["geotag_gaps"] += 1
            if rec["images"] % 50 == 0:
                self.sessions.save()
            if len(f["first_bright"]) < DARK_SAMPLE:
                f["first_bright"].append(bright)
                judge = len(f["first_bright"]) == DARK_SAMPLE
        if judge:
            self._check_dark(f)

    def _check_dark(self, f):
        """The first photos of a flight are too dark to use: say so while the pilot can still land."""
        med = sorted(f["first_bright"])[DARK_SAMPLE // 2]
        lim = float(self.cfg["camera"].get("too_dark_mean", 40))
        if med >= lim:
            return
        with self.lock:
            f["rec"]["too_dark"] = round(med, 1)
            self.sessions.save()
        self.say(f"CAM: F{f['n']:02d} PHOTOS TOO DARK (mean {med:.0f})", SEV.MAV_SEVERITY_WARNING)
        self.sessions.event(f"F{f['n']:02d} photos too dark: the first {DARK_SAMPLE} average {med:.0f} "
                            f"of 255 (warning below {lim:.0f})")

    def _lock_exposure(self, f, why):
        """Freeze the auto-exposure for the rest of flight f; once per flight, lock_in_flight mode only."""
        with self.lock:
            if f is None or not self.cam.auto_mode or f.get("exp_lock") is not None:
                return
            f["exp_lock"] = "requested"
        n, alt = f["n"], self.mav.state.rel_alt

        def done(s):
            with self.lock:
                f["exp_lock"] = "locked" if s else "failed"
                if s:
                    f["rec"]["exposure_lock"] = {"exposure_time_us": s.get("exposure_time_us"),
                                                 "analog_gain": s.get("analog_gain"),
                                                 "digital_gain": s.get("digital_gain"),
                                                 "rel_alt_m": round(alt, 1), "when": why}
                self.sessions.save()
            if not s:
                self.say(f"CAM: F{n:02d} exposure NOT locked, on auto", SEV.MAV_SEVERITY_WARNING)
                self.sessions.event(f"F{n:02d} exposure could not be locked: its photos are on auto-exposure")
                return
            self.say(f"CAM: F{n:02d} exposure locked {report.exposure_text(s)}")
            self.sessions.event(f"F{n:02d} exposure locked {why} ({alt:.1f} m): {s.get('exposure_time_us')} us, "
                                f"analog gain {s.get('analog_gain')} mdB, digital gain {s.get('digital_gain')}")

        self.cam.lock_exposure(done)

    def _panel_saved(self, tag, name, sdir=None, row=None):
        if sdir is not None and row is not None:
            try:   # survey images are tagged at landing; a panel shot right away (it is one file)
                report.exif_geotag(Path(sdir), self.cam.info, self.cfg["camera"],
                                   rows=[{k: "" if v is None else str(v) for k, v in row.items()}])
            except Exception:
                log.exception("panel geotag failed")
        with self.lock:
            for c in self.sessions.data["calibration"]:
                if c["file"] == name:
                    c["saved"] = True
            if tag.startswith("post_F"):
                n = int(tag[6:])
                for rec in self.sessions.data["flights"]:
                    if rec["n"] == n:
                        rec["post_panel"] = True
            self.sessions.save()
        if tag.startswith("post_F"):
            self.say(f"CAM: {tag} panel saved - safe to unplug")
        else:
            self.say(f"CAM: {tag} panel saved")
        threading.Thread(target=self.write_reports, daemon=True).start()
        if tag.startswith("post_F"):
            self._follow_survey()          # a survey switch held for this shot can happen now

    def on_feedback(self, msg, t_rx):
        f = self.flight
        if f is None:
            return
        append_csv(f["dir"] / "feedback.csv", FB_HEADER, {
            "time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "img_idx": msg.img_idx,
            "lat": msg.lat / 1e7, "lon": msg.lng / 1e7, "alt_msl": msg.alt_msl, "alt_rel": msg.alt_rel,
            "roll": msg.roll, "pitch": msg.pitch, "yaw": msg.yaw,
            "completed_captures": getattr(msg, "completed_captures", "")})

    # ------------------------------------------------------------------ housekeeping
    def _check_clock(self, st, now):
        if self.clock_checked or not st.gps_unix or st.armed:
            return
        self.clock_checked = True
        gps_now = st.gps_unix + (now - st.gps_unix_rx)
        drift = time.time() - gps_now
        if abs(drift) > self.cfg["clock"].get("max_drift_s", 2.0) and self.cfg["clock"].get("set_from_gps", True):
            r = subprocess.run(["date", "-u", "-s", f"@{gps_now:.3f}"], capture_output=True, text=True)
            log.warning("system clock off by %.1f s; set from GPS: %s", drift, "ok" if r.returncode == 0 else r.stderr.strip())
            self.sessions.event(f"clock corrected by {-drift:.1f} s from GPS")

    def _light_low(self, now) -> bool:
        return self._light_low_since is not None and now - self._light_low_since >= LIGHT_LOW_S

    def _check_light(self, st, now):
        """The auto-exposure at its limits for a few seconds on the ground: photos would come out
        dark. Said once (again after the light was fine in between) and at every arming while it lasts."""
        if st.armed:
            return
        if not self.cam.light_low:
            self._light_low_since = None
            self.flags.discard("light")
            return
        self._light_low_since = self._light_low_since or now
        if self._light_low(now) and "light" not in self.flags:
            self.flags.add("light")
            self.say("CAM: LIGHT TOO LOW - photos will be dark", SEV.MAV_SEVERITY_WARNING)

    def _rest_pct(self, v):
        b = self.cfg["battery"]
        return battery_rest_pct(v or 0, b.get("cells", 0), b.get("chemistry", "liion"))

    def _battery_message(self, v):
        pct = self._rest_pct(v)
        if 0 <= pct < self.cfg["battery"].get("warn_below_pct", 90):
            self.say(f"CAM: batt {v:.1f}V rest ~{pct}% NOT FULL", SEV.MAV_SEVERITY_WARNING)
        else:
            self.say(f"CAM: batt {v:.1f}V rest ~{pct}%")
        return pct

    def fc_camera(self) -> dict:
        p = self.mav.state.params
        cam = p.get("CAM1_TYPE")
        opt = p.get(f"RC{self.panel_rc}_OPTION") if self.panel_rc else None
        return {"cam1_type": None if cam is None else int(cam), "panel_rc": self.panel_rc or None,
                "panel_rc_option": None if opt is None else int(opt)}

    def _check_fc_camera(self, st):
        """Once per autopilot boot: are its camera parameters set so that triggers reach us?"""
        if "fccam" in self.flags or st.armed:
            return
        fc = self.fc_camera()
        if fc["cam1_type"] is None or (self.panel_rc and fc["panel_rc_option"] is None):
            return
        self.flags.add("fccam")
        if fc["cam1_type"] != 5:
            self.say(f"CAM: CAM1_TYPE={fc['cam1_type']}, NO PHOTOS! set 5+reboot", SEV.MAV_SEVERITY_CRITICAL)
            self.sessions.event(f"autopilot CAM1_TYPE={fc['cam1_type']} (needs 5): it will not trigger the camera")
        if self.panel_rc and fc["panel_rc_option"] != 9:
            self.say(f"CAM: RC{self.panel_rc}_OPTION={fc['panel_rc_option']}, panel switch off (9)",
                     SEV.MAV_SEVERITY_WARNING)

    def _autopilot_rebooted(self, now):
        """The Pixhawk rebooted. Without swap power a battery swap reboots both boards, and the
        Jetson's new boot_id marks the swap. With the Jetson powered separately (bench, SITL,
        swap power) only the Pixhawk reboots, so treat a reboot while not recording as a swap:
        the next panel is pre_F(n+1), and CAM READY and the battery check repeat for the new pack."""
        if self.flight is not None:
            log.warning("autopilot rebooted during flight F%02d", self.flight["n"])
            self.sessions.event(f"F{self.flight['n']:02d} autopilot rebooted in flight")
            return
        with self.lock:
            self.sessions.state["swap_since_disarm"] = True
            self.sessions.save_state()
        self.sessions.event("autopilot rebooted while disarmed: counted as a battery swap")
        self.flags.discard("ready")
        self.flags.discard("batt")
        self.flags.discard("fccam")
        self.flags.discard("fcset")
        self._fcset_sent, self._fcset_tries = None, 0
        self.rest_v = None
        self.connected_since = now        # same settle delays as at power-up

    def _check_fc_charge(self, st, now):
        """Once per autopilot boot: if the pack on the drone is clearly emptier than the Pixhawk
        thinks, tell the Pixhawk its real charge (MAV_CMD_BATTERY_RESET).

        Without swap power the Pixhawk reboots at every swap and assumes a full pack, so with a
        partly used pack its mAh failsafes (BATT_LOW_MAH / BATT_CRT_MAH) would fire far too late.
        The charge comes from the resting voltage (the same curve as the battery message and the
        dashboard). This only ever LOWERS the Pixhawk's idea of the charge, never raises it, so it can
        only make the failsafes earlier. Disarmed only."""
        if "fcset" in self.flags or st.armed or self.flight is not None:
            return
        if self.rest_v is None or self.connected_since is None or now - self.connected_since < 8:
            return                                    # let the voltage and parameters settle
        if self._fcset_sent is not None:              # waiting for the COMMAND_ACK
            if st.batt_reset_t >= self._fcset_sent:
                ok, pct = st.batt_reset_result == 0, self._fcset_pct
                self._fcset_sent = None
                self.flags.add("fcset")
                if ok:
                    self.say(f"CAM: pack ~{pct}%: FC battery set to {pct}%")
                    self.sessions.event(f"pack not full ({self.rest_v:.2f} V, ~{pct}%): "
                                        f"autopilot battery set to {pct}% (mAh failsafes now count from there)")
                else:
                    self.say(f"CAM: FC refused batt {pct}%: low-batt RTL LATE", SEV.MAV_SEVERITY_WARNING)
                    self.sessions.event(f"autopilot refused battery reset to {pct}% "
                                        f"(result {st.batt_reset_result}): its mAh failsafes assume a full pack")
                return
            if now - self._fcset_sent < 5:
                return
            self._fcset_sent = None
            if self._fcset_tries >= 3:
                self.flags.add("fcset")
                self.say("CAM: FC no answer to batt reset: RTL LATE", SEV.MAV_SEVERITY_WARNING)
                self.sessions.event("autopilot did not answer the battery reset (3 tries)")
                return
        p = st.params
        if any(n not in p for n in ("BATT_MONITOR", "BATT_CAPACITY", "BATT_OPTIONS")):
            return
        if not st.batt_mah_t or now - st.batt_mah_t > 3:
            return                                    # need the Pixhawk's mAh from this boot
        cap, monitor = float(p["BATT_CAPACITY"]), int(p["BATT_MONITOR"])
        pct = self._rest_pct(self.rest_v)
        if cap <= 0 or monitor == 0 or pct < 0:
            self.flags.add("fcset")
            return
        fc_left = 100.0 * (1.0 - st.batt_mah / cap)
        if pct >= 95 or pct >= fc_left - 5:
            self.flags.add("fcset")                   # full pack, or the Pixhawk already counts it this low
            return
        if monitor == 8 and not int(p["BATT_OPTIONS"]) & 1:
            self.flags.add("fcset")                   # DroneCAN: the reset is refused without bit 0
            self.say(f"CAM: pack ~{pct}%, FC thinks full: BATT_OPTIONS=1", SEV.MAV_SEVERITY_WARNING)
            self.sessions.event(f"pack not full (~{pct}%) but the autopilot counts it as full: "
                                "set BATT_OPTIONS=1 so it can be told (docs/battery.md)")
            return
        self._fcset_tries += 1
        self._fcset_sent, self._fcset_pct = now, pct
        self.mav.battery_reset(pct)

    def _check_rc_shutdown(self, st, now):
        ch = int(self.cfg["shutdown"].get("rc_channel", 0) or 0)
        if not ch or st.armed or len(st.rc) < ch:
            self._rc_hold = None
            return
        if st.rc[ch - 1] > 1800:
            self._rc_hold = self._rc_hold or now
            if now - self._rc_hold > self.cfg["shutdown"].get("hold_s", 3.0):
                self.say("CAM: shutting down - unplug in 20 s", SEV.MAV_SEVERITY_WARNING)
                self.writer.drain(20)
                self.sessions.save()
                os.sync()
                subprocess.run(["systemctl", "poweroff"])
                self._rc_hold = now + 1e9
        else:
            self._rc_hold = None

    def _check_hot_swap(self, st, now):
        """With a hold-up supply the Pixhawk survives the swap but keeps counting the old pack's mAh.
        Detect main battery out -> in, then reset the FC's battery state."""
        if st.armed or now - st.batt_v_t > 2:
            return
        cells = self.cfg["battery"].get("cells", 6)
        if st.batt_v < 5.0:
            self._swap_low = self._swap_low or now
            if not self._swap_out and now - self._swap_low > 1.0:
                self._swap_out = True
                self.sessions.state["swap_since_disarm"] = True
                self.sessions.save_state()
                self.say("CAM: main battery out - swap in progress")
            return
        self._swap_low = None
        if self._swap_out and st.batt_v > cells * 3.3:
            self._swap_back = self._swap_back or now
            if now - self._swap_back > 2.0:          # let the voltage settle
                pct = self._rest_pct(st.batt_v)
                self.mav.battery_reset(100 if pct >= 95 else max(pct, 0))
                self.rest_v = st.batt_v
                self._swap_out, self._swap_back = False, None
                self.say(f"CAM: new batt {st.batt_v:.1f}V ~{pct}%, FC reset")
                self.sessions.event(f"battery swapped: {st.batt_v:.2f} V (~{pct}%), FC battery state reset")

    # ------------------------------------------------------------------ web API
    def status(self):
        st = self.mav.state
        f = self.flight
        tag = ""
        try:
            if self.sessions.data is not None and not st.armed:
                tag = self.sessions.calibration_tag()
        except Exception:
            pass
        temp = 0.0
        for z in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
            try:
                temp = max(temp, int(z.read_text()) / 1000.0)
            except (OSError, ValueError):
                pass
        return {"recording": f is not None, "camera_ok": self.cam.ok, "camera_error": self.cam.error,
                "camera_settings": self.cam.settings, "camera_live": self.cam.live,
                "exposure_locked": self.cam.exposure_locked, "light_low": self._light_low(time.monotonic()),
                "autopilot": st.connected, "armed": st.armed,
                "mode": st.mode, "gps_fix": st.gps_fix, "sats": st.sats, "hdop": st.hdop,
                "lat": st.lat, "lon": st.lon, "batt_v": round(st.batt_v, 2),
                "batt_rest_pct": self._rest_pct(self.rest_v),
                "session": self.sessions.data["session"] if self.sessions.data else None,
                "survey_id": self.sessions.data.get("survey_id") if self.sessions.data else None,
                "survey_set": (self.sessions.survey() or {}).get("id"),
                "flight": f"F{f['n']:02d}" if f else None, "flight_images": f["rec"]["images"] if f else 0,
                "flight_pre_panel": f["rec"]["pre_panel"] if f else None, "fc_camera": self.fc_camera(),
                "triggers_total": self.mav.trigger_count, "next_panel_tag": tag,
                "free_gb": round(self.free_gb(), 1), "cpu_temp_c": round(temp, 1),
                "writer_errors": self.writer.errors, "writer_last_error": self.writer.last_error,
                "camera_mount": {"mount_yaw_deg": self.cfg["camera"].get("mount_yaw_deg", 0),
                                 "mask_px": self.cfg["camera"].get("mask_px") or []}}

    def set_survey(self, sv):
        """POST /session/survey from the dashboard: its active survey names the session folder,
        so two fields flown the same day (or two surveys of one field) never share a folder."""
        if sv is not None:
            if not isinstance(sv, dict) or not str(sv.get("id") or "").strip():
                raise ValueError("survey needs an id")
            b = sv.get("boundary") or []
            if not isinstance(b, list) or any(len(p) != 2 for p in b):
                raise ValueError("boundary must be [[lat, lon], ...]")
        with self.lock:
            old = self.sessions.survey()
            self.sessions.set_survey(sv)
            new = self.sessions.survey()
            if new and old and new["id"] == old["id"] and new["name"] != old["name"]:
                self._rename_survey(old["name"], new["name"])
            if old != new:
                log.info("dashboard survey: %s", f"{new['name']!r} ({new['id']})" if new else "none")
        self._follow_survey()

    def _rename_survey(self, old_name, new_name):
        d = self.sessions.data
        if d is not None and d.get("survey_id") == self.sessions.survey()["id"]:
            d["survey_name"] = new_name
            if d.get("field_name") == old_name:
                d["field_name"] = new_name
            self.sessions.save()
        f = self.sessions.field()
        if f is not None and f.get("name") == old_name:
            f["name"] = new_name
            self.sessions.save_fields()

    def _follow_survey(self):
        """Move to the survey's session now, unless a flight is recording (it switches at the next arm)."""
        st = self.mav.state
        with self.lock:
            if self.flight is not None:
                return
            before = self.sessions.dir
            d = self.sessions.ensure(st.lat, st.lon, st.has_fix())
        if d != before:
            self.say(f"CAM: photos now go to {d.name}")

    def notes(self):
        return dict(self.sessions.data.get("notes", {})) if self.sessions.data else {}

    def set_notes(self, notes: dict):
        st = self.mav.state
        with self.lock:
            self.sessions.ensure(st.lat, st.lon, st.has_fix())
            self.sessions.data["notes"].update(notes)
            if notes.get("field_name"):
                self.sessions.data["field_name"] = notes["field_name"]
                f = self.sessions.field()
                if f is not None:
                    f["name"] = notes["field_name"]
                    self.sessions.save_fields()
            self.sessions.save()
        threading.Thread(target=self.write_reports, daemon=True).start()

    def preview_jpeg(self):
        t, jpg = self._preview
        if jpg and time.monotonic() - t < 2:
            return jpg
        fr = self.cam.grab_blocking(1.5)
        if fr is None:
            return None
        import cv2
        h, w = fr.left.shape[:2]
        small = cv2.resize(fr.left, (960, int(960 * h / w)))
        ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
        if ok:
            self._preview = (time.monotonic(), buf.tobytes())
            return self._preview[1]
        return None
