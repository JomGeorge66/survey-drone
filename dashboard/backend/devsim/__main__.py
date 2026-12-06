"""python -m devsim [--auto-pilot]

Starts the stand-in vehicle as a MAVLink TCP server (like a SITL serial port) for the dashboard to
connect to (config.devsim.yaml: tcp:127.0.0.1:5770), plus a fake capture-service status page. Type pilot commands in this terminal (arm, auto, loiter, rtl, land, reboot, panel, quit),
or pass --auto-pilot to have it fly every verified sortie by itself: pre panel, arm in Loiter,
AUTO, land, post panel, battery swap (reboot), repeat.
"""
import argparse
import logging
import sys
import threading
import time

from .vehicle import SimVehicle

HELP = "commands: arm | auto | loiter | rtl | land | reboot | panel | status | quit"


def autopilot(sim: SimVehicle, interrupt_sortie: int, interrupt_after_s: float) -> None:
    """The scripted pilot: waits for a fresh mission upload, then flies it like the crew card says."""
    seen, flights = 0, 0
    while True:
        time.sleep(1.0)
        if sim.mission_version == seen or sim.s.armed:
            continue
        seen = sim.mission_version
        time.sleep(4.0)
        sim.panel_shot()
        time.sleep(1.0)
        sim.set_mode("LOITER")
        if not sim.arm():
            continue
        flights += 1
        time.sleep(2.0)
        sim.set_mode("AUTO")
        started = time.monotonic()
        while sim.s.armed:
            time.sleep(0.5)
            if flights == interrupt_sortie and time.monotonic() - started > interrupt_after_s and sim.s.mode == "AUTO":
                print("devsim: pilot takes over -> RTL (testing resume)", flush=True)
                sim.set_mode("RTL")
        time.sleep(3.0)
        sim.panel_shot()
        time.sleep(2.0)
        print("devsim: battery swap (reboot)", flush=True)
        sim.reboot(new_pack=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Stand-in vehicle for dashboard development (not SITL)")
    ap.add_argument("--listen", default="tcpin:127.0.0.1:5770", help="MAVLink endpoint the dashboard connects to")
    ap.add_argument("--home", default="16.80200,81.52400,10", help="lat,lon,alt_msl")
    ap.add_argument("--pack-minutes", type=float, default=8.0, help="full-pack endurance in the sim")
    ap.add_argument("--cells", type=int, default=3)
    ap.add_argument("--speedup", type=float, default=1.0)
    ap.add_argument("--capture-port", type=int, default=8080, help="fake /camera/status port, 0 = off")
    ap.add_argument("--auto-pilot", action="store_true", help="fly every uploaded sortie automatically")
    ap.add_argument("--interrupt-sortie", type=int, default=0, help="with --auto-pilot: RTL mid-way through this flight")
    ap.add_argument("--interrupt-after", type=float, default=60.0, help="seconds of AUTO before that RTL")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    lat, lon, alt = (float(v) for v in a.home.split(","))
    sim = SimVehicle(a.listen, (lat, lon, alt), a.pack_minutes, a.cells, a.speedup, a.capture_port)
    threading.Thread(target=sim.run, name="devsim", daemon=True).start()
    print(f"devsim on {a.listen}, capture status on :{a.capture_port}. {HELP}", flush=True)
    if a.auto_pilot:
        threading.Thread(target=autopilot, args=(sim, a.interrupt_sortie, a.interrupt_after), daemon=True).start()
    actions = {"arm": sim.arm, "auto": lambda: sim.set_mode("AUTO"), "loiter": lambda: sim.set_mode("LOITER"),
               "rtl": lambda: sim.set_mode("RTL"), "land": lambda: sim.set_mode("LAND"), "reboot": sim.reboot,
               "panel": sim.panel_shot}
    try:
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd in ("quit", "exit"):
                break
            if cmd == "status":
                s = sim.s
                print(f"{s.mode} armed={s.armed} alt={s.alt:.1f} pack={sim.pack.pct:.0f}% nav={sim.nav_index} "
                      f"mission={len(sim.mission)} state={sim.mission_state} images={s.images}", flush=True)
            elif cmd in actions:
                actions[cmd]()
            elif cmd:
                print(HELP, flush=True)
        else:
            while True:
                time.sleep(3600)
    except KeyboardInterrupt:
        pass
    sim.stop()


if __name__ == "__main__":
    main()
