"""SITL test for ardupilot/scripts/jetson_watch.lua.

Runs as SITL instance 1 (ports +10), so it can run next to a sim_vehicle session on instance 0.

  SITL SERIAL0 (tcp:5770)  <- this script plays Mission Planner and reads the STATUSTEXTs
  SITL SERIAL1 (tcp:5772)  <- this script plays the Jetson: heartbeats as the capture service
                              (sysid 1, comp 100) and the dashboard (245/191), switched on and off

Checks, in order: script starts -> "not seen since boot" -> connected -> dashboard alone stops and
comes back -> both stop (brownout) -> CRITICAL + repeat -> capture back alone -> dashboard back.

usage: python3 ardupilot/tests/sitl_jetson_watch.py ~/ardupilot   (kill leftover SITL first)
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

os.environ["MAVLINK20"] = "1"
from pymavlink import mavutil  # noqa: E402
from pymavlink.dialects.v20 import ardupilotmega as apm  # noqa: E402

M = mavutil.mavlink
AP = Path(sys.argv[1] if len(sys.argv) > 1 else Path.home() / "ardupilot")
SCRIPT = Path(__file__).resolve().parent.parent / "scripts/jetson_watch.lua"
RUN = Path("/tmp/sitl_jetson_watch")
SPEEDUP = 4            # script time is sim time: 4 s timeout = 1 s wall
HB_WALL_S = 0.1        # 10 Hz wall = 2.5 Hz sim, comfortably inside the timeout
INSTANCE = 1
BASE = 5760 + 10 * INSTANCE
PORTS = (BASE, BASE + 2, BASE + 3)
PARAMS = "SCR_ENABLE 1\nLOG_DISARMED 1\n"   # LOG_DISARMED only so the disarmed test writes a .BIN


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


class FakeJetson(threading.Thread):
    """Sends capture and dashboard heartbeats over one TCP link while the flags are set."""

    def __init__(self, conn):
        super().__init__(daemon=True)
        self.conn = conn
        self.cam = apm.MAVLink(conn, srcSystem=1, srcComponent=100)
        self.dash = apm.MAVLink(conn, srcSystem=245, srcComponent=191)
        self.capture = self.dashboard = False
        self.stop = False

    def run(self):
        while not self.stop:
            if self.capture:
                self.conn.write(self.cam.heartbeat_encode(M.MAV_TYPE_CAMERA, M.MAV_AUTOPILOT_INVALID,
                                                          0, 0, M.MAV_STATE_ACTIVE).pack(self.cam))
            if self.dashboard:
                self.conn.write(self.dash.heartbeat_encode(M.MAV_TYPE_GCS, M.MAV_AUTOPILOT_INVALID,
                                                           0, 0, M.MAV_STATE_ACTIVE).pack(self.dash))
            self.conn.recv_match(blocking=False)   # keep the socket drained
            time.sleep(HB_WALL_S)


def main():
    busy = []
    for port in PORTS:
        with socket.socket() as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", port)) == 0:
                busy.append(port)
    if busy:
        fail(f"port(s) {busy} in use: kill the leftover SITL instance 1 first (docs/reference.md R9).")
    binary = AP / "build/sitl/bin/arducopter"
    if not binary.exists():
        fail(f"{binary} not found: build SITL first (./waf configure --board sitl && ./waf copter).")
    shutil.rmtree(RUN, ignore_errors=True)
    (RUN / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, RUN / "scripts")
    (RUN / "test.parm").write_text(PARAMS)
    sitl = subprocess.Popen(
        [str(binary), "--model", "+", "--speedup", str(SPEEDUP), "-w", f"-I{INSTANCE}",
         "--defaults", f"{AP}/Tools/autotest/default_params/copter.parm,{RUN}/test.parm"],
        cwd=RUN, stdout=open(RUN / "sitl.log", "w"), stderr=subprocess.STDOUT)
    time.sleep(2)
    if sitl.poll() is not None:
        fail(f"SITL exited at startup (code {sitl.returncode}).", sitl)

    gcs = mavutil.mavlink_connection(f"tcp:127.0.0.1:{BASE}", source_system=255, source_component=190)
    if gcs.wait_heartbeat(timeout=30) is None:
        fail(f"no heartbeat from SITL on tcp:{BASE}", sitl)
    jet = FakeJetson(mavutil.mavlink_connection(f"tcp:127.0.0.1:{BASE + 2}", source_system=1, source_component=100))
    jet.start()
    texts = []   # (severity, text)
    last_gcs_hb = [0.0]

    def recv_text():
        """Next STATUSTEXT (or None after 0.2 s); sends a GCS heartbeat each second like Mission Planner."""
        if time.time() - last_gcs_hb[0] > 1.0:
            last_gcs_hb[0] = time.time()
            gcs.mav.heartbeat_send(M.MAV_TYPE_GCS, M.MAV_AUTOPILOT_INVALID, 0, 0, M.MAV_STATE_ACTIVE)
        return gcs.recv_match(type="STATUSTEXT", blocking=True, timeout=0.2)

    def expect(fragment, severity, within_wall_s):
        """Wait for a STATUSTEXT containing fragment; check its severity."""
        end = time.time() + within_wall_s
        while time.time() < end:
            m = recv_text()
            if m is None:
                continue
            texts.append((m.severity, m.text))
            log(f"STATUSTEXT sev={m.severity} {m.text}")
            if m.text.startswith("Lua") or "jetson_watch" in m.text and "rror" in m.text:
                fail(f"script error: {m.text}", sitl)
            if fragment in m.text:
                if m.severity != severity:
                    fail(f"'{m.text}' has severity {m.severity}, want {severity}", sitl)
                return time.time()
        fail(f"no STATUSTEXT containing '{fragment}' within {within_wall_s} s wall", sitl)

    def quiet(wall_s, *forbidden):
        """Read for a while and fail if a Jetson message shows up that should not."""
        end = time.time() + wall_s
        while time.time() < end:
            m = recv_text()
            if m is not None:
                texts.append((m.severity, m.text))
                log(f"STATUSTEXT sev={m.severity} {m.text}")
                if any(f in m.text for f in forbidden):
                    fail(f"unexpected '{m.text}'", sitl)

    try:
        expect("Jetson watch running", 6, 30)
        log("--- no Jetson at boot")
        expect("Jetson not seen since boot", 4, 60)

        log("--- Jetson boots")
        jet.capture = jet.dashboard = True
        expect("Jetson connected", 6, 10)
        quiet(3, "Jetson")   # steady heartbeats: no flapping

        log("--- dashboard crashes")
        jet.dashboard = False
        t0 = time.time()
        expect("dashboard stopped", 4, 6)
        log(f"    reported after {time.time() - t0:.1f} s wall ({(time.time() - t0) * SPEEDUP:.1f} s sim)")
        jet.dashboard = True
        expect("dashboard back", 6, 5)

        log("--- brownout: both stop, the dashboard's last heartbeat 1 s (sim) before the capture's")
        jet.dashboard = False
        time.sleep(1.0 / SPEEDUP)
        jet.capture = False
        n0 = len(texts)
        t0 = time.time()
        expect("JETSON LOST: no heartbeat", 2, 5)
        log(f"    reported after {(time.time() - t0) * SPEEDUP:.1f} s sim")
        bad = [t for s, t in texts[n0:] if "capture stopped" in t or "dashboard stopped" in t]
        if bad:
            fail(f"brownout also reported a single service: {bad}", sitl)
        expect("JETSON LOST for 30 s", 2, 15)

        log("--- Jetson reboots: capture first, dashboard later")
        jet.capture = True
        expect("Jetson back after", 5, 5)
        expect("dashboard not running", 4, 3)
        jet.dashboard = True
        expect("dashboard back", 6, 5)
        quiet(3, "Jetson")
    finally:
        jet.stop = True
        sitl.terminate()
        sitl.wait(10)
    # the events are in the dataflash log too (JETW: Up, Cap, Dash)
    bins = sorted((RUN / "logs").glob("*.BIN"), key=lambda f: f.stat().st_mtime)
    if not bins:
        fail("no dataflash log written")
    dfl = mavutil.mavlink_connection(str(bins[-1]))
    rows = []
    while (m := dfl.recv_match(type="JETW")) is not None:
        rows.append((m.Up, m.Cap, m.Dash))
    log("JETW rows:", rows)
    want = [(1, 1, 1), (1, 1, 0), (1, 1, 1), (0, 0, 0), (1, 1, 0), (1, 1, 1)]
    if rows != want:
        fail(f"JETW rows {rows}, want {want}")
    print("\nPASS: jetson_watch.lua reports boot, single-service loss, brownout, repeat and recovery")


if __name__ == "__main__":
    main()
