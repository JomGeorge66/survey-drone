"""The MAVLink link: one background thread that owns the connection.

It keeps a `Telemetry` snapshot up to date, turns notable messages into events for the controller
(arm/disarm, mode changes, waypoints reached, reboots, STATUSTEXT, camera feedback) and runs mission
transfers on request. Everything it sends goes through `safety.SafeSender`.
"""
from __future__ import annotations

import logging
import math
import os
import queue
import statistics
import threading
import time
from collections import deque
from concurrent.futures import Future
from dataclasses import asdict, dataclass, field
from typing import Optional, Sequence

os.environ.setdefault("MAVLINK20", "1")
from pymavlink import mavutil  # noqa: E402

from .models import MissionItem  # noqa: E402
from .protocol import Download, Transfer, Upload  # noqa: E402
from .safety import MAV_CMD_REQUEST_MESSAGE, MAV_CMD_SET_MESSAGE_INTERVAL, SafeSender  # noqa: E402

log = logging.getLogger("link")
M = mavutil.mavlink

HEARTBEAT_TIMEOUT_S = 3.0
# The capture service asks for some of the same messages over the same Pixhawk port
# (capture/surveycam/mav.py STREAMS) and the last request wins, so shared messages use the same rate
# in both (tests/test_capture_consistency.py). Position at 20 Hz is for its geotags.
STREAMS_HZ = {
    M.MAVLINK_MSG_ID_GLOBAL_POSITION_INT: 20,
    M.MAVLINK_MSG_ID_SYS_STATUS: 2,
    M.MAVLINK_MSG_ID_GPS_RAW_INT: 2,
    M.MAVLINK_MSG_ID_MISSION_CURRENT: 2,
    M.MAVLINK_MSG_ID_VFR_HUD: 2,
    M.MAVLINK_MSG_ID_EXTENDED_SYS_STATE: 1,
    M.MAVLINK_MSG_ID_SYSTEM_TIME: 1,
    M.MAVLINK_MSG_ID_BATTERY_STATUS: 1,
}
REST_MAX_A = 1.5
REST_WINDOW_S = 5.0
REST_MIN_SAMPLES = 4


@dataclass
class Telemetry:
    connected: bool = False
    hb_age_s: float = -1.0
    sysid: int = 0
    armed: bool = False
    mode: str = "?"
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_rel: float = 0.0
    alt_msl: float = 0.0
    heading: float = 0.0
    groundspeed: float = 0.0
    pos_t: float = 0.0
    gps_fix: int = 0
    sats: int = 0
    hdop: float = 99.0
    batt_v: float = 0.0
    batt_a: float = 0.0
    batt_mah: float = 0.0
    batt_t: float = 0.0
    rest_v: Optional[float] = None
    rest_v_t: float = 0.0
    home: Optional[tuple] = None          # (lat, lon, alt_msl)
    mission_seq: int = -1
    mission_total: Optional[int] = None
    mission_state: Optional[int] = None
    landed_state: int = 0
    boot_ms: int = 0
    link_error: Optional[str] = None
    _rest: deque = field(default_factory=lambda: deque(maxlen=50), repr=False)

    def public(self) -> dict:
        d = asdict(self)
        d.pop("_rest", None)
        return d


class VehicleLink:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.own_sys = int(cfg["system_id"])
        self.own_comp = int(cfg["component_id"])
        self.tel = Telemetry()
        self.lock = threading.Lock()
        self.events: "queue.SimpleQueue[tuple]" = queue.SimpleQueue()
        self._cmds: "queue.SimpleQueue[tuple]" = queue.SimpleQueue()
        self._transfer: Optional[Transfer] = None
        self._transfer_future: Optional[Future] = None
        self._stop = threading.Event()
        self._last_hb = 0.0
        self._streams_t = 0.0
        self._home_req_t = 0.0
        self.conn = None
        self.sender: Optional[SafeSender] = None

    # ---------------------------------------------------------------- public (any thread)
    def start(self) -> None:
        threading.Thread(target=self._run, name="mavlink", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> Telemetry:
        with self.lock:
            t = Telemetry(**{k: v for k, v in self.tel.__dict__.items() if k != "_rest"})
        t.hb_age_s = round(time.monotonic() - self._last_hb, 1) if self._last_hb else -1.0
        return t

    @property
    def busy(self) -> bool:
        return self._transfer is not None

    def upload(self, items: Sequence[MissionItem]) -> Future:
        fut: Future = Future()
        self._cmds.put(("upload", list(items), fut))
        return fut

    def download(self) -> Future:
        fut: Future = Future()
        self._cmds.put(("download", None, fut))
        return fut

    # ---------------------------------------------------------------- thread
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._connect()
                self._loop()
            except Exception as e:  # serial unplugged, socket error, ...
                log.warning("mavlink error: %s; retrying in 2 s", e)
                with self.lock:
                    self.tel.link_error = str(e)
                    was = self.tel.connected
                    self.tel.connected = False
                if was:
                    self.events.put(("lost",))
                self._fail_transfer(f"link error: {e}")
                time.sleep(2)

    def _connect(self) -> None:
        conn = self.cfg["connection"]
        kw = dict(source_system=self.own_sys, source_component=self.own_comp, autoreconnect=True)
        if conn.startswith(("/dev/", "COM")):
            kw["baud"] = int(self.cfg.get("baud", 921600))
        log.info("connecting %s as sysid %d/%d", conn, self.own_sys, self.own_comp)
        self.conn = mavutil.mavlink_connection(conn, **kw)
        self.sender = SafeSender(self.conn.mav.send, lambda: self.tel.armed)
        with self.lock:
            self.tel.link_error = None

    def _loop(self) -> None:
        next_hb = 0.0
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= next_hb:
                next_hb = now + 1.0
                self.sender.send(self.conn.mav.heartbeat_encode(M.MAV_TYPE_GCS, M.MAV_AUTOPILOT_INVALID, 0, 0,
                                                                M.MAV_STATE_ACTIVE))
                self._housekeeping(now)
            self._service_commands(now)
            if self._transfer:
                self._transfer.tick(now)
                self._settle_transfer()
            msg = self.conn.recv_match(blocking=True, timeout=0.05)
            if msg is not None:
                self._handle(msg, time.monotonic())

    def _housekeeping(self, now: float) -> None:
        tel = self.tel
        if tel.connected and now - self._last_hb > HEARTBEAT_TIMEOUT_S:
            with self.lock:
                tel.connected = False
            log.warning("autopilot heartbeat lost")
            self.events.put(("lost",))
            self._fail_transfer("autopilot heartbeat lost")
        if not tel.connected:
            return
        if now - self._streams_t > 30.0:
            self._streams_t = now
            for msg_id, hz in STREAMS_HZ.items():
                self._command(MAV_CMD_SET_MESSAGE_INTERVAL, msg_id, int(1e6 / hz))
        if tel.home is None and now - self._home_req_t > 5.0:
            self._home_req_t = now
            self._command(MAV_CMD_REQUEST_MESSAGE, M.MAVLINK_MSG_ID_HOME_POSITION)

    def _command(self, command: int, *params: float) -> None:
        p = list(params) + [0.0] * (7 - len(params))
        self.sender.send(self.conn.mav.command_long_encode(self.tel.sysid, 1, command, 0, *p))

    # ---------------------------------------------------------------- mission transfers
    def _service_commands(self, now: float) -> None:
        if self._transfer is not None:
            return
        try:
            kind, payload, fut = self._cmds.get_nowait()
        except queue.Empty:
            return
        if not fut.set_running_or_notify_cancel():
            return
        if not self.tel.connected:
            fut.set_exception(RuntimeError("no telemetry from the autopilot"))
            return
        common = dict(mav=self.conn.mav, send=self.sender.send, target_sys=self.tel.sysid,
                      own_sys=self.own_sys, own_comp=self.own_comp)
        try:
            t = Upload(payload, **common) if kind == "upload" else Download(**common)
            t.start(now)
        except Exception as e:  # includes SafetyViolation (e.g. armed)
            fut.set_exception(e)
            return
        self._transfer, self._transfer_future = t, fut

    def _settle_transfer(self) -> None:
        t, fut = self._transfer, self._transfer_future
        if t is None or not t.done:
            return
        self._transfer = self._transfer_future = None
        if not t.ok:
            fut.set_exception(RuntimeError(t.error))
        elif isinstance(t, Download):
            fut.set_result(t.result)
        else:
            fut.set_result(None)

    def _fail_transfer(self, reason: str) -> None:
        t, fut = self._transfer, self._transfer_future
        self._transfer = self._transfer_future = None
        if t is not None and fut is not None and not fut.done():
            fut.set_exception(RuntimeError(reason))

    # ---------------------------------------------------------------- receive
    def _handle(self, msg, now: float) -> None:
        kind = msg.get_type()
        if kind == "BAD_DATA":
            return
        src_sys, src_comp = msg.get_srcSystem(), msg.get_srcComponent()
        if src_sys == self.own_sys:
            return
        tel = self.tel
        if kind == "HEARTBEAT":
            if src_comp != 1 or msg.type == M.MAV_TYPE_GCS or msg.autopilot == M.MAV_AUTOPILOT_INVALID:
                return
            if tel.sysid and src_sys != tel.sysid:
                return
            armed = bool(msg.base_mode & M.MAV_MODE_FLAG_SAFETY_ARMED)
            mode = mavutil.mode_string_v10(msg)
            first = not tel.connected
            with self.lock:
                prev_armed, prev_mode = tel.armed, tel.mode
                tel.connected, tel.sysid, tel.armed, tel.mode = True, src_sys, armed, mode
            self._last_hb = now
            if first:
                log.info("autopilot sysid %d connected, %s", src_sys, mode)
                self._streams_t = 0.0
                self.events.put(("connected", src_sys))
            if armed != prev_armed:
                with self.lock:
                    tel._rest.clear()
                self.events.put(("armed", armed))
            if mode != prev_mode:
                self.events.put(("mode", mode))
            return
        if not tel.sysid or src_sys != tel.sysid:
            return
        if self._transfer and self._transfer.on_message(msg, now):
            self._settle_transfer()
            return
        if kind == "STATUSTEXT":
            text = msg.text if isinstance(msg.text, str) else msg.text.decode("ascii", "replace")
            self.events.put(("statustext", int(msg.severity), text.rstrip("\x00"), src_comp))
            return
        if kind == "CAMERA_FEEDBACK":
            self.events.put(("feedback", int(msg.img_idx)))
            return
        if src_comp != 1:
            return
        with self.lock:
            if kind == "GLOBAL_POSITION_INT":
                tel.lat, tel.lon = msg.lat / 1e7, msg.lon / 1e7
                tel.alt_msl, tel.alt_rel = msg.alt / 1000.0, msg.relative_alt / 1000.0
                if msg.hdg != 65535:
                    tel.heading = msg.hdg / 100.0
                tel.groundspeed = math.hypot(msg.vx, msg.vy) / 100.0
                tel.pos_t = now
                # every sample, in order with the mission events, for coverage tracking
                self.events.put(("pos", now, tel.lat, tel.lon, tel.armed, tel.mode, tel.mission_seq))
            elif kind == "GPS_RAW_INT":
                tel.gps_fix, tel.sats = msg.fix_type, msg.satellites_visible
                tel.hdop = msg.eph / 100.0 if msg.eph != 65535 else 99.0
            elif kind == "SYS_STATUS":
                if msg.voltage_battery not in (0, 65535):
                    tel.batt_v, tel.batt_t = msg.voltage_battery / 1000.0, now
                    tel.batt_a = msg.current_battery / 100.0 if msg.current_battery >= 0 else 0.0
                    self._rest_sample(now)
            elif kind == "BATTERY_STATUS" and msg.id == 0 and msg.current_consumed >= 0:
                tel.batt_mah = float(msg.current_consumed)
            elif kind == "HOME_POSITION":
                tel.home = (msg.latitude / 1e7, msg.longitude / 1e7, msg.altitude / 1000.0)
            elif kind == "EXTENDED_SYS_STATE":
                tel.landed_state = msg.landed_state
            elif kind == "MISSION_CURRENT":
                prev = tel.mission_seq
                tel.mission_seq = msg.seq
                tel.mission_total = getattr(msg, "total", None)
                tel.mission_state = getattr(msg, "mission_state", None)
                if msg.seq != prev:
                    self.events.put(("current", msg.seq))
            elif kind == "MISSION_ITEM_REACHED":
                self.events.put(("reached", msg.seq))
            elif kind == "SYSTEM_TIME":
                if tel.boot_ms and msg.time_boot_ms + 2000 < tel.boot_ms:
                    tel.home, tel.rest_v = None, None
                    tel._rest.clear()
                    tel.mission_seq = -1
                    self.events.put(("reboot",))
                tel.boot_ms = msg.time_boot_ms

    def _rest_sample(self, now: float) -> None:
        """Called with the lock held. Resting voltage = median over a few seconds, disarmed, low current."""
        tel = self.tel
        if tel.armed or tel.batt_v < 1.0 or tel.batt_a > REST_MAX_A:
            tel._rest.clear()
            return
        tel._rest.append((now, tel.batt_v))
        recent = [v for t, v in tel._rest if now - t <= REST_WINDOW_S]
        if len(recent) >= REST_MIN_SAMPLES:
            tel.rest_v, tel.rest_v_t = round(statistics.median(recent), 2), now
