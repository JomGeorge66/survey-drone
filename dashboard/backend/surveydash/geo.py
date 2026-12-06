"""Flat-earth geometry for field-sized areas (a few km at most).

Everything is planned in a local east/north frame in metres around the field, which is accurate to
well under 0.1 % at this scale, and converted back to lat/lon only for the mission and the map.
"""
from __future__ import annotations

import math
from typing import Iterable, Sequence

R_EARTH = 6371000.0

LatLon = tuple[float, float]
XY = tuple[float, float]


def haversine_m(a: LatLon, b: LatLon) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R_EARTH * math.asin(min(1.0, math.sqrt(h)))


class LocalFrame:
    """Equirectangular projection around an origin: x east, y north, metres."""

    def __init__(self, origin: LatLon):
        self.lat0, self.lon0 = origin
        self.k = math.cos(math.radians(self.lat0))

    @classmethod
    def around(cls, points: Sequence[LatLon]) -> "LocalFrame":
        return cls((sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points)))

    def to_xy(self, p: LatLon) -> XY:
        return (math.radians(p[1] - self.lon0) * R_EARTH * self.k, math.radians(p[0] - self.lat0) * R_EARTH)

    def to_ll(self, p: XY) -> LatLon:
        return (self.lat0 + math.degrees(p[1] / R_EARTH), self.lon0 + math.degrees(p[0] / (R_EARTH * self.k)))


def dist(a: XY, b: XY) -> float:
    return math.hypot(b[0] - a[0], b[1] - a[1])


def lerp(a: XY, b: XY, f: float) -> XY:
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)


def along(a: XY, b: XY, d: float) -> XY:
    """Point `d` metres from `a` in the direction of `b` (may be negative or beyond `b`)."""
    L = dist(a, b)
    return a if L == 0 else (a[0] + (b[0] - a[0]) * d / L, a[1] + (b[1] - a[1]) * d / L)


def project(a: XY, b: XY, p: XY) -> float:
    """Signed distance of p's projection along a->b, measured from a (metres)."""
    L = dist(a, b)
    if L == 0:
        return 0.0
    return ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L


def bearing_deg(a: XY, b: XY) -> float:
    """Compass bearing of a->b: 0 = north, 90 = east."""
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360.0


def polygon_area(poly: Sequence[XY]) -> float:
    s = 0.0
    for (x1, y1), (x2, y2) in zip(poly, list(poly[1:]) + [poly[0]]):
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def polygon_perimeter(poly: Sequence[XY]) -> float:
    return sum(dist(a, b) for a, b in zip(poly, list(poly[1:]) + [poly[0]]))


def _orient(a: XY, b: XY, c: XY) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: XY, b: XY, p: XY) -> bool:
    return min(a[0], b[0]) - 1e-9 <= p[0] <= max(a[0], b[0]) + 1e-9 and \
        min(a[1], b[1]) - 1e-9 <= p[1] <= max(a[1], b[1]) + 1e-9


def segments_intersect(p1: XY, p2: XY, p3: XY, p4: XY) -> bool:
    d1, d2 = _orient(p3, p4, p1), _orient(p3, p4, p2)
    d3, d4 = _orient(p1, p2, p3), _orient(p1, p2, p4)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    return (d1 == 0 and _on_segment(p3, p4, p1)) or (d2 == 0 and _on_segment(p3, p4, p2)) or \
        (d3 == 0 and _on_segment(p1, p2, p3)) or (d4 == 0 and _on_segment(p1, p2, p4))


def self_intersections(poly: Sequence[XY]) -> list[tuple[int, int]]:
    """Pairs of non-adjacent edges that cross. Edge i runs from vertex i to vertex i+1."""
    n = len(poly)
    edges = [(poly[i], poly[(i + 1) % n]) for i in range(n)]
    out = []
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue  # adjacent edges share a vertex
            if segments_intersect(*edges[i], *edges[j]):
                out.append((i, j))
    return out


def point_in_polygon(p: XY, poly: Sequence[XY]) -> bool:
    inside = False
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        if (y1 > p[1]) != (y2 > p[1]):
            if p[0] < x1 + (p[1] - y1) * (x2 - x1) / (y2 - y1):
                inside = not inside
    return inside


def point_segment_dist(p: XY, a: XY, b: XY) -> float:
    L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    if L2 == 0:
        return dist(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L2))
    return dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))


def distance_to_polygon(p: XY, poly: Sequence[XY]) -> float:
    """0 inside the polygon, otherwise the distance to its nearest edge."""
    if point_in_polygon(p, poly):
        return 0.0
    n = len(poly)
    return min(point_segment_dist(p, poly[i], poly[(i + 1) % n]) for i in range(n))


def convex_hull(points: Iterable[XY]) -> list[XY]:
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts
    lower: list[XY] = []
    upper: list[XY] = []
    for p in pts:
        while len(lower) >= 2 and _orient(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    for p in reversed(pts):
        while len(upper) >= 2 and _orient(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def min_width_bearing(poly: Sequence[XY]) -> float:
    """Lane bearing (0..180) that minimises the field's width across the lanes, i.e. the number of
    lanes and turns. Rotating calipers: the minimum width is always found parallel to a hull edge."""
    hull = convex_hull(poly)
    best, best_w = 0.0, float("inf")
    for i in range(len(hull)):
        a, b = hull[i], hull[(i + 1) % len(hull)]
        L = dist(a, b)
        if L < 1e-6:
            continue
        nx, ny = -(b[1] - a[1]) / L, (b[0] - a[0]) / L
        proj = [(p[0] - a[0]) * nx + (p[1] - a[1]) * ny for p in hull]
        w = max(proj) - min(proj)
        if w < best_w - 1e-6:
            best, best_w = bearing_deg(a, b) % 180.0, w
    return best
