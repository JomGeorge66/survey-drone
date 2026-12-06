"""python3 -m surveycam [-c config.yaml]"""
import argparse
import logging
import signal

from . import config
from .service import Service


def main():
    ap = argparse.ArgumentParser(description="Pixhawk-triggered ZED X survey capture")
    ap.add_argument("-c", "--config", default="/etc/surveycam.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # systemd stops us with SIGTERM. Turn it into a normal exit so Service.run() closes the camera
    # (an unclosed ZED session is what wedged the camera RTCPU on JetPack 7).
    signal.signal(signal.SIGTERM, _exit_on_sigterm)
    Service(config.load(a.config)).run()


def _exit_on_sigterm(signum, frame):
    raise SystemExit(0)


if __name__ == "__main__":
    main()
