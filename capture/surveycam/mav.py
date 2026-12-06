"""MAVLink link to the Pixhawk: vehicle state, pose buffer, camera triggers, mission download.

The Jetson announces itself as a camera component (sysid = vehicle, compid 100). ArduPilot only
forwards its camera trigger (COMMAND_LONG / DO_DIGICAM_CONTROL, sent when CAM1_TYPE=5) to links on
which it has seen a component of its own system, so the heartbeat is what makes triggers arrive.

This module only ever sends: HEARTBEAT, STATUSTEXT, SET_MESSAGE_INTERVAL / REQUEST_MESSAGE,
PARAM_REQUEST_READ (a few camera parameters, read-only), the read-only mission download handshake,
and (opt-in, disarmed only) MAV_CMD_BATTERY_RESET.
"""
from __future__ import annotations

import bisect
import logging
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402

from .geo import lerp, lerp_angle_deg  # noqa: E402

log = logging.getLogger("mav")
M = mavutil.mavlink

MAV_CMD_BATTERY_RESET = getattr(M, "MAV_CMD_BATTERY_RESET", 42651)

# The dashboard asks for some of the same messages over the same Pixhawk port
# (dashboard/backend/surveydash/link.py STREAMS_HZ) and the last request wins, so shared messages use
# the same rate in both (dashboard/backend/tests/test_capture_consistency.py).
STREAMS = {  # msg id -> rate Hz (pose rate filled from config)
    M.MAVLINK_MSG_ID_GLOBAL_POSITION_INT: None,
    M.MAVLINK_MSG_ID_ATTITUDE: None,
    M.MAVLINK_MSG_ID_GPS_RAW_INT: 2,
    M.MAVLINK_MSG_ID_SYS_STATUS: 2,
    M.MAVLINK_MSG_ID_BATTERY_STATUS: 1,
    M.MAVLINK_MSG_ID_SYSTEM_TIME: 1,
    M.MAVLINK_MSG_ID_VFR_HUD: 2,
    M.MAVLINK_MSG_ID_RC_CHANNELS: 2,
    M.MAVLINK_MSG_ID_EXTENDED_SYS_STATE: 1,
    M.MAVLINK_MSG_ID_MISSION_CURRENT: 2,
    168: 1,  # WIND (ardupilotmega)
}


@dataclass
class VehicleState:
    connected: bool = False
    last_hb: float = 0.0
    sysid: int = 0
    armed: bool = False
    mode: str = "?"
    lat: float = 0.0
    lon: float = 0.0
    alt_msl: float = 0.0
    rel_alt: float = 0.0
    heading: float = 0.0
    groundspeed: float = 0.0
    gps_fix: int = 0
    sats: int = 0
    hdop: float = 99.0
    batt_v: float = 0.0
    batt_a: float = 0.0
    batt_mah: float = 0.0
    batt_mah_t: float = 0.0           # when batt_mah last arrived (0 = none since this autopilot boot)
    batt_pct: int = -1
    batt2_v: float = 0.0
    batt_v_t: float = 0.0
    batt_reset_result: int = -1      # COMMAND_ACK result for MAV_CMD_BATTERY_RESET (0 = accepted)
    batt_reset_t: float = 0.0
    gps_unix: float = 0.0
    gps_unix_rx: float = 0.0
    home: tuple | None = None
    wind_dir: float = 0.0
    wind_speed: float = 0.0
    mission_seq: int = -1
    landed_state: int = 0
    rc: list = field(default_factory=list)
    params: dict = field(default_factory=dict)   # watched autopilot parameters, name -> value

    def has_fix(self) -> bool:
        return self.gps_fix >= 3 and abs(self.lat) > 0.0001


class PoseBuffer:
    """Recent positions/attitudes stamped with local monotonic receive time; interpolated per frame."""

    def __init__(self, seconds: float = 120.0, rate_hz: float = 20.0):
        n = int(seconds * rate_hz) + 10
        self.pos_t, self.pos = deque(maxlen=n), deque(maxlen=n)
        self.att_t, self.att = deque(maxlen=n), deque(maxlen=n)
        self.lock = threading.Lock()

    def add_pos(self, t, lat, lon, alt_msl, rel_alt, hdg, gs):
        with self.lock:
            self.pos_t.append(t)
            self.pos.append((lat, lon, alt_msl, rel_alt, hdg, gs))

    def add_att(self, t, roll, pitch, yaw):
        with self.lock:
            self.att_t.append(t)
            self.att.append((roll, pitch, yaw))

    @staticmethod
    def _interp(ts, vals, t, angle_idx=()):
        if not ts:
            return None, None
        ts_l = list(ts)
        i = bisect.bisect_left(ts_l, t)
        if i <= 0:
            return vals[0], ts_l[0] - t
        if i >= len(ts_l):
            return vals[-1], t - ts_l[-1]
        t0, t1 = ts_l[i - 1], ts_l[i]
        f = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
        a, b = vals[i - 1], vals[i]
        out = tuple(lerp_angle_deg(x, y, f) if k in angle_idx else lerp(x, y, f)
                    for k, (x, y) in enumerate(zip(a, b)))
        return out, max(t1 - t0, 0.0)

    def at(self, t: float) -> dict | None:
        with self.lock:
            p, pdt = self._interp(self.pos_t, self.pos, t, angle_idx=(4,))
            a, _ = self._interp(self.att_t, self.att, t, angle_idx=(2,))
        if p is None:
            return None
        out = dict(lat=p[0], lon=p[1], alt_msl=p[2], rel_alt=p[3], heading=p[4], groundspeed=p[5],
                   pose_gap_ms=round(pdt * 1000, 1))
        if a is not None:
            out.update(roll=a[0], pitch=a[1], yaw=a[2])
        return out


class MavLink:
    def __init__(self, cfg: dict, on_trigger, on_feedback=None):
        self.cfg = cfg
        self.on_trigger = on_trigger
        self.on_feedback = on_feedback
        self.state = VehicleState()
        self.poses = PoseBuffer(rate_hz=cfg.get("pose_rate_hz", 20))
        self._send_lock = threading.Lock()
        self._stop = threading.Event()
        self._last_trigger = 0.0
        self.trigger_count = 0
        self.reboots = 0          # autopilot reboots seen (time_boot_ms went backwards)
        self._boot_ms = 0
        self._streams_requested = 0.0
        self.watch_params: list = []   # parameter names to read from the autopilot (set by the service)
        self._params_requested = 0.0
        self._mission = None   # download state
        self._mission_cb = None
        self.m = None

    # ------------------------------------------------------------------ lifecycle
    def start(self):
        threading.Thread(target=self._run, name="mavlink", daemon=True).start()

    def stop(self):
        self._stop.set()

    def _connect(self):
        conn = self.cfg["connection"]
        kw = dict(source_system=self.cfg.get("system_id", 1),
                  source_component=self.cfg.get("component_id", 100), autoreconnect=True)
        if conn.startswith("/dev/"):
            kw["baud"] = self.cfg.get("baud", 921600)
        log.info("connecting %s", conn)
        self.m = mavutil.mavlink_connection(conn, **kw)

    def _run(self):
        while not self._stop.is_set():
            try:
                self._connect()
                self._loop()
            except Exception as e:  # serial unplugged, etc.
                log.warning("mavlink error: %s; retrying in 2 s", e)
                time.sleep(2)

    # ------------------------------------------------------------------ sending
    def _send(self, fn, *args):
        if self.m is None:
            return
        with self._send_lock:
            try:
                fn(*args)
            except Exception as e:
                log.warning("send failed: %s", e)

    def send_heartbeat(self):
        self._send(self.m.mav.heartbeat_send, M.MAV_TYPE_CAMERA, M.MAV_AUTOPILOT_INVALID, 0, 0,
                   M.MAV_STATE_ACTIVE)

    def statustext(self, text: str, severity: int = M.MAV_SEVERITY_NOTICE):
        log.info("STATUSTEXT[%d] %s", severity, text)
        self._send(self.m.mav.statustext_send, severity, text[:50].encode("ascii", "replace"))

    def _cmd(self, command, *params):
        if self.m is None:
            return
        p = list(params) + [0] * (7 - len(params))
        self._send(self.m.mav.command_long_send, self.state.sysid or 1, 1, command, 0, *p)

    def request_streams(self):
        rate = self.cfg.get("pose_rate_hz", 20)
        for mid, hz in STREAMS.items():
            hz = hz or rate
            self._cmd(M.MAV_CMD_SET_MESSAGE_INTERVAL, mid, int(1e6 / hz))
        self._cmd(M.MAV_CMD_REQUEST_MESSAGE, M.MAVLINK_MSG_ID_HOME_POSITION)
        self._streams_requested = time.monotonic()

    def request_params(self):
        """Read-only: ask for the watched parameters that have not arrived yet."""
        for name in self.watch_params:
            if name not in self.state.params:
                self._send(self.m.mav.param_request_read_send, self.state.sysid or 1, 1, name.encode(), -1)
        self._params_requested = time.monotonic()

    def battery_reset(self, pct: int = 100):
        """Tell the autopilot how full the battery is (MAV_CMD_BATTERY_RESET, battery 1), so its
        mAh-based failsafes count from the right place. Disarmed only. The COMMAND_ACK lands in
        state.batt_reset_result. A DroneCAN battery monitor refuses it (FAILED) unless BATT_OPTIONS
        bit 0 "Ignore DroneCAN SoC" is set (Copter-4.6.3 AP_BattMonitor_DroneCAN::reset_remaining)."""
        if self.state.armed:
            return False
        self.state.batt_reset_result, self.state.batt_reset_t = -1, 0.0
        self._cmd(MAV_CMD_BATTERY_RESET, 1, float(pct))
        return True

    def request_mission(self, callback):
        """Read-only download of the mission currently on the autopilot."""
        self._mission = {"count": None, "items": {}, "t": 0.0, "tries": 0}
        self._mission_cb = callback
        self._send(self.m.mav.mission_request_list_send, self.state.sysid or 1, 1, 0)
        self._mission["t"] = time.monotonic()

    # ------------------------------------------------------------------ reboot detection
    def _boot_time(self, ms: int) -> bool:
        """Feed the autopilot's time_boot_ms. Returns True (and counts it) when it went backwards,
        i.e. the Pixhawk rebooted. A battery swap reboots it even if the Jetson stays powered."""
        prev, self._boot_ms = self._boot_ms, ms
        if not prev or ms + 2000 >= prev:
            return False
        st = self.state
        st.home, st.mission_seq = None, -1
        st.batt_v_t = 0.0                 # wait for a fresh voltage from the new boot
        st.batt_mah, st.batt_mah_t = 0.0, 0.0   # the old pack's mAh must not count for the new one
        st.params = {}                    # parameters may have changed; read them again
        self._params_requested = 0.0
        self._streams_requested = 0.0     # re-request our streams at the next heartbeat tick
        self.reboots += 1
        log.warning("autopilot rebooted (time_boot_ms %d -> %d)", prev, ms)
        return True

    # ------------------------------------------------------------------ receive loop
    def _loop(self):
        st = self.state
        next_hb = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_hb:
                self.send_heartbeat()
                next_hb = now + 1.0
                if st.connected and now - st.last_hb > 3.0:
                    st.connected = False
                    log.warning("autopilot heartbeat lost")
                if st.connected and now - self._streams_requested > 30.0:
                    self.request_streams()   # cheap; recovers from FC reboots
                if (st.connected and now - self._params_requested > 10.0
                        and any(n not in st.params for n in self.watch_params)):
                    self.request_params()
                self._mission_tick(now)
            msg = self.m.recv_match(blocking=True, timeout=0.2)
            if msg is None:
                continue
            now = time.monotonic()           # receive time: recv_match may have waited up to 0.2 s
            t = msg.get_type()
            if t == "BAD_DATA":
                continue
            src_sys, src_comp = msg.get_srcSystem(), msg.get_srcComponent()
            if t == "HEARTBEAT":
                if src_comp == 1 and msg.type != M.MAV_TYPE_GCS and msg.autopilot != M.MAV_AUTOPILOT_INVALID:
                    first = not st.connected
                    st.connected, st.last_hb, st.sysid = True, now, src_sys
                    self.m.mav.srcSystem = src_sys
                    st.armed = bool(msg.base_mode & M.MAV_MODE_FLAG_SAFETY_ARMED)
                    st.mode = mavutil.mode_string_v10(msg)
                    if first:
                        log.info("autopilot sysid %d connected, mode %s", src_sys, st.mode)
                        self.request_streams()
                continue
            if st.sysid and src_sys != st.sysid:
                continue  # GCS traffic forwarded by the autopilot etc.
            if src_comp == 1 and t in ("SYSTEM_TIME", "ATTITUDE", "GLOBAL_POSITION_INT"):
                self._boot_time(msg.time_boot_ms)
            if t == "GLOBAL_POSITION_INT":
                st.lat, st.lon = msg.lat / 1e7, msg.lon / 1e7
                st.alt_msl, st.rel_alt = msg.alt / 1000.0, msg.relative_alt / 1000.0
                if msg.hdg != 65535:
                    st.heading = msg.hdg / 100.0
                gs = (msg.vx ** 2 + msg.vy ** 2) ** 0.5 / 100.0
                self.poses.add_pos(now, st.lat, st.lon, st.alt_msl, st.rel_alt, st.heading, gs)
            elif t == "ATTITUDE":
                import math
                self.poses.add_att(now, math.degrees(msg.roll), math.degrees(msg.pitch),
                                   math.degrees(msg.yaw) % 360.0)
            elif t == "COMMAND_LONG":
                self._handle_command(msg, now, src_comp)
            elif t == "CAMERA_FEEDBACK":
                if self.on_feedback:
                    self.on_feedback(msg, now)
            elif t == "SYSTEM_TIME":
                if msg.time_unix_usec > 1.6e15:
                    st.gps_unix, st.gps_unix_rx = msg.time_unix_usec / 1e6, now
            elif t == "SYS_STATUS":
                if msg.voltage_battery not in (0, 65535):
                    st.batt_v, st.batt_v_t = msg.voltage_battery / 1000.0, now
                elif msg.voltage_battery == 0:
                    st.batt_v, st.batt_v_t = 0.0, now
                st.batt_a = msg.current_battery / 100.0 if msg.current_battery >= 0 else 0.0
                st.batt_pct = msg.battery_remaining
            elif t == "BATTERY_STATUS":
                if msg.id == 0 and msg.current_consumed >= 0:
                    st.batt_mah, st.batt_mah_t = float(msg.current_consumed), now
                elif msg.id == 1:
                    cells = [v for v in msg.voltages if v not in (65535,)]
                    st.batt2_v = sum(cells) / 1000.0 if cells else 0.0
            elif t == "GPS_RAW_INT":
                st.gps_fix, st.sats = msg.fix_type, msg.satellites_visible
                st.hdop = msg.eph / 100.0 if msg.eph != 65535 else 99.0
            elif t == "VFR_HUD":
                st.groundspeed = msg.groundspeed
            elif t == "WIND":
                st.wind_dir, st.wind_speed = msg.direction, msg.speed
            elif t == "HOME_POSITION":
                st.home = (msg.latitude / 1e7, msg.longitude / 1e7, msg.altitude / 1000.0)
            elif t == "MISSION_CURRENT":
                st.mission_seq = msg.seq
            elif t == "EXTENDED_SYS_STATE":
                st.landed_state = msg.landed_state
            elif t == "RC_CHANNELS":
                st.rc = [getattr(msg, f"chan{i}_raw") for i in range(1, 19)]
            elif t == "PARAM_VALUE":
                name = msg.param_id.rstrip("\x00") if isinstance(msg.param_id, str) else msg.param_id
                if name in self.watch_params:
                    st.params[name] = msg.param_value
            elif t == "COMMAND_ACK":
                if msg.command == MAV_CMD_BATTERY_RESET:
                    st.batt_reset_result, st.batt_reset_t = msg.result, now
            elif t in ("MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_ITEM"):
                self._mission_msg(msg, now)

    def _handle_command(self, msg, now, src_comp):
        tgt_c = msg.target_component
        if tgt_c not in (0, self.cfg.get("component_id", 100)):
            return
        is_shot = ((msg.command == M.MAV_CMD_DO_DIGICAM_CONTROL and int(round(msg.param5)) == 1)
                   or msg.command == M.MAV_CMD_IMAGE_START_CAPTURE)
        if not is_shot:
            return
        if msg.command == M.MAV_CMD_IMAGE_START_CAPTURE and tgt_c != 0:
            self._send(self.m.mav.command_ack_send, msg.command, M.MAV_RESULT_ACCEPTED)
        if now - self._last_trigger < 0.15:
            return  # duplicate
        self._last_trigger = now
        self.trigger_count += 1
        try:
            self.on_trigger(now, self.trigger_count)
        except Exception:
            log.exception("trigger handler failed")

    # ------------------------------------------------------------------ mission download
    def _mission_req_item(self, seq):
        self._send(self.m.mav.mission_request_int_send, self.state.sysid or 1, 1, seq, 0)
        self._mission["t"] = time.monotonic()

    def _mission_msg(self, msg, now):
        md = self._mission
        if md is None:
            return
        if msg.target_component not in (0, self.cfg.get("component_id", 100)):
            return
        t = msg.get_type()
        if t == "MISSION_COUNT":
            md["count"] = msg.count
            md["tries"] = 0
            if msg.count == 0:
                self._mission_done([])
            else:
                self._mission_req_item(0)
        else:
            if msg.seq in md["items"] or md["count"] is None:
                return
            md["items"][msg.seq] = msg
            md["tries"] = 0
            nxt = len(md["items"])
            if nxt >= md["count"]:
                self._send(self.m.mav.mission_ack_send, self.state.sysid or 1, 1, M.MAV_MISSION_ACCEPTED, 0)
                self._mission_done([md["items"][i] for i in range(md["count"])])
            else:
                self._mission_req_item(nxt)

    def _mission_tick(self, now):
        md = self._mission
        if md is None or now - md["t"] < 1.5:
            return
        md["tries"] += 1
        if md["tries"] > 5:
            log.warning("mission download timed out")
            self._mission_done(None)
            return
        if md["count"] is None:
            self._send(self.m.mav.mission_request_list_send, self.state.sysid or 1, 1, 0)
            md["t"] = now
        else:
            self._mission_req_item(len(md["items"]))

    def _mission_done(self, items):
        cb, self._mission, self._mission_cb = self._mission_cb, None, None
        if cb:
            try:
                cb(items)
            except Exception:
                log.exception("mission callback failed")
