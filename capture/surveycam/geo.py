"""Small geodesy / sun / battery helpers (no external deps)."""
from __future__ import annotations

import math
from datetime import datetime, timezone

R_EARTH = 6371000.0


def haversine_m(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.asin(math.sqrt(a))


def lerp(a, b, f):
    return a + (b - a) * f


def lerp_angle_deg(a, b, f):
    d = (b - a + 180.0) % 360.0 - 180.0
    return (a + d * f) % 360.0


def sun_elevation_deg(lat: float, lon: float, t: datetime) -> float:
    """Approximate solar elevation (about ±0.5 deg), good enough for flight notes."""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    n = t.timestamp() / 86400.0 + 2440587.5 - 2451545.0
    L = (280.460 + 0.9856474 * n) % 360
    g = math.radians((357.528 + 0.9856003 * n) % 360)
    lam = math.radians(L + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    eps = math.radians(23.439 - 0.0000004 * n)
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    gmst_h = (18.697374558 + 24.06570982441908 * n) % 24
    ha = math.radians((gmst_h * 15 + lon) % 360) - ra
    la = math.radians(lat)
    el = math.asin(math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha))
    return math.degrees(el)


# Resting (no load) cell voltage -> approximate state of charge, highest voltage first.
# liion: generic curve for the GenX Pro+ 6S 16 Ah solid-state pack (4.20 V full, 2.80 V cut-off);
#        to be refitted from Phase 3 flight logs.
# lipo:  standard LiPo curve (4.20 V full), kept for LiPo packs.
REST_CURVES = {
    "liion": [(4.20, 100), (4.08, 90), (3.98, 80), (3.88, 70), (3.79, 60), (3.71, 50),
              (3.64, 40), (3.57, 30), (3.48, 20), (3.35, 10), (3.22, 5), (2.80, 0)],
    "lipo": [(4.20, 100), (4.15, 95), (4.11, 90), (4.08, 85), (4.02, 80), (3.98, 75), (3.95, 70),
             (3.91, 65), (3.87, 60), (3.85, 55), (3.84, 50), (3.82, 45), (3.80, 40), (3.79, 35),
             (3.77, 30), (3.75, 25), (3.73, 20), (3.71, 15), (3.69, 10), (3.61, 5), (3.27, 0)],
}


def battery_rest_pct(pack_v: float, cells: int, chemistry: str = "liion") -> int:
    """Resting pack voltage -> approximate % charge; -1 if cells or voltage is unknown."""
    try:
        curve = REST_CURVES[chemistry]
    except KeyError:
        raise ValueError(f"unknown battery chemistry {chemistry!r}; use one of {sorted(REST_CURVES)}") from None
    if cells <= 0 or pack_v <= 0:
        return -1
    v = pack_v / cells
    if v >= curve[0][0]:
        return 100
    for (v1, p1), (v2, p2) in zip(curve, curve[1:]):
        if v2 <= v <= v1:
            return int(round(p2 + (p1 - p2) * (v - v2) / (v1 - v2)))
    return 0


def convex_hull(points):
    """Monotone chain hull of (lat, lon) tuples."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower, upper = [], []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def point_in_polygon(lat, lon, poly) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        (y1, x1), (y2, x2) = poly[i], poly[(i + 1) % n]
        if (y1 > lat) != (y2 > lat):
            x = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < x:
                inside = not inside
    return inside


def polygon_area_m2(poly) -> float:
    if len(poly) < 3:
        return 0.0
    lat0 = sum(p[0] for p in poly) / len(poly)
    k = math.cos(math.radians(lat0))
    xy = [(math.radians(p[1]) * R_EARTH * k, math.radians(p[0]) * R_EARTH) for p in poly]
    s = 0.0
    for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def polygon_centroid(poly):
    """Vertex mean: good enough for small fields."""
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def distance_to_polygon_m(lat, lon, poly) -> float:
    """0 inside the polygon, else the distance to its nearest edge (local flat-earth, fine for fields)."""
    if len(poly) >= 3 and point_in_polygon(lat, lon, poly):
        return 0.0
    k = math.cos(math.radians(lat))
    xy = [((p[1] - lon) * k * math.pi / 180 * R_EARTH, (p[0] - lat) * math.pi / 180 * R_EARTH) for p in poly]
    best = float("inf")
    for (x1, y1), (x2, y2) in zip(xy, xy[1:] + xy[:1]):
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / L2))
        best = min(best, math.hypot(x1 + t * dx, y1 + t * dy))
    return best
