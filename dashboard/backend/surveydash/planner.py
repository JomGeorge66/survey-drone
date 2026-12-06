"""Survey grid planner: field boundary + survey parameters -> ordered passes.

Lanes are parallel lines `spacing_m` apart, centred across the field so the outer lanes sit at most
half a spacing inside the boundary (the footprint, wider than the spacing, still covers the edge).
Each lane is clipped against the real polygon, so concave fields produce several passes per lane
and nothing is flown over the neighbour's plot just because it is inside a bounding box. Passes are
flown boustrophedon, starting from the corner nearest home.
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

from . import geo
from .models import LatLonT, Plan, SurveyParams, SurveyPass
from .optics import Camera, footprint, yaw_offset_deg

MIN_PASS_M = 1.0
MAX_PASSES = 400


class PlanError(ValueError):
    """The boundary or parameters cannot produce a safe plan; the message is shown to the operator."""


def clean_boundary(boundary: Sequence[LatLonT]) -> list[LatLonT]:
    """Drop repeated vertices (including a closing copy of the first one)."""
    out: list[LatLonT] = []
    for p in boundary:
        p = (float(p[0]), float(p[1]))
        if not (-90 <= p[0] <= 90 and -180 <= p[1] <= 180):
            raise PlanError(f"vertex {p} is not a valid latitude/longitude")
        if out and geo.haversine_m(out[-1], p) < 0.5:
            continue
        out.append(p)
    if len(out) > 2 and geo.haversine_m(out[0], out[-1]) < 0.5:
        out.pop()
    return out


def check_boundary(boundary: Sequence[LatLonT], max_area_ha: float) -> tuple[geo.LocalFrame, list[geo.XY]]:
    pts = clean_boundary(boundary)
    if len(pts) < 3:
        raise PlanError("The boundary needs at least 3 corners.")
    frame = geo.LocalFrame.around(pts)
    xy = [frame.to_xy(p) for p in pts]
    crossings = geo.self_intersections(xy)
    if crossings:
        i, j = crossings[0]
        raise PlanError(f"The boundary crosses itself (edges {i + 1} and {j + 1}). "
                        "Move the corners so the outline does not cross.")
    area = geo.polygon_area(xy)
    if area < 200:
        raise PlanError(f"The boundary encloses only {area:.0f} m². Draw the whole field.")
    if area > max_area_ha * 1e4:
        raise PlanError(f"The boundary encloses {area / 1e4:.1f} ha, more than the {max_area_ha:g} ha limit. "
                        "Split the field or raise limits.max_area_ha in the config.")
    return frame, xy


def _lane_segments(xy: Sequence[geo.XY], bearing: float, spacing: float):
    """Clip lanes against the polygon in a frame rotated so lanes run along +u.
    Returns (lanes, to_xy) where lanes[k] is a list of (u_in, u_out, v) segments sorted by u."""
    b = math.radians(bearing)
    d = (math.sin(b), math.cos(b))           # along-lane unit vector (east, north)
    n = (math.cos(b), -math.sin(b))          # across-lane unit vector
    uv = [(p[0] * d[0] + p[1] * d[1], p[0] * n[0] + p[1] * n[1]) for p in xy]

    def to_xy(u: float, v: float) -> geo.XY:
        return (u * d[0] + v * n[0], u * d[1] + v * n[1])

    vmin, vmax = min(p[1] for p in uv), max(p[1] for p in uv)
    width = vmax - vmin
    count = max(1, math.ceil(width / spacing - 1e-9))
    if count > MAX_PASSES:
        raise PlanError(f"This plan needs {count} lanes. Fly higher or lower the side overlap.")
    first = vmin + (width - (count - 1) * spacing) / 2.0
    lanes = []
    m = len(uv)
    for k in range(count):
        v = first + k * spacing
        cuts = []
        for i in range(m):
            (u1, v1), (u2, v2) = uv[i], uv[(i + 1) % m]
            if (v1 > v) != (v2 > v):
                cuts.append(u1 + (v - v1) * (u2 - u1) / (v2 - v1))
        cuts.sort()
        segs = [(cuts[i], cuts[i + 1], v) for i in range(0, len(cuts) - 1, 2) if cuts[i + 1] - cuts[i] >= MIN_PASS_M]
        if segs:
            lanes.append(segs)
    return lanes, to_xy


def _order(lanes, reverse_lanes: bool, first_dir: int):
    """Boustrophedon order. Yields (lane_index, u_start, u_end, v)."""
    seq = list(reversed(lanes)) if reverse_lanes else list(lanes)
    out = []
    direction = first_dir
    for k, segs in enumerate(seq):
        lane_no = (len(seq) - 1 - k) if reverse_lanes else k
        ordered = segs if direction > 0 else list(reversed(segs))
        for u0, u1, v in ordered:
            out.append((lane_no, u0, u1, v) if direction > 0 else (lane_no, u1, u0, v))
        direction = -direction
    return out


def plan_survey(boundary: Sequence[LatLonT], params: SurveyParams, camera: Camera,
                home: Optional[LatLonT] = None, max_area_ha: float = 50.0) -> Plan:
    frame, xy = check_boundary(boundary, max_area_ha)
    fp = footprint(camera, params.alt_m, params.front_overlap_pct, params.side_overlap_pct,
                   params.camera_top_forward)
    if fp.spacing_m < 1.0 or fp.trigger_m < 1.0:
        raise PlanError("Lane spacing or trigger distance is under 1 m. Fly higher or lower the overlap.")
    auto = params.heading_deg is None
    bearing = geo.min_width_bearing(xy) if auto else float(params.heading_deg)
    lanes, to_xy = _lane_segments(xy, bearing, fp.spacing_m)
    if not lanes:
        raise PlanError("No lanes fit inside the boundary. Check the outline and the lane spacing.")

    home_xy = frame.to_xy(home) if home else None
    variants = [(r, d) for r in (False, True) for d in (1, -1)]

    def start_cost(order):
        _, u0, u1, v = order[0]
        start = geo.along(to_xy(u0, v), to_xy(u1, v), -params.lead_in_m)
        return geo.dist(home_xy, start) if home_xy else 0.0

    orders = [_order(lanes, r, d) for r, d in variants]
    ordered = min(orders, key=start_cost) if home_xy else orders[0]

    passes = []
    for i, (lane, u0, u1, v) in enumerate(ordered):
        a, b = to_xy(u0, v), to_xy(u1, v)
        length = geo.dist(a, b)
        passes.append(SurveyPass(id=i, lane=lane, a=frame.to_ll(a), b=frame.to_ll(b), length_m=round(length, 2),
                                 bearing_deg=round(geo.bearing_deg(a, b), 1),
                                 shots=int(length // fp.trigger_m) + 1))
    survey_m = sum(p.length_m for p in passes)
    return Plan(
        origin=(frame.lat0, frame.lon0), heading_deg=round(bearing % 180.0, 1), auto_heading=auto,
        gsd_cm=round(fp.gsd_cm, 2), across_m=round(fp.across_m, 2), along_m=round(fp.along_m, 2),
        spacing_m=round(fp.spacing_m, 2), trigger_m=round(fp.trigger_m, 2),
        area_m2=round(geo.polygon_area(xy), 1), perimeter_m=round(geo.polygon_perimeter(xy), 1),
        passes=passes, survey_m=round(survey_m, 1), images_est=sum(p.shots for p in passes),
        yaw_offset_deg=yaw_offset_deg(camera, params.camera_top_forward), camera=camera.profile or camera.name)


def point_on_pass(p: SurveyPass, d: float) -> LatLonT:
    """The point `d` metres from the pass entry along its direction (negative = lead-in side)."""
    frame = geo.LocalFrame(p.a)
    return frame.to_ll(geo.along(frame.to_xy(p.a), frame.to_xy(p.b), d))


def progress_on_pass(p: SurveyPass, pos: LatLonT) -> float:
    """How far along the pass (metres from `a`) a position projects."""
    frame = geo.LocalFrame(p.a)
    return geo.project(frame.to_xy(p.a), frame.to_xy(p.b), frame.to_xy(pos))
