"""python -m surveydash [-c config.yaml]"""
import argparse
import logging
from pathlib import Path

import uvicorn

from . import config
from .api import create_app
from .capture import CaptureClient
from .controller import Controller
from .link import VehicleLink
from .store import JobStore

DEFAULT_STATIC = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def main() -> None:
    ap = argparse.ArgumentParser(description="Paddy survey dashboard: planner, sortie splitter, AUTO mission upload")
    ap.add_argument("-c", "--config", help="YAML config (see config.example.yaml)")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load(a.config)
    store = JobStore(Path(cfg["data_dir"]))
    link = VehicleLink(cfg["mavlink"])
    capture = CaptureClient(cfg["capture"].get("url") or "")
    controller = Controller(cfg, link, capture, store)
    static = Path(cfg["http"].get("static_dir") or DEFAULT_STATIC)
    app = create_app(controller, static_dir=static)
    logging.getLogger("surveydash").info("data in %s, UI from %s", cfg["data_dir"], static)
    uvicorn.run(app, host=cfg["http"]["host"], port=int(cfg["http"]["port"]), log_level="warning")


if __name__ == "__main__":
    main()
