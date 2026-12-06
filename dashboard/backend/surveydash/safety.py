"""Safety rules, enforced in code rather than by convention.

1. Outbound allowlist. Every MAVLink message the dashboard sends passes through `SafeSender`. It
   only lets through heartbeats, two read-only requests (message interval / request message) and
   the mission upload/download handshake. Arming, mode changes (including GUIDED), takeoff
   commands, MISSION_SET_CURRENT, RC overrides, position targets and parameter writes are refused
   with `SafetyViolation`. tests/test_safety.py also scans the source for any way around it.
2. Mission writes only while disarmed. MISSION_COUNT and MISSION_ITEM_INT are refused while the
   vehicle reports armed, even if a caller forgot to check.
3. Mission content check. `validate_mission` re-checks every item against the plan before upload:
   only the six commands the planner uses, takeoff first, RTL last, one altitude, every waypoint
   near the field and within range of home, the camera off before RTL, and headings (CONDITION_YAW)
   only in a plan for a turned camera, each one a pass bearing plus the plan's yaw offset.
4. Own system id. The dashboard identifies as its own GCS (default 245). Never 255: that is Mission
   Planner's, which stays connected as the backup GCS on the radio.
"""
from __future__ import annotations

from typing import Callable, Sequence

from . import geo
from .mission import (CONDITION_YAW, DO_CHANGE_SPEED, DO_SET_CAM_TRIGG_DIST, FRAME_GLOBAL_RELATIVE_ALT,
                      FRAME_GLOBAL_RELATIVE_ALT_INT, NAV_RETURN_TO_LAUNCH, NAV_TAKEOFF, NAV_WAYPOINT, heading)
from .optics import wrap180
from .models import LatLonT, MissionItem, Plan, SurveyParams

MAV_CMD_SET_MESSAGE_INTERVAL = 511
MAV_CMD_REQUEST_MESSAGE = 512

ALLOWED_MESSAGES = frozenset({
    "HEARTBEAT", "COMMAND_LONG",
    "MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_REQUEST_LIST", "MISSION_REQUEST_INT", "MISSION_ACK",
})
ALLOWED_COMMANDS = frozenset({MAV_CMD_SET_MESSAGE_INTERVAL, MAV_CMD_REQUEST_MESSAGE})
MISSION_WRITE_MESSAGES = frozenset({"MISSION_COUNT", "MISSION_ITEM_INT"})
MISSION_MESSAGES = frozenset({"MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_REQUEST_LIST",
                              "MISSION_REQUEST_INT", "MISSION_ACK"})
ALLOWED_MISSION_COMMANDS = frozenset({NAV_WAYPOINT, NAV_TAKEOFF, NAV_RETURN_TO_LAUNCH, CONDITION_YAW,
                                      DO_CHANGE_SPEED, DO_SET_CAM_TRIGG_DIST})
RESERVED_SYSIDS = frozenset({255})


class SafetyViolation(RuntimeError):
    """Raised instead of sending something the dashboard must never send."""


def check_own_sysid(sysid: int) -> None:
    if not 1 <= int(sysid) <= 254 or sysid in RESERVED_SYSIDS:
        raise ValueError(f"mavlink.system_id {sysid} is not allowed: use 1..254 and never 255 (Mission Planner)")


class SafeSender:
    """The only path from the dashboard to the autopilot."""

    def __init__(self, raw_send: Callable[[object], None], is_armed: Callable[[], bool]):
        self._raw_send = raw_send
        self._is_armed = is_armed
        self.sent = 0

    def send(self, msg) -> None:
        kind = msg.get_type()
        if kind not in ALLOWED_MESSAGES:
            raise SafetyViolation(f"{kind} is not on the dashboard's outbound allowlist")
        if kind == "COMMAND_LONG" and msg.command not in ALLOWED_COMMANDS:
            raise SafetyViolation(f"COMMAND_LONG {msg.command} is not allowed (only message-interval requests)")
        if kind in MISSION_MESSAGES and getattr(msg, "mission_type", 0) != 0:
            raise SafetyViolation("only regular missions are transferred (no fence or rally changes)")
        if kind in MISSION_WRITE_MESSAGES and self._is_armed():
            raise SafetyViolation("mission upload refused: the vehicle is armed")
        if kind == "MISSION_ITEM_INT" and msg.command not in ALLOWED_MISSION_COMMANDS:
            raise SafetyViolation(f"mission command {msg.command} is not one the planner produces")
        self.sent += 1
        self._raw_send(msg)


def validate_mission(items: Sequence[MissionItem], plan: Plan, params: SurveyParams,
                     boundary: Sequence[LatLonT], home: LatLonT, max_home_distance_m: float) -> list[str]:
    """Independent re-check of a built mission. Returns problems; empty means it may be uploaded."""
    errors: list[str] = []
    if len(items) < 5:
        return [f"mission has only {len(items)} items"]
    if [it.seq for it in items] != list(range(len(items))):
        errors.append("mission items are not numbered 0..n-1")
    if items[1].command != NAV_TAKEOFF:
        errors.append("item 1 must be TAKEOFF")
    if items[-1].command != NAV_RETURN_TO_LAUNCH:
        errors.append("the last item must be RETURN_TO_LAUNCH")
    frame = geo.LocalFrame(plan.origin)
    poly = [frame.to_xy(p) for p in boundary]
    home_xy = frame.to_xy(home)
    margin = max(params.lead_in_m, params.overshoot_m) + 5.0
    headings = [heading(plan, p.bearing_deg) for p in plan.passes]
    camera_on = False
    prev_wp = None          # position of the last waypoint
    leg_yaw = None          # CONDITION_YAW since the last waypoint: the heading of the leg flown from it
    for it in items[1:]:
        if it.command not in ALLOWED_MISSION_COMMANDS:
            errors.append(f"item {it.seq}: command {it.command} is not allowed")
            continue
        if it.command == NAV_TAKEOFF and abs(it.alt - params.alt_m) > 0.01:
            errors.append(f"item {it.seq}: takeoff altitude {it.alt} m is not the survey altitude")
        if it.command == NAV_WAYPOINT:
            if it.frame not in (FRAME_GLOBAL_RELATIVE_ALT, FRAME_GLOBAL_RELATIVE_ALT_INT):
                errors.append(f"item {it.seq}: waypoint altitude must be relative to home")
            if abs(it.alt - params.alt_m) > 0.01 or not 10 <= it.alt <= 120:
                errors.append(f"item {it.seq}: altitude {it.alt} m is not the survey altitude {params.alt_m} m")
            p = frame.to_xy((it.lat, it.lon))
            off = geo.distance_to_polygon(p, poly)
            if off > margin:
                errors.append(f"item {it.seq}: waypoint is {off:.0f} m outside the field")
            if geo.dist(p, home_xy) > max_home_distance_m:
                errors.append(f"item {it.seq}: waypoint is {geo.dist(p, home_xy):.0f} m from home "
                              f"(limit {max_home_distance_m:.0f} m)")
            if camera_on and plan.yaw_offset_deg and prev_wp is not None:
                want = heading(plan, geo.bearing_deg(prev_wp, p))
                if leg_yaw is None or abs(wrap180(leg_yaw - want)) > 1.0:
                    errors.append(f"item {it.seq}: the camera is on but the drone is not held at {want:g} deg "
                                  f"on the leg to this waypoint")
            prev_wp, leg_yaw = p, None
        if it.command == DO_CHANGE_SPEED and not (1.0 <= it.params[1] <= 10.0 and abs(it.params[1] - params.speed_ms) < 0.01):
            errors.append(f"item {it.seq}: speed {it.params[1]} m/s is not the survey speed")
        if it.command == DO_SET_CAM_TRIGG_DIST:
            d = it.params[0]
            if d == 0:
                camera_on = False
            elif abs(d - plan.trigger_m) < 0.01:
                camera_on = True
            else:
                errors.append(f"item {it.seq}: trigger distance {d} m is not the planned {plan.trigger_m} m")
        if it.command == CONDITION_YAW:
            if not plan.yaw_offset_deg:
                errors.append(f"item {it.seq}: CONDITION_YAW in a plan where the drone faces the way it flies")
            elif tuple(it.params[1:]) != (0.0, 0.0, 0.0):
                errors.append(f"item {it.seq}: CONDITION_YAW must be an absolute heading at the default rate")
            elif not any(abs(wrap180(it.params[0] - h)) < 0.15 for h in headings):
                errors.append(f"item {it.seq}: heading {it.params[0]} is not a pass bearing plus the "
                              f"{plan.yaw_offset_deg:g} deg yaw offset")
            leg_yaw = it.params[0]
        if it.command == NAV_RETURN_TO_LAUNCH and camera_on:
            errors.append("the camera is still triggering when RTL starts")
    return errors
