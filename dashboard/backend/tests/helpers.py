"""Shared fixtures for the tests. Importing this puts the backend folder on sys.path."""
import math
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("MAVLINK20", "1")

from surveydash.geo import LocalFrame  # noqa: E402
from surveydash.models import SurveyParams  # noqa: E402
from surveydash.optics import Camera  # noqa: E402

HOME = (16.80200, 81.52400)
ZED_X = Camera("ZED X 4mm", 4.0, 5.76, 3.6, 1920, 1200)
# the drone's camera: wide lens, left landing skid in view (13 Nov photos)
ZED_X_WIDE = Camera("ZED X 2.2 mm", 2.17, 5.76, 3.6, 1920, 1200, ((150, 110, 470, 1200),))
# the same camera turned 90 degrees on its mount (image top towards the drone's right): the skid along the bottom
ZED_X_TURNED = Camera("ZED X 2.2 mm, turned 90°", 2.17, 5.76, 3.6, 1920, 1200, ((0, 1090, 1920, 1200),),
                      90.0, "zedx-2.2mm-turned")
FRAME = LocalFrame(HOME)


def field_xy(points):
    """Boundary given in metres east/north of HOME -> [(lat, lon)]."""
    return [FRAME.to_ll(p) for p in points]


def rectangle(w=200.0, h=120.0, east=20.0, north=40.0, angle_deg=0.0):
    """A w x h rectangle whose lower-left corner is (east, north) from home, rotated about that corner."""
    a = math.radians(angle_deg)
    pts = []
    for x, y in [(0, 0), (w, 0), (w, h), (0, h)]:
        pts.append((east + x * math.cos(a) - y * math.sin(a), north + x * math.sin(a) + y * math.cos(a)))
    return field_xy(pts)


TEN_ACRES = rectangle(w=230.0, h=176.0)    # ~4.05 ha, the Phase 4 drill field size


def params(**kw):
    base = dict(alt_m=30, front_overlap_pct=80, side_overlap_pct=70, speed_ms=5, lead_in_m=10, overshoot_m=10)
    base.update(kw)
    return SurveyParams(**base)
