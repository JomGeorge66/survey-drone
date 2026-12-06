"""MAVLink mission transfer (upload and read-back), GCS side, as message-driven state machines.

No sockets here: `on_message` consumes decoded pymavlink messages and `tick` handles timeouts, and
everything outbound goes through the given `send` (the SafeSender). That keeps the protocol testable
against a fake autopilot (tests/test_protocol.py) including lost messages and a second GCS.

Only messages addressed to us are used. Mission Planner on the radio may be transferring at the
same time, and the autopilot's replies to it (addressed to sysid 255) can reach this link too.
"""
from __future__ import annotations

import logging
from typing import Callable, Optional, Sequence

from .mission import from_wire, to_wire
from .models import MissionItem

log = logging.getLogger("protocol")

MAV_MISSION_ACCEPTED = 0
ACK_NAMES = {0: "accepted", 1: "error", 2: "unsupported frame", 3: "unsupported command", 4: "no space",
             5: "invalid", 6: "invalid param1", 7: "invalid param2", 8: "invalid param3", 9: "invalid param4",
             10: "invalid x/lat", 11: "invalid y/lon", 12: "invalid z/alt", 13: "invalid sequence",
             14: "denied (another transfer in progress?)", 15: "operation cancelled"}


class Transfer:
    timeout_s = 1.5
    max_retries = 5

    def __init__(self, mav, send: Callable[[object], None], target_sys: int, own_sys: int, own_comp: int,
                 target_comp: int = 1):
        self.mav, self.send = mav, send
        self.target_sys, self.target_comp = target_sys, target_comp
        self.own_sys, self.own_comp = own_sys, own_comp
        self.done = False
        self.ok = False
        self.error: Optional[str] = None
        self.deadline = 0.0
        self.retries = 0

    def _for_us(self, msg) -> bool:
        return (msg.get_srcSystem() == self.target_sys
                and getattr(msg, "target_system", self.own_sys) == self.own_sys
                and getattr(msg, "target_component", 0) in (0, self.own_comp)
                and getattr(msg, "mission_type", 0) == 0)

    def _arm_timer(self, now: float) -> None:
        self.deadline = now + self.timeout_s
        self.retries = 0

    def _finish(self, ok: bool, error: Optional[str] = None) -> None:
        self.done, self.ok, self.error = True, ok, error

    def tick(self, now: float) -> None:
        if self.done or now < self.deadline:
            return
        self.retries += 1
        if self.retries > self.max_retries:
            self._finish(False, self._timeout_text())
            return
        self.deadline = now + self.timeout_s
        self._resend()

    def _resend(self) -> None:
        raise NotImplementedError

    def _timeout_text(self) -> str:
        raise NotImplementedError


class Upload(Transfer):
    def __init__(self, items: Sequence[MissionItem], **kw):
        super().__init__(**kw)
        self.items = list(items)
        self.last_requested = -1

    def start(self, now: float) -> None:
        self._send_count()
        self._arm_timer(now)

    def _send_count(self) -> None:
        self.send(self.mav.mission_count_encode(self.target_sys, self.target_comp, len(self.items), 0))

    def _send_item(self, seq: int) -> None:
        w = to_wire(self.items[seq])
        self.send(self.mav.mission_item_int_encode(
            self.target_sys, self.target_comp, w["seq"], w["frame"], w["command"], w["current"],
            w["autocontinue"], w["param1"], w["param2"], w["param3"], w["param4"], w["x"], w["y"], w["z"], 0))

    def on_message(self, msg, now: float) -> bool:
        if self.done:
            return False
        kind = msg.get_type()
        if kind in ("MISSION_REQUEST_INT", "MISSION_REQUEST"):
            if not self._for_us(msg):
                return False
            if not 0 <= msg.seq < len(self.items):
                self._finish(False, f"autopilot asked for item {msg.seq} of {len(self.items)}")
                return True
            self._send_item(msg.seq)
            self.last_requested = max(self.last_requested, msg.seq)
            self._arm_timer(now)
            return True
        if kind == "MISSION_ACK":
            if not self._for_us(msg):
                return False
            if msg.type != MAV_MISSION_ACCEPTED:
                self._finish(False, f"autopilot rejected the mission: {ACK_NAMES.get(msg.type, msg.type)}")
            elif self.last_requested < len(self.items) - 1:
                self._finish(False, f"autopilot accepted after only {self.last_requested + 1} of {len(self.items)} items")
            else:
                self._finish(True)
            return True
        return False

    def _resend(self) -> None:
        if self.last_requested < 0:
            self._send_count()
        else:
            self._send_item(self.last_requested)

    def _timeout_text(self) -> str:
        if self.last_requested < 0:
            return "the autopilot did not answer the mission upload"
        return f"upload stalled after item {self.last_requested} of {len(self.items)}"


class Download(Transfer):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.count: Optional[int] = None
        self.items: dict[int, MissionItem] = {}
        self.result: list[MissionItem] = []

    def start(self, now: float) -> None:
        self.send(self.mav.mission_request_list_encode(self.target_sys, self.target_comp, 0))
        self._arm_timer(now)

    def _request(self, seq: int) -> None:
        self.send(self.mav.mission_request_int_encode(self.target_sys, self.target_comp, seq, 0))

    def on_message(self, msg, now: float) -> bool:
        if self.done:
            return False
        kind = msg.get_type()
        if kind == "MISSION_COUNT":
            if not self._for_us(msg) or self.count is not None:
                return False
            self.count = msg.count
            self._arm_timer(now)
            if self.count == 0:
                self._complete()
            else:
                self._request(0)
            return True
        if kind in ("MISSION_ITEM_INT", "MISSION_ITEM"):
            if not self._for_us(msg) or self.count is None:
                return False
            expected = len(self.items)
            if msg.seq != expected:
                return True  # duplicate or out of order: the timer re-requests what we need
            if kind == "MISSION_ITEM_INT":
                x, y = msg.x, msg.y
            else:
                x, y = int(round(msg.x * 1e7)), int(round(msg.y * 1e7))
            self.items[msg.seq] = from_wire(msg.seq, msg.frame, msg.command,
                                            (msg.param1, msg.param2, msg.param3, msg.param4), x, y, msg.z)
            self._arm_timer(now)
            if len(self.items) >= self.count:
                self._complete()
            else:
                self._request(len(self.items))
            return True
        return False

    def _complete(self) -> None:
        self.send(self.mav.mission_ack_encode(self.target_sys, self.target_comp, MAV_MISSION_ACCEPTED, 0))
        self.result = [self.items[i] for i in range(self.count or 0)]
        self._finish(True)

    def _resend(self) -> None:
        if self.count is None:
            self.send(self.mav.mission_request_list_encode(self.target_sys, self.target_comp, 0))
        else:
            self._request(len(self.items))

    def _timeout_text(self) -> str:
        if self.count is None:
            return "the autopilot did not answer the mission read-back"
        return f"read-back stalled at item {len(self.items)} of {self.count}"
