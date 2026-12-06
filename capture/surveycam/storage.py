"""Disk side: crash-safe writer thread, session/flight folders, field registry, persisted state.

Layout under data_root:
  fields.json                         field registry (auto-grows; matched by GPS)
  state.json                          survives reboots / battery swaps
  PROCESSING_GUIDE.md
  2026-11-03_FLD-007/                 one session = one survey (or, without the dashboard, one field), one day
  2026-11-03_FLD-007_2/               a second survey of the same field on the same day
    session.json  SESSION.md  map.html  notes (inside session.json)
    calibration/pre_F01_01.tif ...
    F01/images/F01_0001.tif F01_0001_mask.png ...  images.csv  telemetry.csv  feedback.csv  mission.waypoints  geo.txt
"""
from __future__ import annotations

import csv
import json
import logging
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

from .geo import (convex_hull, distance_to_polygon_m, haversine_m, point_in_polygon, polygon_area_m2,
                  polygon_centroid)

log = logging.getLogger("storage")


def fsync_file(path):
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_json_atomic(path: Path, data):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(data, f, indent=2, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def read_json(path: Path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def append_csv(path: Path, header: list, row: dict):
    new = not path.exists()
    with open(path, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
        f.flush()
        os.fsync(f.fileno())


class Writer:
    """Single thread that writes images + CSV rows, fsyncing each so a power cut loses at most
    the image being written."""

    def __init__(self):
        self.q: queue.Queue = queue.Queue(maxsize=200)
        self.written = 0
        self.errors = 0
        self.last_error = None

    def start(self):
        threading.Thread(target=self._run, name="writer", daemon=True).start()

    def submit(self, job: dict):
        try:
            self.q.put_nowait(job)
        except queue.Full:
            self.errors += 1
            self.last_error = "writer queue full (disk too slow?)"
            log.error(self.last_error)

    def drain(self, timeout=30.0):
        t0 = time.monotonic()
        while self.q.unfinished_tasks and time.monotonic() - t0 < timeout:
            time.sleep(0.05)

    def _run(self):
        import cv2
        params = [cv2.IMWRITE_TIFF_COMPRESSION, 5]      # LZW = lossless
        while True:
            job = self.q.get()
            try:
                for key in ("left", "right"):
                    img, path = job.get(key), job.get(key + "_path")
                    if img is None or path is None:
                        continue
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
                    if not cv2.imwrite(str(path), img, params):
                        raise IOError(f"imwrite failed: {path}")
                    fsync_file(path)
                if job.get("mask_png") is not None:
                    with open(job["mask_path"], "wb") as fh:      # WebODM image mask beside the photo
                        fh.write(job["mask_png"])
                        fh.flush()
                        os.fsync(fh.fileno())
                if job.get("csv_path"):
                    append_csv(Path(job["csv_path"]), job["csv_header"], job["csv_row"])
                self.written += 1
                if job.get("done"):
                    job["done"](job)
            except Exception as e:
                self.errors += 1
                self.last_error = str(e)
                log.exception("write failed")
            finally:
                self.q.task_done()


def boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return "unknown"


def same_boundary(a, b) -> bool:
    """Two drawn boundaries of the same field: each centre inside the other and similar areas.
    A redrawn outline of the same paddy matches; the neighbour's paddy does not."""
    if not a or not b or len(a) < 3 or len(b) < 3:
        return False
    a, b = [tuple(p) for p in a], [tuple(p) for p in b]
    if not (point_in_polygon(*polygon_centroid(a), b) and point_in_polygon(*polygon_centroid(b), a)):
        return False
    aa, ab = polygon_area_m2(a), polygon_area_m2(b)
    return min(aa, ab) >= 0.8 * max(aa, ab)


class SessionManager:
    def __init__(self, root: str, cfg: dict, tz):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.tz = tz
        self.state_path = self.root / "state.json"
        self.fields_path = self.root / "fields.json"
        self.state = read_json(self.state_path, {})
        self.fields = read_json(self.fields_path, {"fields": []})
        self.dir: Path | None = None
        self.data: dict | None = None
        self.lock = threading.RLock()
        self.boot = boot_id()

    # ------------------------------------------------------------------ persistence
    def save_state(self):
        write_json_atomic(self.state_path, self.state)

    def save(self):
        with self.lock:
            if self.dir and self.data is not None:
                write_json_atomic(self.dir / "session.json", self.data)

    def save_fields(self):
        write_json_atomic(self.fields_path, self.fields)

    # ------------------------------------------------------------------ fields
    def match_field(self, lat, lon):
        radius = self.cfg.get("match_radius_m", 400)
        best, best_d = None, 1e12
        for f in self.fields["fields"]:
            poly = [tuple(p) for p in f.get("polygon", [])]
            if len(poly) >= 3 and point_in_polygon(lat, lon, poly):
                return f
            d = haversine_m(lat, lon, *f["center"])
            if d < best_d:
                best, best_d = f, d
        return best if best_d <= radius else None

    def new_field(self, lat, lon, name="", boundary=None):
        n = 1 + max([int(f["id"].split("-")[1]) for f in self.fields["fields"]] or [0])
        f = {"id": f"FLD-{n:03d}", "name": name, "center": [lat, lon], "polygon": [],
             "first_seen": datetime.now(self.tz).isoformat(timespec="seconds"), "sessions": []}
        if boundary:
            f["boundary"] = [list(p) for p in boundary]
            f["polygon"] = [list(p) for p in boundary]
            f["area_ha"] = round(polygon_area_m2(boundary) / 1e4, 2)
        self.fields["fields"].append(f)
        self.save_fields()
        return f

    def field_for_survey(self, sv, lat=None, lon=None, has_fix=False):
        """The field a dashboard survey belongs to. A survey keeps its field for life; a new survey
        with the same drawn boundary ("New survey" -> "Use this survey's boundary") shares the old
        survey's field; any other new boundary is a new field, even right next door."""
        for f in self.fields["fields"]:
            if sv["id"] in f.get("surveys", []):
                return f
        b = [tuple(p) for p in sv.get("boundary") or []]
        f = None
        if len(b) >= 3:
            f = next((g for g in self.fields["fields"] if same_boundary(b, g.get("boundary"))), None)
            if f is None:
                f = self.new_field(*polygon_centroid(b), name=sv.get("name", ""), boundary=b)
        elif has_fix:
            f = self.match_field(lat, lon) or self.new_field(lat, lon, name=sv.get("name", ""))
        if f is not None:
            f.setdefault("surveys", []).append(sv["id"])
            if not f.get("name"):
                f["name"] = sv.get("name", "")
            self.save_fields()
        return f

    def field(self):
        if not self.data:
            return None
        for f in self.fields["fields"]:
            if f["id"] == self.data.get("field_id"):
                return f
        return None

    def grow_field(self, points):
        """Union the field outline with a flight's mission footprint."""
        f = self.field()
        if not f or len(points) < 3:
            return
        hull = convex_hull([tuple(p) for p in f.get("polygon", [])] + [tuple(p) for p in points])
        f["polygon"] = [list(p) for p in hull]
        f["center"] = [sum(p[0] for p in hull) / len(hull), sum(p[1] for p in hull) / len(hull)]
        f["area_ha"] = round(polygon_area_m2(hull) / 1e4, 2)
        self.save_fields()

    # ------------------------------------------------------------------ sessions
    # ------------------------------------------------------------------ dashboard survey
    def set_survey(self, sv):
        """The dashboard's active survey: {"id", "name", "boundary": [[lat, lon], ...]}, or None.
        Kept in state.json so a Jetson reboot does not forget it."""
        with self.lock:
            if sv is None:
                self.state.pop("survey", None)
            else:
                self.state["survey"] = {"id": str(sv["id"]), "name": str(sv.get("name") or ""),
                                        "boundary": [[float(p[0]), float(p[1])] for p in sv.get("boundary") or []]}
            self.save_state()

    def survey(self):
        return self.state.get("survey")

    def survey_applies(self, lat, lon, has_fix) -> bool:
        """Use the dashboard's survey to name the session unless GPS says we are clearly elsewhere."""
        sv = self.survey()
        if not sv:
            return False
        b = sv.get("boundary") or []
        if not has_fix or len(b) < 3:
            return True
        return distance_to_polygon_m(lat, lon, b) <= self.cfg.get("survey_radius_m", 300)

    def _survey_session(self, sv, today, lat, lon, has_fix):
        """(folder, data) for this survey today: an existing one, or a new one with a free name."""
        f = self.field_for_survey(sv, lat, lon, has_fix)
        fid = f["id"] if f else "NOFIX"
        for d in sorted(self.root.glob(f"{today}_{fid}*")):
            data = read_json(d / "session.json", None)
            if data is not None and data.get("survey_id") == sv["id"]:
                return d, data, f
        d, k = self.root / f"{today}_{fid}", 2
        while d.exists():
            d, k = self.root / f"{today}_{fid}_{k}", k + 1
        return d, None, f

    def _drop_if_empty(self, d: Path, data):
        """Leaving a session that never got a flight, a panel shot or a note: remove it, so drafting
        or switching surveys does not leave empty folders behind."""
        if data is None or data.get("flights") or data.get("calibration") or any((data.get("notes") or {}).values()):
            return
        cal = d / "calibration"
        if any(p.name not in ("session.json", "SESSION.md", "map.html", "calibration") for p in d.iterdir()):
            return
        if cal.is_dir() and any(cal.iterdir()):
            return
        try:
            for name in ("session.json", "SESSION.md", "map.html"):
                (d / name).unlink(missing_ok=True)
            if cal.is_dir():
                cal.rmdir()
            d.rmdir()
        except OSError as e:                      # something was written meanwhile: keep it
            log.warning("could not remove empty session %s: %s", d, e)
            return
        for f in list(self.fields["fields"]):
            if d.name in f.get("sessions", []):
                f["sessions"].remove(d.name)
                if not f["sessions"] and not f.get("surveys") and not f.get("polygon"):
                    self.fields["fields"].remove(f)      # only ever seen by GPS, nothing flown
                self.save_fields()
        log.info("removed empty session %s", d)

    def ensure(self, lat=None, lon=None, has_fix=False, flight=False) -> Path:
        """Return the session folder for (today, the dashboard's survey) or, without one, for
        (today, the field under the drone), creating or resuming as needed.

        A survey switch waits for the last flight's post-flight panel shot, so that shot stays with
        its flight; arming (flight=True) switches regardless."""
        with self.lock:
            today = datetime.now(self.tz).date().isoformat()
            cur = self.state.get("session_dir")
            sv = self.survey() if self.survey_applies(lat, lon, has_fix) else None
            cur_data = None
            if cur and Path(cur).exists() and Path(cur).name.startswith(today):
                if self.dir == Path(cur) and self.data is not None:
                    data = self.data                 # in memory may be newer than the file
                else:
                    data = read_json(Path(cur) / "session.json", None)
                cur_data = data
                if data is not None and sv is not None and data.get("survey_id") == sv["id"]:
                    self.dir, self.data = Path(cur), data
                    return self.dir
                if (data is not None and not flight and data.get("survey_id") != (sv or {}).get("id")
                        and self.dir == Path(cur) and self.calibration_tag().startswith("post_")):
                    return self.dir
                if data is not None and sv is None and not data.get("survey_id"):
                    c = data.get("center")
                    same_place = (not has_fix or not c or
                                  haversine_m(lat, lon, *c) <= self.cfg.get("match_radius_m", 400))
                    if same_place:
                        if data["field_id"] == "NOFIX" and has_fix:
                            return self._promote_nofix(Path(cur), data, lat, lon)
                        self.dir, self.data = Path(cur), data
                        return self.dir
            if sv is not None:
                if cur_data is not None:          # cur is another survey's or a GPS session
                    self._drop_if_empty(Path(cur), cur_data)
                d, data, f = self._survey_session(sv, today, lat, lon, has_fix)
                fid = f["id"] if f else "NOFIX"
                center = (f["center"] if f and f.get("boundary") else [lat, lon] if has_fix else None)
            else:
                if has_fix:
                    f = self.match_field(lat, lon) or self.new_field(lat, lon)
                    fid = f["id"]
                else:
                    f, fid = None, "NOFIX"
                d = self.root / f"{today}_{fid}"
                data = read_json(d / "session.json", None)
                if data is not None and data.get("survey_id"):
                    # today's folder for this field belongs to a dashboard survey: keep them apart
                    k = 2
                    while data is not None and data.get("survey_id"):
                        d, k = self.root / f"{today}_{fid}_{k}", k + 1
                        data = read_json(d / "session.json", None)
                center = [lat, lon] if has_fix else None
                if cur_data is not None and Path(cur) != d:
                    self._drop_if_empty(Path(cur), cur_data)
            if data is None:
                d.mkdir(parents=True, exist_ok=True)
                (d / "calibration").mkdir(exist_ok=True)
                data = {"session": d.name, "date": today, "field_id": fid,
                        "field_name": (f["name"] if f else "") or (sv["name"] if sv else ""),
                        "survey_id": sv["id"] if sv else None, "survey_name": sv["name"] if sv else None,
                        "center": center,
                        "created": datetime.now(self.tz).isoformat(timespec="seconds"),
                        "notes": {}, "flights": [], "calibration": [], "events": []}
                if f is not None and d.name not in f["sessions"]:
                    f["sessions"].append(d.name)
                    self.save_fields()
                log.info("new session %s%s", d.name, f" for survey {sv['name']!r} ({sv['id']})" if sv else "")
            self.dir, self.data = d, data
            self.state["session_dir"] = str(d)
            self.save_state()
            self.save()
            log.info("session %s", d)
            return d

    def _promote_nofix(self, d: Path, data, lat, lon):
        f = self.match_field(lat, lon) or self.new_field(lat, lon)
        new = d.with_name(d.name.replace("NOFIX", f["id"]))
        if not new.exists():
            d.rename(new)
            d = new
        data.update(session=d.name, field_id=f["id"], field_name=f["name"], center=[lat, lon])
        if d.name not in f["sessions"]:
            f["sessions"].append(d.name)
            self.save_fields()
        self.dir, self.data = d, data
        self.state["session_dir"] = str(d)
        self.save_state()
        self.save()
        return d

    def event(self, text):
        with self.lock:
            if self.data is not None:
                self.data["events"].append([datetime.now(self.tz).isoformat(timespec="seconds"), text])
                self.save()

    # ------------------------------------------------------------------ flights & panels
    def next_flight_no(self) -> int:
        return len(self.data["flights"]) + 1 if self.data else 1

    def calibration_tag(self) -> str:
        """pre_Fnn before a flight, post_Fnn after it. A reboot or battery swap since the last
        landing means the shot belongs to the next flight."""
        fl = self.data["flights"] if self.data else []
        if not fl:
            return "pre_F01"
        last = fl[-1]
        swapped = (self.state.get("last_disarm_boot") != self.boot
                   or self.state.get("swap_since_disarm", False))
        if not last.get("post_panel") and not swapped:
            return f"post_F{last['n']:02d}"
        return f"pre_F{last['n'] + 1:02d}"

    def has_pre_panel(self, n: int) -> bool:
        tag = f"pre_F{n:02d}"
        return any(c["tag"] == tag for c in (self.data or {}).get("calibration", []))
