"""AUTO mission for one sortie, plus .waypoints export and read-back comparison.

Layout (seq 0 is home, which ArduPilot keeps for itself):

    0  home
    1  NAV_TAKEOFF            survey altitude (pilot arms in Loiter, switches to AUTO, raises throttle)
    2  DO_CHANGE_SPEED        survey speed
       per piece of pass:
    .  NAV_WAYPOINT           lead-in start (only if lead_in_m > 0)
    .  NAV_WAYPOINT           entry: camera on here
    .  DO_SET_CAM_TRIGG_DIST  trigger_m, shoot one immediately
    .  NAV_WAYPOINT           exit
    .  DO_SET_CAM_TRIGG_DIST  0 = camera off for the turn
    .  NAV_WAYPOINT           overshoot end (only if overshoot_m > 0)
    n  NAV_RETURN_TO_LAUNCH

The camera is switched off for every turn, so no photos are taken banked (findings, 7 Nov:
14-18 deg roll shots during lane turns). Collinear waypoints are flown through without stopping
(ArduCopter S-curves), so the extra entry/exit waypoints cost no time.

A plan with a yaw offset (camera turned on its mount, `Plan.yaw_offset_deg`) adds CONDITION_YAW
(absolute heading = pass bearing + offset) after the takeoff and after every waypoint: each new
waypoint puts ArduCopter's yaw back to WP_YAW_BEHAVIOR (face the next waypoint), and a CONDITION_YAW
that follows it takes the heading back in the same autopilot cycle (Copter-4.6.3 `verify_yaw`).
It goes before the camera item when the heading stays the same: it completes at once (the 13 Nov
passes held their heading within 0.33 deg, it needs 2), and a camera item first would let the
"face the waypoint" heading through for one cycle and swing the drone. Where the drone turns for
the next pass it goes after the camera-off item, so the camera stops at once:

    after TAKEOFF:    DO_CHANGE_SPEED, CONDITION_YAW (first pass)
    lead-in:          CONDITION_YAW
    entry:            CONDITION_YAW, DO_SET_CAM_TRIGG_DIST d
    exit:             CONDITION_YAW, DO_SET_CAM_TRIGG_DIST 0   (no overshoot: camera off, then next pass's yaw)
    overshoot:        CONDITION_YAW (next pass; none before the RTL, which turns for home itself)
"""
from __future__ import annotations

import hashlib
import json
from typing import Sequence

from .models import LatLonT, MissionItem, Plan, SurveyParams, Work
from .planner import point_on_pass

NAV_WAYPOINT = 16
NAV_RETURN_TO_LAUNCH = 20
NAV_TAKEOFF = 22
CONDITION_YAW = 115
DO_CHANGE_SPEED = 178
DO_SET_CAM_TRIGG_DIST = 206

FRAME_GLOBAL = 0
FRAME_MISSION = 2
FRAME_GLOBAL_RELATIVE_ALT = 3
FRAME_GLOBAL_RELATIVE_ALT_INT = 6

COMMAND_NAMES = {NAV_WAYPOINT: "WAYPOINT", NAV_RETURN_TO_LAUNCH: "RETURN_TO_LAUNCH", NAV_TAKEOFF: "TAKEOFF",
                 CONDITION_YAW: "CONDITION_YAW", DO_CHANGE_SPEED: "DO_CHANGE_SPEED",
                 DO_SET_CAM_TRIGG_DIST: "DO_SET_CAM_TRIGG_DIST"}
NAV_WITH_POSITION = {NAV_WAYPOINT}


def build_sortie(plan: Plan, params: SurveyParams, work: Sequence[Work], home: LatLonT,
                 home_alt_msl: float = 0.0) -> list[MissionItem]:
    if not work:
        raise ValueError("a sortie needs at least one piece of a pass")
    passes = {p.id: p for p in plan.passes}
    alt = round(params.alt_m, 2)
    items: list[MissionItem] = []

    def add(command, frame=FRAME_MISSION, params4=(0.0, 0.0, 0.0, 0.0), pos=None, role="", w=None, alt_=0.0):
        lat, lon = pos if pos else (0.0, 0.0)
        items.append(MissionItem(seq=len(items), command=command, frame=frame, params=params4, lat=lat, lon=lon,
                                 alt=alt_, role=role, work=w))

    def yaw(i: int) -> None:
        """Hold the drone at piece i's heading on the leg that starts here (nothing without a yaw offset)."""
        if plan.yaw_offset_deg and i < len(work):
            add(CONDITION_YAW, params4=(heading(plan, passes[work[i].pass_id].bearing_deg), 0.0, 0.0, 0.0),
                role="yaw", w=i)

    add(NAV_WAYPOINT, FRAME_GLOBAL, pos=home, role="home", alt_=round(home_alt_msl, 2))
    add(NAV_TAKEOFF, FRAME_GLOBAL_RELATIVE_ALT, role="takeoff", alt_=alt)
    add(DO_CHANGE_SPEED, params4=(1.0, round(params.speed_ms, 2), -1.0, 0.0), role="speed")
    yaw(0)
    for i, w in enumerate(work):
        p = passes[w.pass_id]
        if not (0 <= w.from_m < w.to_m <= p.length_m + 0.01):
            raise ValueError(f"work {w} is outside pass {p.id} (0..{p.length_m} m)")
        if params.lead_in_m > 0:
            add(NAV_WAYPOINT, FRAME_GLOBAL_RELATIVE_ALT, pos=point_on_pass(p, w.from_m - params.lead_in_m),
                role="lead_in", w=i, alt_=alt)
            yaw(i)
        add(NAV_WAYPOINT, FRAME_GLOBAL_RELATIVE_ALT, pos=point_on_pass(p, w.from_m), role="entry", w=i, alt_=alt)
        yaw(i)
        add(DO_SET_CAM_TRIGG_DIST, params4=(round(plan.trigger_m, 2), 0.0, 1.0, 0.0), role="trig_on", w=i)
        add(NAV_WAYPOINT, FRAME_GLOBAL_RELATIVE_ALT, pos=point_on_pass(p, w.to_m), role="exit", w=i, alt_=alt)
        if params.overshoot_m > 0:
            yaw(i)
            add(DO_SET_CAM_TRIGG_DIST, role="trig_off", w=i)
            add(NAV_WAYPOINT, FRAME_GLOBAL_RELATIVE_ALT, pos=point_on_pass(p, w.to_m + params.overshoot_m),
                role="overshoot", w=i, alt_=alt)
        else:
            add(DO_SET_CAM_TRIGG_DIST, role="trig_off", w=i)
        yaw(i + 1)
    add(NAV_RETURN_TO_LAUNCH, role="rtl")
    return items


def heading(plan: Plan, bearing_deg: float) -> float:
    """The drone's heading (0..360) on a pass flown along `bearing_deg`."""
    return round(bearing_deg + plan.yaw_offset_deg, 1) % 360.0


def to_wire(item: MissionItem) -> dict:
    """Fields for MISSION_ITEM_INT (lat/lon as degE7)."""
    return dict(seq=item.seq, frame=item.frame, command=item.command, current=0, autocontinue=1,
                param1=item.params[0], param2=item.params[1], param3=item.params[2], param4=item.params[3],
                x=int(round(item.lat * 1e7)), y=int(round(item.lon * 1e7)), z=float(item.alt))


def from_wire(seq: int, frame: int, command: int, params4, x: int, y: int, z: float) -> MissionItem:
    return MissionItem(seq=seq, command=command, frame=frame, params=tuple(float(v) for v in params4),
                       lat=x / 1e7, lon=y / 1e7, alt=float(z))


def waypoints_file(items: Sequence[MissionItem]) -> str:
    """QGC WPL 110 text: opens in Mission Planner (Plan tab -> Load WP File) as a backup."""
    lines = ["QGC WPL 110"]
    for it in items:
        lines.append("\t".join(str(v) for v in [
            it.seq, 1 if it.seq == 0 else 0, it.frame, it.command,
            *(f"{p:.6f}" for p in it.params), f"{it.lat:.8f}", f"{it.lon:.8f}", f"{it.alt:.6f}", 1]))
    return "\n".join(lines) + "\n"


def _frame_class(frame: int) -> str:
    return {FRAME_GLOBAL_RELATIVE_ALT: "rel", FRAME_GLOBAL_RELATIVE_ALT_INT: "rel"}.get(frame, "abs" if frame in (0, 5) else "other")


def _canonical(it: MissionItem) -> list:
    if it.command in NAV_WITH_POSITION:
        return [it.command, _frame_class(it.frame), int(round(it.lat * 1e7)), int(round(it.lon * 1e7)), round(it.alt, 2)]
    if it.command == NAV_TAKEOFF:
        return [it.command, round(it.alt, 2)]
    if it.command == DO_CHANGE_SPEED:
        return [it.command, round(it.params[1], 2)]
    if it.command == DO_SET_CAM_TRIGG_DIST:
        return [it.command, round(it.params[0], 2), int(round(it.params[2]))]
    if it.command == CONDITION_YAW:
        return [it.command, round(it.params[0], 1), *(int(round(v)) for v in it.params[1:])]
    return [it.command]


def digest(items: Sequence[MissionItem]) -> str:
    """Short fingerprint of what the vehicle will fly (home excluded: ArduPilot rewrites it)."""
    body = json.dumps([_canonical(it) for it in items[1:]], separators=(",", ":"))
    return hashlib.sha1(body.encode()).hexdigest()[:10]


def compare(sent: Sequence[MissionItem], got: Sequence[MissionItem], limit: int = 8) -> list[str]:
    """Differences between the uploaded mission and the one read back, as operator-readable lines."""
    if len(sent) != len(got):
        return [f"autopilot holds {len(got)} items, the dashboard sent {len(sent)}"]
    out = []
    for a, b in zip(sent[1:], got[1:]):
        if _canonical(a) != _canonical(b):
            out.append(f"item {a.seq}: sent {COMMAND_NAMES.get(a.command, a.command)} {_canonical(a)[1:]}, "
                       f"read back {COMMAND_NAMES.get(b.command, b.command)} {_canonical(b)[1:]}")
            if len(out) >= limit:
                break
    return out
