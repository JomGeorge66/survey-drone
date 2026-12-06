"""The simulated vehicle. One thread runs a 20 Hz loop: receive, step the flight, send telemetry."""
from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Optional

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402
from pymavlink.dialects.v20 import ardupilotmega as apm  # noqa: E402

from surveydash.energy import REST_CURVES  # noqa: E402
from surveydash.geo import LocalFrame  # noqa: E402

log = logging.getLogger("devsim")
M = mavutil.mavlink

MODES = {"STABILIZE": 0, "AUTO": 3, "GUIDED": 4, "LOITER": 5, "RTL": 6, "LAND": 9}
MODE_NAMES = {v: k for k, v in MODES.items()}
NAV_WAYPOINT, NAV_RTL, NAV_TAKEOFF = 16, 20, 22
DO_CHANGE_SPEED, DO_SET_CAM_TRIGG_DIST = 178, 206
CLIMB, DESCENT, LAND_SPEED, LAND_LOW = 2.5, 1.5, 0.5, 10.0
CAPTURE_COMP = 100


@dataclass
class Item:
    seq: int
    command: int
    frame: int
    params: tuple
    x: int
    y: int
    z: float


@dataclass
class Pack:
    cells: int = 3
    pct: float = 100.0
    minutes: float = 8.0          # full pack endurance in the sim

    def rest_v(self) -> float:
        curve = REST_CURVES["liion"]
        p = max(0.0, min(100.0, self.pct))
        for (v1, p1), (v2, p2) in zip(curve, curve[1:]):
            if p2 <= p <= p1:
                return self.cells * (v2 + (v1 - v2) * (p - p2) / (p1 - p2))
        return self.cells * curve[-1][0]


@dataclass
class SimState:
    armed: bool = False
    mode: str = "LOITER"
    x: float = 0.0
    y: float = 0.0
    alt: float = 0.0
    heading: float = 0.0
    vx: float = 0.0
    vy: float = 0.0
    landed: bool = True
    speed: float = 5.0
    trig_dist: float = 0.0
    last_trig: Optional[tuple] = None
    images: int = 0
    flight_no: int = 0
    flight_images: int = 0
    post_panel_due: bool = False
    pre_panel: bool = False             # a pre-flight panel shot is waiting for the next flight
    flight_pre_panel: bool = False      # the current flight had one
    auto_seen: bool = False             # AUTO since arming
    home: tuple = (0.0, 0.0, 10.0)
    boot_t: float = field(default_factory=time.monotonic)


class SimVehicle:
    def __init__(self, connection: str, home: tuple, pack_minutes: float = 8.0, cells: int = 3,
                 speedup: float = 1.0, capture_port: int = 0, sysid: int = 1):
        self.connection, self.speedup, self.sysid = connection, speedup, sysid
        self.origin = home
        self.frame = LocalFrame(home[:2])
        self.pack = Pack(cells=cells, minutes=pack_minutes)
        self.s = SimState(home=home)
        self.mission: list[Item] = []
        self.mission_version = 0                  # bumped on every completed upload
        self.nav_index: Optional[int] = None      # AP_Mission::_nav_cmd.index
        self.mission_state = "stopped"            # stopped | running | complete
        self.reached_pending: list[int] = []
        self._upload: Optional[dict] = None
        self._stop = threading.Event()
        self._offline_until = 0.0
        self.lock = threading.RLock()
        self.capture_port = capture_port
        self.capture_survey: Optional[dict] = None   # last POST /session/survey from the dashboard
        self.capture_survey_posts = 0
        self.texts: list[tuple[int, str, int]] = []
        self.on_landed = None
        self.camera_works = True       # False: like CAM1_TYPE=0, the autopilot never triggers the camera

    # ------------------------------------------------------------------ pilot / harness actions
    def arm(self) -> bool:
        with self.lock:
            if self.s.armed or self.s.mode not in ("LOITER", "STABILIZE", "AUTO"):
                return False
            self.s.armed, self.s.landed = True, True
            self.s.home = self._position_tuple()
            self.s.flight_no += 1
            self.s.flight_images = 0
            self.s.flight_pre_panel, self.s.pre_panel = self.s.pre_panel, False
            self.s.auto_seen = self.s.mode == "AUTO"
            self._text(6, "Arming motors")
            if self.s.flight_pre_panel:
                self._text(5, f"CAM: F{self.s.flight_no:02d} armed, recording", CAPTURE_COMP)
            else:
                self._text(4, f"CAM: F{self.s.flight_no:02d} - NO pre-flight panel shot!", CAPTURE_COMP)
            if self.s.mode == "AUTO":
                self._enter_auto()
            return True

    def disarm(self) -> bool:
        """Pilot disarms on the ground. Like the capture service, an arming that never reached AUTO,
        never left the ground and took no photos is not counted as a flight."""
        with self.lock:
            s = self.s
            if not s.armed or s.alt > 0.0:
                return False
            s.armed = False
            self._text(6, "Disarming motors")
            if not s.auto_seen and s.flight_images == 0:
                s.flight_no -= 1
                s.pre_panel = s.flight_pre_panel
                self._text(5, f"CAM: disarmed on ground, F{s.flight_no + 1:02d} not used", CAPTURE_COMP)
            else:
                s.post_panel_due = True
            return True

    def set_mode(self, name: str) -> None:
        with self.lock:
            if name == self.s.mode:
                return
            self.s.mode = name
            if name == "AUTO" and self.s.armed:
                self.s.auto_seen = True
                self._enter_auto()
            elif self.mission_state == "running":
                self.mission_state = "stopped"     # AP_Mission::stop(): keeps the nav index

    def reboot(self, new_pack: bool = True) -> None:
        with self.lock:
            self.s.armed = False
            self._offline_until = time.monotonic() + 3.0
            self.s.boot_t = time.monotonic() + 3.0
            self.nav_index, self.mission_state = None, "stopped"
            self.s.mode, self.s.trig_dist = "LOITER", 0.0
            if new_pack:
                self.pack.pct = 100.0
            self.s.post_panel_due = False

    def panel_shot(self) -> None:
        with self.lock:
            tag = self.panel_tag()
            self.s.post_panel_due = False if tag.startswith("post_") else self.s.post_panel_due
            if tag.startswith("pre_"):
                self.s.pre_panel = True
            self._text(5, f"CAM: {tag} panel saved" + (" - safe to unplug" if tag.startswith("post_") else ""), CAPTURE_COMP)

    def panel_tag(self) -> str:
        return f"post_F{self.s.flight_no:02d}" if self.s.post_panel_due else f"pre_F{self.s.flight_no + 1:02d}"

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------ mission semantics
    def _enter_auto(self) -> None:
        """AP_Mission::start_or_resume() with MIS_RESTART=0."""
        if self.mission_state == "complete" or self.nav_index is None:
            self.nav_index = self._next_nav(1)
        self.mission_state = "running" if self.nav_index is not None else "complete"
        self._run_do_commands_before(self.nav_index)

    def _next_nav(self, start: int) -> Optional[int]:
        for i in range(start, len(self.mission)):
            if self.mission[i].command in (NAV_WAYPOINT, NAV_RTL, NAV_TAKEOFF):
                return i
        return None

    def _run_do_commands_before(self, nav: Optional[int]) -> None:
        if nav is None:
            return
        i = nav - 1
        while i >= 1 and self.mission[i].command not in (NAV_WAYPOINT, NAV_RTL, NAV_TAKEOFF):
            i -= 1
        for j in range(i + 1, nav):
            self._do(self.mission[j])

    def _do(self, it: Item) -> None:
        if it.command == DO_CHANGE_SPEED and it.params[1] > 0:
            self.s.speed = it.params[1]
        elif it.command == DO_SET_CAM_TRIGG_DIST:
            self.s.trig_dist = it.params[0]
            if it.params[0] > 0 and int(it.params[2]) == 1:
                self._trigger()

    def _advance(self) -> None:
        self.reached_pending.append(self.nav_index)
        nxt = self._next_nav(self.nav_index + 1)
        if nxt is None:
            self.mission_state = "complete"
            return
        for j in range(self.nav_index + 1, nxt):
            self._do(self.mission[j])
        self.nav_index = nxt

    # ------------------------------------------------------------------ flight
    def _step(self, dt: float) -> None:
        s = self.s
        if not s.armed:
            s.vx = s.vy = 0.0
            return
        self.pack.pct -= dt / (self.pack.minutes * 60.0) * 100.0
        if self.pack.pct < 12 and s.mode not in ("RTL", "LAND"):
            self._text(2, "Battery 1 is critical! Doing RTL")
            self.set_mode("RTL")
        if s.mode == "AUTO" and self.mission_state == "running":
            it = self.mission[self.nav_index]
            if it.command == NAV_TAKEOFF:
                s.landed = False
                if self._climb_to(it.z, dt):
                    self._advance()
            elif it.command == NAV_WAYPOINT:
                s.landed = False
                tx, ty = self.frame.to_xy((it.x / 1e7, it.y / 1e7))
                self._climb_to(it.z, dt)
                if self._fly_to(tx, ty, s.speed, dt) and abs(s.alt - it.z) < 1.0:
                    self._advance()
            elif it.command == NAV_RTL:
                if self._rtl(dt):
                    self._advance()
        elif s.mode in ("RTL", "LAND"):
            self._rtl(dt, land_here=s.mode == "LAND")
        else:
            s.vx = s.vy = 0.0
        if s.mode == "AUTO" and s.trig_dist > 0 and not s.landed:
            if s.last_trig is None or math.hypot(s.x - s.last_trig[0], s.y - s.last_trig[1]) >= s.trig_dist:
                self._trigger()

    def _climb_to(self, alt: float, dt: float) -> bool:
        s = self.s
        rate = CLIMB if alt > s.alt else DESCENT
        step = rate * dt
        s.alt = alt if abs(alt - s.alt) <= step else s.alt + math.copysign(step, alt - s.alt)
        return abs(s.alt - alt) < 0.3

    def _fly_to(self, tx: float, ty: float, speed: float, dt: float) -> bool:
        s = self.s
        dx, dy = tx - s.x, ty - s.y
        d = math.hypot(dx, dy)
        if d < 2.0:
            return True
        step = min(d, speed * dt)
        s.vx, s.vy = dx / d * speed, dy / d * speed
        s.x += dx / d * step
        s.y += dy / d * step
        s.heading = math.degrees(math.atan2(dx, dy)) % 360
        return d - step < 2.0

    def _rtl(self, dt: float, land_here: bool = False) -> bool:
        s = self.s
        s.trig_dist = 0.0
        if not land_here:
            hx, hy = self.frame.to_xy(s.home[:2])
            if math.hypot(hx - s.x, hy - s.y) > 2.0:
                self._climb_to(max(s.alt, 15.0), dt)
                self._fly_to(hx, hy, 5.0, dt)
                return False
        s.vx = s.vy = 0.0
        rate = DESCENT if s.alt > LAND_LOW else LAND_SPEED
        s.alt = max(0.0, s.alt - rate * dt)
        if s.alt <= 0.0:
            self._land()
            return True
        return False

    def _land(self) -> None:
        s = self.s
        s.landed, s.armed, s.alt = True, False, 0.0
        if self.mission_state == "running":
            self.mission_state = "complete" if self.mission[self.nav_index].command == NAV_RTL else "stopped"
        self._text(6, "Disarming motors")
        s.post_panel_due = True
        self._text(5, f"CAM: F{s.flight_no:02d} done {s.flight_images} img. Do post panel", CAPTURE_COMP)
        if self.on_landed:
            self.on_landed()

    def _trigger(self) -> None:
        s = self.s
        s.last_trig = (s.x, s.y)
        if not self.camera_works:
            return
        s.images += 1
        s.flight_images += 1
        self._feedback = True

    def _position_tuple(self) -> tuple:
        lat, lon = self.frame.to_ll((self.s.x, self.s.y))
        return (lat, lon, self.origin[2])

    # ------------------------------------------------------------------ MAVLink
    def _text(self, severity: int, text: str, comp: int = 1) -> None:
        self.texts.append((severity, text, comp))

    def run(self) -> None:
        self.conn = mavutil.mavlink_connection(self.connection, source_system=self.sysid, source_component=1)
        self.cam = apm.MAVLink(self.conn, srcSystem=self.sysid, srcComponent=CAPTURE_COMP)
        if self.capture_port:
            self._serve_capture()
        self._feedback = False
        last = time.monotonic()
        ticks = 0
        while not self._stop.is_set():
            now = time.monotonic()
            dt = (now - last) * self.speedup
            last = now
            while True:
                msg = self.conn.recv_match(blocking=False)
                if msg is None:
                    break
                if now >= self._offline_until:
                    with self.lock:
                        self._handle(msg)
            with self.lock:
                self._step(dt)
                if now >= self._offline_until:
                    self._send_telemetry(ticks)
            ticks += 1
            time.sleep(0.05)

    def _send(self, msg, comp_one: bool = True) -> None:
        (self.conn.mav if comp_one else self.cam).send(msg)

    def _send_telemetry(self, ticks: int) -> None:
        s, mav = self.s, self.conn.mav
        lat, lon = self.frame.to_ll((s.x, s.y))
        boot_ms = int(max(0.0, time.monotonic() - s.boot_t) * 1000 * self.speedup)
        base = M.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED | (M.MAV_MODE_FLAG_SAFETY_ARMED if s.armed else 0)
        if ticks % 20 == 0:
            self._send(mav.heartbeat_encode(M.MAV_TYPE_QUADROTOR, M.MAV_AUTOPILOT_ARDUPILOTMEGA, base,
                                            MODES[s.mode], M.MAV_STATE_ACTIVE if s.armed else M.MAV_STATE_STANDBY))
            self._send(mav.system_time_encode(int(time.time() * 1e6), boot_ms))
            self._send(mav.gps_raw_int_encode(0, 3, int(lat * 1e7), int(lon * 1e7), 0, 80, 120, 0, 0, 14))
            self._send(mav.extended_sys_state_encode(0, 2 if not s.landed else 1))
            h = s.home
            self._send(mav.home_position_encode(int(h[0] * 1e7), int(h[1] * 1e7), int(h[2] * 1000), 0, 0, 0,
                                                [1, 0, 0, 0], 0, 0, 0))
        # position every tick (20 Hz) so sped-up runs still give the dashboard dense samples
        self._send(mav.global_position_int_encode(boot_ms, int(lat * 1e7), int(lon * 1e7),
                                                  int((self.origin[2] + s.alt) * 1000), int(s.alt * 1000),
                                                  int(s.vx * 100), int(s.vy * 100), 0, int(s.heading * 100)))
        if ticks % 10 == 0:
            amps = 28.0 if s.armed else 0.4
            volts = self.pack.rest_v() - (0.25 * self.pack.cells if s.armed else 0.0)
            self._send(mav.sys_status_encode(0, 0, 0, 0, int(volts * 1000), int(amps * 100), int(self.pack.pct),
                                             0, 0, 0, 0, 0, 0))
            total = max(0, len(self.mission) - 1)
            state = {"running": 3, "complete": 5}.get(self.mission_state, 2) if self.mission else 1
            self._send(mav.mission_current_encode(self.nav_index or 0, total, state, 1 if s.mode == "AUTO" else 0))
        for seq in self.reached_pending:
            self._send(mav.mission_item_reached_encode(seq))
        self.reached_pending.clear()
        if self._feedback:
            self._feedback = False
            self._send(mav.camera_feedback_encode(0, self.sysid, 0, s.images, int(lat * 1e7), int(lon * 1e7),
                                                  self.origin[2] + s.alt, s.alt, 0, 0, s.heading, 4.0, 1))
        while self.texts:
            sev, text, comp = self.texts.pop(0)
            self._send((self.conn.mav if comp == 1 else self.cam).statustext_encode(sev, text.encode()[:50]),
                       comp_one=comp == 1)

    def _handle(self, msg) -> None:
        kind = msg.get_type()
        tgt = getattr(msg, "target_system", self.sysid)
        if tgt not in (0, self.sysid):
            return
        src = (msg.get_srcSystem(), msg.get_srcComponent())
        mav = self.conn.mav
        if kind == "MISSION_COUNT" and msg.mission_type == 0:
            if self.s.armed and self.mission_state == "running":
                self._send(mav.mission_ack_encode(src[0], src[1], M.MAV_MISSION_DENIED, 0))
                return
            self._upload = {"count": msg.count, "items": {}, "src": src}
            self._send(mav.mission_request_int_encode(src[0], src[1], 0, 0))
        elif kind == "MISSION_ITEM_INT" and self._upload and src == self._upload["src"]:
            up = self._upload
            up["items"][msg.seq] = Item(msg.seq, msg.command, msg.frame,
                                        (msg.param1, msg.param2, msg.param3, msg.param4), msg.x, msg.y, msg.z)
            nxt = len(up["items"])
            if nxt >= up["count"]:
                self.mission = [up["items"][i] for i in range(up["count"])]
                self.mission_version += 1
                self._upload = None
                self._send(mav.mission_ack_encode(src[0], src[1], M.MAV_MISSION_ACCEPTED, 0))
                self._text(6, "Flight plan received")
                if self.nav_index is not None and self.nav_index >= len(self.mission):
                    self.nav_index = None        # AP: index beyond the new mission -> start from the beginning
            else:
                self._send(mav.mission_request_int_encode(src[0], src[1], nxt, 0))
        elif kind == "MISSION_REQUEST_LIST" and msg.mission_type == 0:
            self._send(mav.mission_count_encode(src[0], src[1], len(self.mission), 0))
        elif kind == "MISSION_REQUEST_INT" and msg.mission_type == 0:
            if msg.seq < len(self.mission):
                it = self.mission[msg.seq]
                x, y, z = (int(self.s.home[0] * 1e7), int(self.s.home[1] * 1e7), self.s.home[2]) if it.seq == 0 \
                    else (it.x, it.y, it.z)
                frame = 0 if it.seq == 0 else it.frame
                self._send(mav.mission_item_int_encode(src[0], src[1], it.seq, frame, it.command, 0, 1,
                                                       *it.params, x, y, z, 0))
        elif kind == "COMMAND_LONG" and msg.command == 512 and int(msg.param1) == M.MAVLINK_MSG_ID_HOME_POSITION:
            h = self.s.home
            self._send(mav.home_position_encode(int(h[0] * 1e7), int(h[1] * 1e7), int(h[2] * 1000), 0, 0, 0,
                                                [1, 0, 0, 0], 0, 0, 0))

    # ------------------------------------------------------------------ fake capture service
    def capture_status(self) -> dict:
        s = self.s
        return {"camera_ok": True, "camera_error": None, "camera_settings": {"exposure_time_us": 800},
                "recording": s.armed, "flight": f"F{s.flight_no:02d}" if s.armed else None,
                "flight_images": s.flight_images if s.armed else 0, "next_panel_tag": self.panel_tag(),
                "flight_pre_panel": s.flight_pre_panel if s.armed else None,
                "fc_camera": {"cam1_type": 5 if self.camera_works else 0, "panel_rc": 8, "panel_rc_option": 9},
                "free_gb": 412.3, "writer_errors": 0, "writer_last_error": None, "batt_rest_pct": -1,
                "session": "devsim", "triggers_total": s.images,
                "survey_id": (self.capture_survey or {}).get("id"), "survey_set": (self.capture_survey or {}).get("id")}

    def _serve_capture(self) -> None:
        sim = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.split("?")[0] != "/camera/status":
                    self.send_response(404)
                    self.end_headers()
                    return
                with sim.lock:
                    body = json.dumps(sim.capture_status()).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                if self.path.split("?")[0] != "/session/survey":
                    self.send_response(404)
                    self.end_headers()
                    return
                n = int(self.headers.get("Content-Length", 0))
                with sim.lock:
                    sim.capture_survey = json.loads(self.rfile.read(n) or b"null")
                    sim.capture_survey_posts += 1
                body = json.dumps({"session": "devsim", "survey_id": (sim.capture_survey or {}).get("id")}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", self.capture_port), H)
        threading.Thread(target=self.httpd.serve_forever, name="devsim-capture", daemon=True).start()
