"""SITL proof for the camera turned 90 degrees on its mount (camera profile zedx-2.2mm-turned).

Plans one small field with the dashboard's own planner, once for the turned camera and once for the
camera facing forward (zedx-2.2mm), builds each sortie with mission.build_sortie, checks it with
validate_mission, uploads it, reads it back and flies it in AUTO in a 4 m/s gusty wind. This script
plays the pilot (AUTO + arm, AUTO_OPTIONS 3), as capture/tests/sitl_test.py does. Per sortie:

  - the autopilot holds exactly the mission that was sent (CONDITION_YAW included)
  - the heading stays within 3 deg of the plan on every pass (turned: also on every lead-in and
    overshoot): pass bearing - 90 for the turned camera, the pass bearing for the forward one
  - every photo (CAMERA_FEEDBACK) is taken at that heading; each pass gets its planned photos (+-1),
    the first within 3 m of the pass entry, so a CONDITION_YAW before the camera item does not delay it

usage, from dashboard/backend (kill leftover SITL first, docs/reference.md R9):
    .venv/bin/python tests/sitl_turned_camera.py ~/ardupilot
"""
import math
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

os.environ["MAVLINK20"] = "1"
from pymavlink import mavutil  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from surveydash import config, geo, mission  # noqa: E402
from surveydash.models import SurveyParams, Work  # noqa: E402
from surveydash.optics import Camera, wrap180  # noqa: E402
from surveydash.planner import plan_survey  # noqa: E402
from surveydash.safety import validate_mission  # noqa: E402

M = mavutil.mavlink
AP = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "ardupilot")
RUN = Path("/tmp/sitl_turned_camera")
HOME = (16.80200, 81.52400, 10.0)
FRAME = geo.LocalFrame(HOME[:2])
FIELD = [FRAME.to_ll(p) for p in [(20, 30), (160, 30), (160, 100), (20, 100)]]    # 140 x 70 m
PROFILES = ("zedx-2.2mm-turned", "zedx-2.2mm")
SPEEDUP = 5
PORT = 5760
PARAMS = """
CAM1_TYPE 5
AUTO_OPTIONS 3
WP_YAW_BEHAVIOR 1
SIM_WIND_SPD 4
SIM_WIND_DIR 45
SIM_WIND_TURB 1
"""
HELD_DEG = 3.0
FIRST_PHOTO_M = 3.0


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def fail(msg, sitl=None):
    if sitl is not None and sitl.poll() is None:
        sitl.terminate()
    print(f"\nFAIL: {msg}", file=sys.stderr, flush=True)
    if (RUN / "sitl.log").exists():
        tail = (RUN / "sitl.log").read_text(errors="replace").splitlines()[-15:]
        print("--- last lines of sitl.log ---\n" + "\n".join(tail), file=sys.stderr, flush=True)
    sys.exit(1)


def sortie_for(profile):
    cfg = config.load(None)
    cfg["camera"] = profile
    cam = Camera.from_config(config.resolve_camera(cfg))
    params = SurveyParams(alt_m=30, speed_ms=5, lead_in_m=10, overshoot_m=10)
    plan = plan_survey(FIELD, params, cam, HOME[:2])
    work = [Work(pass_id=p.id, from_m=0, to_m=p.length_m) for p in plan.passes]
    items = mission.build_sortie(plan, params, work, HOME[:2], HOME[2])
    problems = validate_mission(items, plan, params, FIELD, HOME[:2], 1000)
    return plan, work, items, problems


class Pilot:
    """The GCS link: mission transfer, AUTO + arm, and everything the checks need, recorded in flight."""

    def __init__(self, gcs):
        self.gcs = gcs
        self.hb_t = 0.0

    def recv(self, timeout=0.5, **kw):
        if time.time() - self.hb_t > 1.0:          # like Mission Planner: SITL talks to a GCS it hears
            self.gcs.mav.heartbeat_send(M.MAV_TYPE_GCS, M.MAV_AUTOPILOT_INVALID, 0, 0, M.MAV_STATE_ACTIVE)
            self.hb_t = time.time()
        m = self.gcs.recv_match(blocking=True, timeout=timeout, **kw)
        if m is not None and m.get_type() == "STATUSTEXT":
            log("  autopilot:", m.text)
        return m

    def upload(self, items):
        g = self.gcs
        g.mav.mission_count_send(g.target_system, 1, len(items), 0)
        end = time.time() + 30
        while time.time() < end:
            r = self.recv(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], timeout=5)
            if r is None:
                break
            if r.get_type() == "MISSION_ACK":
                if r.type != M.MAV_MISSION_ACCEPTED:
                    raise RuntimeError(f"mission refused (MAV_MISSION_RESULT {r.type})")
                return
            w = mission.to_wire(items[r.seq])
            g.mav.mission_item_int_send(g.target_system, 1, w["seq"], w["frame"], w["command"], w["current"],
                                        w["autocontinue"], w["param1"], w["param2"], w["param3"], w["param4"],
                                        w["x"], w["y"], w["z"], 0)
        raise RuntimeError("mission upload stalled")

    def download(self):
        g = self.gcs
        g.mav.mission_request_list_send(g.target_system, 1, 0)
        c = self.recv(type="MISSION_COUNT", timeout=5)
        if c is None:
            raise RuntimeError("no MISSION_COUNT")
        got = []
        for seq in range(c.count):
            for _ in range(5):
                g.mav.mission_request_int_send(g.target_system, 1, seq, 0)
                m = self.recv(type="MISSION_ITEM_INT", timeout=2)
                if m is not None and m.seq == seq:
                    got.append(mission.from_wire(m.seq, m.frame, m.command, (m.param1, m.param2, m.param3, m.param4),
                                                 m.x, m.y, m.z))
                    break
            else:
                raise RuntimeError(f"item {seq} not read back")
        g.mav.mission_ack_send(g.target_system, 1, M.MAV_MISSION_ACCEPTED, 0)
        return got

    def pump(self, wall_s):
        end = time.time() + wall_s
        while time.time() < end:
            self.recv(timeout=0.2)

    def fly(self):
        """AUTO + arm, then record until it lands: [(nav seq, heading)], [(lat, lon, heading)] per photo."""
        g = self.gcs
        g.set_mode("LOITER")            # entering AUTO again starts the new mission at its takeoff
        self.pump(1)
        g.set_mode("AUTO")
        for _ in range(30):
            g.mav.command_long_send(g.target_system, 1, M.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 0, 0, 0, 0, 0, 0)
            self.pump(2)
            if g.motors_armed():
                break
        else:
            raise RuntimeError("would not arm")
        log("  armed in AUTO")
        seq, samples, photos, t0 = -1, [], [], time.time()
        while time.time() - t0 < 900:
            m = self.recv()
            if m is None:
                continue
            kind = m.get_type()
            if kind == "MISSION_CURRENT":
                seq = m.seq
            elif kind == "ATTITUDE":
                samples.append((seq, math.degrees(m.yaw) % 360.0))
            elif kind == "CAMERA_FEEDBACK":
                photos.append((m.lat / 1e7, m.lng / 1e7, m.yaw % 360.0))
            elif kind == "HEARTBEAT" and m.get_srcSystem() == g.target_system and not g.motors_armed():
                log(f"  landed after {time.time() - t0:.0f} s wall")
                return samples, photos
        raise RuntimeError("still flying after 15 min")


def check(profile, plan, work, items, samples, photos):
    """Problems found in one flown sortie (empty = pass), and a one-line summary."""
    errors = []
    want = {p.id: mission.heading(plan, p.bearing_deg) for p in plan.passes}
    held = ("entry", "exit", "overshoot") if plan.yaw_offset_deg else ("exit",)
    legs = {it.seq: (it.role, work[it.work].pass_id) for it in items
            if it.command == mission.NAV_WAYPOINT and it.role in held}
    worst = {}
    for seq, yaw in samples:
        if seq in legs:
            role, pid = legs[seq]
            worst[(role, pid)] = max(worst.get((role, pid), 0.0), abs(wrap180(yaw - want[pid])))
    for (role, pid), err in sorted(worst.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        if err > HELD_DEG:
            errors.append(f"pass {pid + 1}, leg to {role}: heading off by up to {err:.1f} deg (limit {HELD_DEG})")
    missing = {legs[s] for s in legs} - set(worst)
    if missing:
        errors.append(f"no heading samples on legs {sorted(missing)}")

    origin = geo.LocalFrame(plan.origin)
    ends = {p.id: (origin.to_xy(p.a), origin.to_xy(p.b)) for p in plan.passes}
    per_pass = {p.id: [] for p in plan.passes}
    for lat, lon, yaw in photos:
        xy = origin.to_xy((lat, lon))
        pid = min(ends, key=lambda i: geo.point_segment_dist(xy, *ends[i]))
        per_pass[pid].append(geo.project(*ends[pid], xy))
        if abs(wrap180(yaw - want[pid])) > HELD_DEG:
            errors.append(f"photo on pass {pid + 1} at heading {yaw:.1f}, planned {want[pid]:.1f}")
    for p in plan.passes:
        got = per_pass[p.id]
        if abs(len(got) - p.shots) > 1:
            errors.append(f"pass {p.id + 1}: {len(got)} photos, planned {p.shots}")
        if got and abs(min(got)) > FIRST_PHOTO_M:
            errors.append(f"pass {p.id + 1}: first photo {min(got):.1f} m from the entry (limit {FIRST_PHOTO_M} m)")
    summary = (f"{profile}: {len(plan.passes)} passes, {plan.spacing_m} m lanes, trigger {plan.trigger_m} m, "
               f"yaw offset {plan.yaw_offset_deg:g}; worst held-leg heading error "
               f"{max(worst.values(), default=float('nan')):.2f} deg; photos {len(photos)} (planned {plan.images_est})")
    return errors, summary


def main():
    with socket.socket() as s:
        s.settimeout(0.5)
        if s.connect_ex(("127.0.0.1", PORT)) == 0:
            fail(f"port {PORT} in use: kill the leftover SITL first (docs/reference.md R9).")
    binary = AP / "build/sitl/bin/arducopter"
    if not binary.exists():
        fail(f"{binary} not found: build SITL first (./waf configure --board sitl && ./waf copter).")
    sorties = {}
    for profile in PROFILES:
        plan, work, items, problems = sortie_for(profile)
        if problems:
            fail(f"{profile}: validate_mission refused the built sortie: {problems}")
        sorties[profile] = (plan, work, items)
    shutil.rmtree(RUN, ignore_errors=True)
    RUN.mkdir(parents=True)
    (RUN / "test.parm").write_text(PARAMS)
    sitl = subprocess.Popen(
        [str(binary), "--model", "+", "--speedup", str(SPEEDUP), "-w", "-I0",
         "--defaults", f"{AP}/Tools/autotest/default_params/copter.parm,{RUN}/test.parm",
         "--home", f"{HOME[0]},{HOME[1]},{HOME[2]},0"],
        cwd=RUN, stdout=open(RUN / "sitl.log", "w"), stderr=subprocess.STDOUT)
    time.sleep(2)
    if sitl.poll() is not None:
        fail(f"SITL exited at startup (code {sitl.returncode}).", sitl)
    failures = []
    try:
        gcs = mavutil.mavlink_connection(f"tcp:127.0.0.1:{PORT}", source_system=255, source_component=190)
        if gcs.wait_heartbeat(timeout=30) is None:
            fail(f"no heartbeat from SITL on tcp:{PORT}", sitl)
        pilot = Pilot(gcs)
        gcs.mav.request_data_stream_send(gcs.target_system, 1, M.MAV_DATA_STREAM_ALL, 10, 1)
        t0 = time.time()
        while time.time() - t0 < 120:                  # GPS and EKF settle
            g = pilot.recv(type="GPS_RAW_INT", timeout=1)
            if g and g.fix_type >= 3 and time.time() - t0 > 25:
                break
        for profile, (plan, work, items) in sorties.items():
            log(f"{profile}: {len(items)} items, {len(plan.passes)} passes, yaw offset {plan.yaw_offset_deg:g}")
            pilot.upload(items)
            diffs = mission.compare(items, pilot.download())
            if diffs:
                failures.append(f"{profile}: read back differs: {diffs}")
                continue
            log("  uploaded and read back: identical")
            samples, photos = pilot.fly()
            errors, summary = check(profile, plan, work, items, samples, photos)
            log("  " + summary)
            failures += [f"{profile}: {e}" for e in errors]
    finally:
        if sitl.poll() is None:
            sitl.terminate()
    if failures:
        fail("\n  ".join([""] + failures))
    log("PASS")


if __name__ == "__main__":
    main()
