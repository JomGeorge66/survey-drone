"""End-to-end test against ArduPilot SITL.

  SITL SERIAL0 (tcp:5760)  <- this script plays Mission Planner / the pilot
  SITL SERIAL2 (tcp:5763)  <- surveycam (FakeCamera), like TELEM2 on the real Pixhawk

Flow: pre-flight panel via RC switch -> upload survey with DO_SET_CAM_TRIGG_DIST -> AUTO + arm ->
lanes -> RTL/land/disarm -> post-flight panel -> reboot (= battery swap) -> check every output file.

usage: python tests/sitl_test.py /path/to/ardupilot
"""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

os.environ["MAVLINK20"] = "1"
from pymavlink import mavutil  # noqa: E402

M = mavutil.mavlink
AP = Path(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/sim/ardupilot")
HERE = Path(__file__).resolve().parent.parent
DATA = Path("/tmp/surveytest")
HOME = (16.80200, 81.52400, 10.0)
SPEEDUP = 2
# SITL serial ports (SERIAL0..2 = 5760, 5762, 5763) and the surveycam HTTP port used below.
PORTS = (5760, 5762, 5763, 8088)

PARAMS = """
SERIAL2_PROTOCOL 2
SERIAL2_BAUD 921
CAM1_TYPE 5
CAM1_INTRVAL_MIN 0.3
CAM_AUTO_ONLY 1
CAM_MAX_ROLL 15
AUTO_OPTIONS 3
RC8_OPTION 9
WPNAV_SPEED 500
"""


def log(*a):
    print(f"[{time.strftime('%H:%M:%S')}]", *a, flush=True)


def fail(msg, sitl=None, run=None):
    """Stop SITL, show the end of its log and exit non-zero with a clear reason."""
    if sitl is not None and sitl.poll() is None:
        sitl.terminate()
    print(f"\nFAIL: {msg}", file=sys.stderr, flush=True)
    if run is not None and (run / "sitl.log").exists():
        tail = (run / "sitl.log").read_text(errors="replace").splitlines()[-15:]
        print("--- last lines of sitl.log ---\n" + "\n".join(tail), file=sys.stderr, flush=True)
    sys.exit(1)


def busy_ports():
    busy = []
    for port in PORTS:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    return busy


def main():
    busy = busy_ports()
    if busy:
        fail(f"port(s) {busy} already in use: a leftover SITL/MAVProxy/surveycam is running. "
             "Kill it first (docs/reference.md R9: pkill -f sim_vehicle; pkill -f mavproxy; pkill -f arducopter).")
    binary = AP / "build/sitl/bin/arducopter"
    if not binary.exists():
        fail(f"{binary} not found: build SITL first (./waf configure --board sitl && ./waf copter).")
    shutil.rmtree(DATA, ignore_errors=True)
    run = Path("/tmp/sitlrun")
    shutil.rmtree(run, ignore_errors=True)
    run.mkdir()
    (run / "test.parm").write_text(PARAMS)
    sitl = subprocess.Popen(
        [str(binary), "--model", "+", "--speedup", str(SPEEDUP), "-w",
         "--defaults", f"{AP}/Tools/autotest/default_params/copter.parm,{run}/test.parm", "-I0",
         "--home", f"{HOME[0]},{HOME[1]},{HOME[2]},0"],
        cwd=run, stdout=open(run / "sitl.log", "w"), stderr=subprocess.STDOUT)
    time.sleep(2)
    if sitl.poll() is not None:
        fail(f"SITL exited at startup (code {sitl.returncode}).", sitl, run)
    try:
        gcs = mavutil.mavlink_connection("tcp:127.0.0.1:5760", source_system=255, source_component=190)
    except OSError as e:
        fail(f"cannot connect to SITL on tcp:5760: {e}", sitl, run)
    hb = gcs.wait_heartbeat(timeout=30)
    if hb is None or gcs.target_system == 0:
        fail("no heartbeat from SITL on tcp:5760 within 30 s (sysid 0). "
             "Is another SITL holding the port? See docs/reference.md R9.", sitl, run)
    log("SITL up, sysid", gcs.target_system)

    cfg = run / "surveycam.yaml"
    cfg.write_text(json.dumps({
        "data_root": str(DATA), "mavlink": {"connection": "tcp:127.0.0.1:5763"},
        "camera": {"type": "fake"}, "battery": {"cells": 3}, "clock": {"set_from_gps": False},
        "http": {"port": 8088}, "reminders": {"no_trigger_warn_s": 30}}))
    svc = subprocess.Popen([sys.executable, "-m", "surveycam", "-c", str(cfg)], cwd=HERE,
                           stdout=open(run / "surveycam.log", "w"), stderr=subprocess.STDOUT)
    texts = []

    def pump(t=0.5, want=None):
        end = time.time() + t
        last = None
        while time.time() < end:
            m = gcs.recv_match(blocking=True, timeout=0.1)
            if m is None:
                continue
            if m.get_type() == "STATUSTEXT":
                s = f"[{m.get_srcComponent()}] {m.text}"
                texts.append(s)
                log("STATUSTEXT", s)
            if want and m.get_type() == want:
                last = m
        return last

    try:
        gcs.mav.request_data_stream_send(gcs.target_system, 1, M.MAV_DATA_STREAM_ALL, 4, 1)
        # wait for GPS + EKF
        t0 = time.time()
        while time.time() - t0 < 120:
            g = pump(1.0, "GPS_RAW_INT")
            if g and g.fix_type >= 3 and time.time() - t0 > 25:
                break
        log("GPS ok")
        pump(5)

        def rc8(pwm, secs=1.5):
            end = time.time() + secs
            while time.time() < end:
                gcs.mav.rc_channels_override_send(gcs.target_system, 1, 0, 0, 0, 0, 0, 0, 0, pwm)
                pump(0.2)

        # --- pre-flight panel: RC trigger switch (RC8_OPTION=9) while disarmed
        rc8(1900)
        rc8(1100)
        # --- Mission Planner style "Trigger Camera NOW" (DO_DIGICAM_CONTROL to the autopilot)
        gcs.mav.command_long_send(gcs.target_system, 1, M.MAV_CMD_DO_DIGICAM_CONTROL, 0, 0, 0, 0, 0, 1, 0, 0)
        pump(3)

        # --- upload a 3-lane survey
        lat0, lon0 = HOME[0], HOME[1]
        dlat, dlon = 1 / 111320.0, 1 / (111320.0 * 0.957)
        items = [(M.MAV_CMD_NAV_WAYPOINT, 0, 0, 0)]  # home placeholder
        items.append((M.MAV_CMD_NAV_TAKEOFF, 0, 0, 20))
        lanes = [(30, 20, 30, 140), (55, 140, 55, 20), (80, 20, 80, 140)]
        items.append((M.MAV_CMD_NAV_WAYPOINT, lat0 + lanes[0][0] * dlat, lon0 + lanes[0][1] * dlon, 20))
        items.append((M.MAV_CMD_DO_SET_CAM_TRIGG_DIST, 0, 0, 0, 8))
        for i, (n1, e1, n2, e2) in enumerate(lanes):
            if i:
                items.append((M.MAV_CMD_NAV_WAYPOINT, lat0 + n1 * dlat, lon0 + e1 * dlon, 20))
            items.append((M.MAV_CMD_NAV_WAYPOINT, lat0 + n2 * dlat, lon0 + e2 * dlon, 20))
        items.append((M.MAV_CMD_DO_SET_CAM_TRIGG_DIST, 0, 0, 0, 0))
        items.append((M.MAV_CMD_NAV_RETURN_TO_LAUNCH, 0, 0, 0))
        gcs.mav.mission_count_send(gcs.target_system, 1, len(items), 0)
        sent = set()
        while len(sent) < len(items):
            r = gcs.recv_match(type=["MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"], blocking=True, timeout=5)
            if r is None:
                raise RuntimeError("mission upload stalled")
            if r.get_type() == "MISSION_ACK":
                break
            it = items[r.seq]
            p1 = it[4] if len(it) > 4 else 0
            if it[0] == M.MAV_CMD_DO_SET_CAM_TRIGG_DIST:
                gcs.mav.mission_item_int_send(gcs.target_system, 1, r.seq, M.MAV_FRAME_MISSION, it[0], 0, 1,
                                              p1, 0, 1, 0, 0, 0, 0, 0)
            else:
                gcs.mav.mission_item_int_send(gcs.target_system, 1, r.seq, M.MAV_FRAME_GLOBAL_RELATIVE_ALT_INT,
                                              it[0], 0, 1, 0, 0, 0, 0, int(it[1] * 1e7), int(it[2] * 1e7), it[3], 0)
            sent.add(r.seq)
        ack = gcs.recv_match(type="MISSION_ACK", blocking=True, timeout=5)
        log("mission uploaded", ack.type if ack else "no ack")

        # --- AUTO + arm (AUTO_OPTIONS=3 => takes off without throttle)
        gcs.set_mode("AUTO")
        pump(2)
        for _ in range(20):
            gcs.mav.command_long_send(gcs.target_system, 1, M.MAV_CMD_COMPONENT_ARM_DISARM, 0, 1, 0, 0, 0, 0, 0, 0)
            pump(2)
            if gcs.motors_armed():
                break
        log("armed:", gcs.motors_armed())
        t0 = time.time()
        was_armed = False
        while time.time() - t0 < 300:
            pump(1)
            if gcs.motors_armed():
                was_armed = True
            elif was_armed:
                break
        log("landed + disarmed")
        pump(4)
        # --- post-flight panel
        rc8(1900)
        rc8(1100)
        pump(8)
        st = json.loads(subprocess.run(["curl", "-s", "localhost:8088/camera/status"], capture_output=True, text=True).stdout or "{}")
        log("API status:", {k: st.get(k) for k in ("session", "camera_ok", "triggers_total", "next_panel_tag", "free_gb")})

        # --- battery swap = Pixhawk reboot while disarmed (the Jetson stays up here)
        ready_before = sum("CAM READY" in t for t in texts)
        gcs.mav.command_long_send(gcs.target_system, 1, M.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, 0, 1, 0, 0, 0, 0, 0, 0)
        log("rebooting SITL (battery swap)")
        time.sleep(3)
        gcs.close()
        for _ in range(30):
            try:
                gcs = mavutil.mavlink_connection("tcp:127.0.0.1:5760", source_system=255, source_component=190)
                if gcs.wait_heartbeat(timeout=5):
                    break
            except OSError:
                time.sleep(1)
        gcs.mav.request_data_stream_send(gcs.target_system, 1, M.MAV_DATA_STREAM_ALL, 4, 1)
        t0 = time.time()
        while time.time() - t0 < 60 and sum("CAM READY" in t for t in texts) <= ready_before:
            pump(1)
        pump(8)    # the battery line follows CAM READY
        st2 = json.loads(subprocess.run(["curl", "-s", "localhost:8088/camera/status"], capture_output=True, text=True).stdout or "{}")
        log("API status after reboot:", {k: st2.get(k) for k in ("session", "next_panel_tag", "autopilot")})
    finally:
        svc.terminate()
        sitl.terminate()
        time.sleep(1)

    # ------------------------------------------------------------------ verify
    sessions = [d for d in DATA.iterdir() if d.is_dir()]
    assert len(sessions) == 1, sessions
    s = sessions[0]
    data = json.loads((s / "session.json").read_text())
    f1 = s / "F01"
    imgs = sorted((f1 / "images").glob("*.tif"))
    rows = (f1 / "images.csv").read_text().splitlines()
    cal = sorted(p.name for p in (s / "calibration").glob("*.tif"))
    log("session:", s.name, "| flights:", len(data["flights"]), "| images:", len(imgs), "| csv rows:", len(rows) - 1)
    log("calibration:", cal)
    log("flight record:", {k: data["flights"][0].get(k) for k in
                           ("images", "pre_panel", "post_panel", "mission_alt_m", "trigger_dist_m", "minutes", "mah_used", "batt_rest_v")})
    log("files:", sorted(p.name for p in f1.iterdir()))
    log("first rows:\n  " + "\n  ".join(rows[:3]))
    ex = subprocess.run(["exiftool", "-n", "-GPSLatitude", "-GPSLongitude", "-GPSAltitude", "-FocalLength",
                         "-DateTimeOriginal", str(imgs[len(imgs) // 2])], capture_output=True, text=True).stdout
    log("EXIF:\n" + ex)
    cam_texts = [t for t in texts if "CAM" in t]
    log("CAM messages seen by the GCS:", len(cam_texts))
    assert len(imgs) >= 20, "too few images"
    assert len(imgs) == len(rows) - 1
    assert any(c.startswith("pre_F01") for c in cal) and any(c.startswith("post_F01") for c in cal)
    assert data["flights"][0]["pre_panel"] and data["flights"][0]["post_panel"]
    assert (f1 / "mission.waypoints").exists() and (s / "SESSION.md").exists() and (s / "map.html").exists()
    assert "GPS Latitude" in ex
    # the reboot counted as a battery swap: CAM READY and the battery check repeated, next panel is pre_F02
    ready = [t for t in texts if "CAM READY" in t]
    batt = [t for t in texts if "CAM: batt" in t]
    log("after the reboot:", len(ready), "CAM READY,", len(batt), "battery lines, next panel", st2.get("next_panel_tag"))
    assert len(ready) >= 2, ready
    assert len(batt) >= 2, batt
    assert st2.get("next_panel_tag") == "pre_F02", st2
    assert any("battery swap" in e[1] for e in data["events"]), data["events"]
    log("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
