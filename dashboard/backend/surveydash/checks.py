"""What the operator sees: pre-upload checks and the single "next action" prompt.

Both are pure functions of a `Context` snapshot so every rule is unit-tested
(tests/test_checks.py) and the UI never invents state of its own.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from .models import Sortie

CheckLevel = Literal["ok", "warn", "block"]
PromptLevel = Literal["info", "action", "good", "warning", "critical"]

# MISSION_CURRENT.mission_state (MAVLink MISSION_STATE)
MISSION_STATE_NOT_STARTED = 2


@dataclass
class Check:
    id: str
    level: CheckLevel
    label: str
    detail: str = ""


@dataclass
class Prompt:
    level: PromptLevel
    title: str
    detail: str = ""
    step: Literal["field", "plan", "fly"] = "fly"


@dataclass
class NextSortie:
    n: int
    total: int
    passes: int
    est_s: float
    budget_s: float


@dataclass
class Context:
    link_ok: bool = False
    armed: bool = False
    mode: str = "?"
    gps_fix: int = 0
    sats: int = 0
    field_distance_m: Optional[float] = None
    max_home_distance_m: float = 1000.0
    transfer_busy: bool = False
    mission_seq: int = -1
    mission_state: Optional[int] = None
    rest_v: Optional[float] = None
    rest_pct: Optional[int] = None
    rest_source: Optional[str] = None
    min_start_pct: float = 40.0
    capture: Optional[dict] = None          # None = capture service not configured
    capture_min_free_gb: float = 20.0
    camera_profile: str = ""                # config `camera`: what the dashboard plans for
    camera_mount: Optional[dict] = None     # that profile's {"mount_yaw_deg", "blocked_px"}
    plan_camera: Optional[str] = None       # the profile the survey's plan was made for
    job_id: Optional[str] = None
    energy_source: str = "placeholder"
    energy_full_min: float = 0.0
    has_boundary: bool = False
    plan_error: Optional[str] = None
    total_passes: int = 0
    passes_done: int = 0
    next: Optional[NextSortie] = None
    split_error: Optional[str] = None
    first_insufficient: bool = False
    current: Optional[Sortie] = None
    fc_matches: Optional[bool] = None
    flying_label: str = ""
    flight_progressed: bool = False
    pack_swapped: bool = False              # the autopilot rebooted since the last landing


def resume_hazard(ctx: Context) -> bool:
    """Safety net: the autopilot reports a stopped mission part-way through while disarmed, so
    entering AUTO could start the new sortie at that item instead of the takeoff.
    ArduCopter 4.7.2 resets the mission on every disarm (AP_Arming_Copter::disarm), so on our
    firmware this does not fire after a landing (SITL, 9 Nov). Kept in case firmware or vehicle
    type changes; tests/test_drill.py still exercises it with a simulated vehicle that keeps the index."""
    return (ctx.link_ok and not ctx.armed and ctx.mission_state == MISSION_STATE_NOT_STARTED
            and ctx.mission_seq > 1)


def panel_switch(capture: Optional[dict]) -> str:
    """The pilot's name for the panel-shot switch: the RC channel the capture service watches
    (reminders.panel_rc_channel; RC12 on our drone, RC8 in SITL)."""
    n = ((capture or {}).get("fc_camera") or {}).get("panel_rc")
    return f"RC{n}" if n else "the panel switch"


def survey_check(ctx: Context) -> Optional[Check]:
    """Will this survey's photos go to its own session folder on the Jetson?"""
    c = ctx.capture or {}
    if not ctx.job_id or not ctx.has_boundary or not c.get("reachable"):
        return None
    if c.get("survey_set") != ctx.job_id:
        return Check("capture_survey", "warn", "Capture service has not taken this survey yet",
                     "Photos would be filed by GPS position only and may share a folder with another survey. "
                     "Wait a few seconds; if it stays, update the capture service on the Jetson.")
    if c.get("survey_id") != ctx.job_id and not str(c.get("next_panel_tag") or "").startswith("post_"):
        return Check("capture_survey", "warn", "Photos will not go to this survey's folder",
                     f"The capture service is filing into {c.get('session') or '?'}: the drone's GPS position is "
                     "far from this survey's boundary.")
    return None


def mount_check(ctx: Context) -> Optional[Check]:
    """Do the capture service's mask and mount (camera.mask_px / mount_yaw_deg in /etc/surveycam.yaml)
    match the dashboard's camera profile? Turning the camera means changing both files."""
    have, want = (ctx.capture or {}).get("camera_mount"), ctx.camera_mount
    if not have or not want:
        return None                         # an older capture service does not report it
    same = (float(have.get("mount_yaw_deg") or 0) % 360 == float(want["mount_yaw_deg"]) % 360
            and [list(r) for r in have.get("mask_px") or []] == [list(r) for r in want["blocked_px"]])
    if same:
        return None
    return Check("camera_mount", "block", "Capture service is set up for another camera mount",
                 f"It masks {have.get('mask_px')} with the camera turned {have.get('mount_yaw_deg')}°; the dashboard "
                 f"plans for {ctx.camera_profile}: {want['blocked_px']}, turned {want['mount_yaw_deg']}°. Set "
                 "camera.mask_px and camera.mount_yaw_deg in /etc/surveycam.yaml to the dashboard's profile "
                 "(or `camera` in the dashboard's config to the camera on the drone), then restart that service.")


def capture_checks(ctx: Context) -> list[Check]:
    c = ctx.capture
    if c is None:
        return []
    if not c.get("reachable"):
        return [Check("capture", "warn", "Capture service not reachable",
                      "No image counts or panel reminders. Check the Jetson and capture.url.")]
    out = []
    mc = mount_check(ctx)
    if mc:
        out.append(mc)
    if not c.get("camera_ok"):
        out.append(Check("camera", "warn", "Camera not working", str(c.get("camera_error") or "")))
    elif c.get("light_low"):
        out.append(Check("light", "warn", "Too dark for sharp photos",
                         "The camera is at its longest exposure and highest gain, so the photos will come "
                         "out dark. Fly in better light (sun well up, not near sunset)."))
    free = c.get("free_gb")
    if isinstance(free, (int, float)) and 0 <= free < ctx.capture_min_free_gb:
        out.append(Check("disk", "warn", f"Jetson disk low: {free:.0f} GB free"))
    fc = c.get("fc_camera") or {}
    if fc.get("cam1_type") is not None and fc["cam1_type"] != 5:
        out.append(Check("cam_trigger", "block", f"Autopilot will not trigger the camera (CAM1_TYPE={fc['cam1_type']})",
                         "Set CAM1_TYPE=5 (ardupilot/params/survey_capture.parm) and reboot the Pixhawk. "
                         "In SITL: start sim_vehicle.py from the folder whose eeprom.bin has the survey "
                         "parameters, or load the .parm file again."))
    if fc.get("panel_rc") and fc.get("panel_rc_option") is not None and fc["panel_rc_option"] != 9:
        out.append(Check("panel_switch", "warn", f"Panel-shot switch is off (RC{fc['panel_rc']}_OPTION="
                                                 f"{fc['panel_rc_option']})",
                         f"Set RC{fc['panel_rc']}_OPTION=9 (camera trigger) for the grey-panel shots."))
    sv = survey_check(ctx)
    if sv:
        out.append(sv)
    if c.get("writer_errors"):
        out.append(Check("writer", "warn", f"{c['writer_errors']} image write errors", str(c.get("writer_last_error") or "")))
    if not out:
        out.append(Check("capture", "ok", "Camera ready", f"{free:.0f} GB free" if isinstance(free, (int, float)) else ""))
    return out


def upload_checks(ctx: Context) -> list[Check]:
    out: list[Check] = []
    out.append(Check("link", "ok", "Telemetry") if ctx.link_ok else
               Check("link", "block", "No telemetry from the autopilot", "Check the MAVLink connection."))
    out.append(Check("armed", "block", "Vehicle is armed", "Missions are only uploaded on the ground, disarmed.")
               if ctx.armed else Check("armed", "ok", "Disarmed"))
    if ctx.transfer_busy:
        out.append(Check("transfer", "block", "Another mission transfer is running"))
    if ctx.gps_fix >= 3:
        out.append(Check("gps", "ok", f"GPS {ctx.gps_fix}D fix, {ctx.sats} satellites"))
    else:
        out.append(Check("gps", "block", "Waiting for a 3D GPS fix", f"Now: fix type {ctx.gps_fix}, {ctx.sats} satellites."))
    if ctx.field_distance_m is None:
        out.append(Check("distance", "warn", "Home position unknown", "Distance to the field is not checked yet."))
    elif ctx.field_distance_m > ctx.max_home_distance_m:
        out.append(Check("distance", "block", f"Drone is {ctx.field_distance_m / 1000:.1f} km from the field",
                         "Wrong field or wrong survey? Limit: "
                         f"{ctx.max_home_distance_m:.0f} m (limits.max_home_distance_m)."))
    else:
        out.append(Check("distance", "ok", f"Drone {ctx.field_distance_m:.0f} m from the field"))
    if ctx.plan_error:
        out.append(Check("plan", "block", "Plan is not valid", ctx.plan_error))
    elif ctx.plan_camera and ctx.camera_profile and ctx.plan_camera != ctx.camera_profile:
        out.append(Check("plan", "block", f"Planned for another camera ({ctx.plan_camera})",
                         f"The dashboard is set up for {ctx.camera_profile} (config `camera`). Not flown yet: change "
                         "any plan setting and it is planned again for this camera. Already flown: finish it with "
                         f"`camera: {ctx.plan_camera}` and that camera mount, or start a new survey."))
    elif ctx.split_error:
        out.append(Check("plan", "block", "Cannot split into sorties", ctx.split_error))
    elif ctx.next is None:
        out.append(Check("plan", "block", "Nothing left to fly" if ctx.total_passes else "No plan yet"))
    else:
        out.append(Check("plan", "ok", f"Sortie {ctx.next.n}: {ctx.next.passes} passes, "
                                       f"{ctx.next.est_s / 60:.1f} of {ctx.next.budget_s / 60:.1f} min"))
    if ctx.rest_v is None:
        out.append(Check("battery", "block", "Pack resting voltage unknown",
                         "Wait for a reading while disarmed, or enter the voltage measured with a meter."))
    elif ctx.rest_pct is not None and ctx.rest_pct < ctx.min_start_pct:
        out.append(Check("battery", "block", f"Pack at about {ctx.rest_pct} %",
                         f"Below the {ctx.min_start_pct:.0f} % minimum to start a sortie. Swap the pack."))
    elif ctx.first_insufficient:
        out.append(Check("battery", "block", f"Pack at about {ctx.rest_pct} % cannot fly a single pass",
                         "Swap the pack."))
    else:
        src = "meter" if ctx.rest_source == "manual" else "telemetry"
        out.append(Check("battery", "ok", f"Pack {ctx.rest_v:.1f} V at rest, about {ctx.rest_pct} % ({src})"))
    if ctx.energy_source != "flight-log":
        out.append(Check("energy", "warn", f"Flight time is a placeholder ({ctx.energy_full_min:g} min per pack)",
                         "Sorties are sized from the config until docs/flight-log.csv has 3 measured flights."))
    if resume_hazard(ctx):
        out.append(Check("resume", "warn", f"Autopilot stopped at item {ctx.mission_seq} last time",
                         "It will start the next mission there, not at the takeoff. Reboot the Pixhawk after "
                         "uploading (a battery swap does this)."))
    out.extend(capture_checks(ctx))
    return out


def _pre_panel_hint(ctx: Context) -> str:
    tag = (ctx.capture or {}).get("next_panel_tag") or ""
    if ctx.capture and ctx.capture.get("reachable") and tag.startswith("pre_"):
        return f"Take the pre-flight panel shot ({tag}) if you have not, then "
    return ""


def next_action(ctx: Context) -> Prompt:
    cur = ctx.current
    if not ctx.link_ok:
        return Prompt("critical", "No telemetry from the autopilot",
                      "The dashboard cannot see the drone. Mission Planner on the radio is the backup GCS.")
    if ctx.armed:
        if ctx.fc_matches is False or cur is None or cur.status not in ("uploaded", "flying", "landed"):
            return Prompt("critical", "Armed with a mission the dashboard did not upload",
                          "Coverage is not being tracked. Fly it from Mission Planner or land and upload a sortie.")
        n_txt = f"Sortie {cur.n}"
        if ctx.mode == "AUTO":
            return Prompt("info", f"Flying {n_txt.lower()}", ctx.flying_label or "In AUTO.")
        if ctx.mode in ("RTL", "LAND", "SMART_RTL"):
            return Prompt("warning", f"{n_txt}: {ctx.mode}",
                          "Coming home. The dashboard will plan the rest of the field from where it stopped.")
        if cur.status == "flying" and ctx.flight_progressed:
            return Prompt("warning", f"Pilot control ({ctx.mode})",
                          f"{n_txt} is paused. Switch to AUTO to continue, or RTL to end it; "
                          "the next sortie resumes from the last covered point.")
        cap = ctx.capture or {}
        if cap.get("reachable") and cap.get("recording") and cap.get("flight_pre_panel") is False:
            return Prompt("warning", f"No pre-flight panel shot ({cap.get('flight') or 'this flight'})",
                          f"Disarm, flick {panel_switch(cap)} over the grey panel, then arm again: disarming before AUTO does "
                          f"not use up {n_txt.lower()}. Or switch to AUTO to fly without it.")
        return Prompt("action", f"Switch to AUTO to start {n_txt.lower()}",
                      "Armed in " + ctx.mode + ". AUTO on the RC starts the takeoff.")

    # disarmed
    if not ctx.has_boundary:
        return Prompt("action", "Draw the field boundary", "Click the corners on the map, or import a KML / .poly file.",
                      "field")
    if ctx.plan_error:
        return Prompt("warning", "The plan needs attention", ctx.plan_error, "plan")
    if ctx.total_passes and ctx.passes_done >= ctx.total_passes:
        return Prompt("good", "Field complete",
                      f"All {ctx.total_passes} passes covered. Take the post-flight panel shot before unplugging.")
    if ctx.split_error:
        return Prompt("warning", "Cannot split the field into sorties", ctx.split_error, "fly")

    tag = (ctx.capture or {}).get("next_panel_tag") or ""
    if cur and cur.status == "landed" and ctx.capture and ctx.capture.get("reachable") and tag.startswith("post_"):
        return Prompt("action", f"Take the post-flight panel shot ({tag})",
                      f"Hold the drone over the grey panel and flick {panel_switch(ctx.capture)}. Then swap the battery.")
    if cur and cur.status == "uploaded" and ctx.fc_matches:
        if resume_hazard(ctx):
            return Prompt("critical", "Reboot the Pixhawk before arming",
                          f"The autopilot would start sortie {cur.n} at item {ctx.mission_seq} instead of the "
                          "takeoff, because the last mission stopped there.")
        total = ctx.next.total if ctx.next else cur.n
        hint = _pre_panel_hint(ctx)
        detail = hint + "arm in Loiter and switch to AUTO on the RC." if hint else "Arm in Loiter and switch to AUTO on the RC."
        return Prompt("action", f"Sortie {cur.n}/{max(total, cur.n)} uploaded", detail)
    if cur and cur.status == "uploaded" and ctx.fc_matches is None:
        return Prompt("info", "Checking the autopilot's mission",
                      f"Reading the mission back to confirm it is still sortie {cur.n}.")
    if cur and cur.status == "uploaded" and ctx.fc_matches is False:
        return Prompt("warning", "The autopilot's mission has changed",
                      f"It no longer matches sortie {cur.n}. Upload again before flying.")
    if ctx.next is None:
        return Prompt("info", "Nothing to upload", "", "plan")
    if ctx.rest_v is None:
        return Prompt("info", "Measuring the pack",
                      "Waiting for a resting voltage (disarmed, low current). Or enter a meter reading.")
    if ctx.first_insufficient or (ctx.rest_pct is not None and ctx.rest_pct < ctx.min_start_pct):
        return Prompt("warning", f"Swap the pack (about {ctx.rest_pct} %)",
                      f"Sortie {ctx.next.n} needs at least {ctx.min_start_pct:.0f} % to start.")
    verb = "Swap the battery, then upload" if cur and cur.status == "landed" and not ctx.pack_swapped else "Upload"
    return Prompt("action", f"{verb} sortie {ctx.next.n}/{ctx.next.total}",
                  f"{ctx.next.passes} passes, about {ctx.next.est_s / 60:.0f} min. Review the checks below.")
