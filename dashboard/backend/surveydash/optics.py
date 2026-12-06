"""Camera footprint geometry: altitude + sensor + overlap -> GSD, lane spacing and trigger distance.

Orientation follows Mission Planner's Survey (Grid) "Camera top facing forward": when ticked, the
image's top edge points along the flight direction, so the sensor's long side (width) lies across
the lanes and the short side (height) along them. For the ZED X 4 mm at 30 m with 80 % front and
70 % side overlap this gives 13 m lanes and a 5.4 m trigger distance, the same as Mission Planner
(docs/reference.md, R4).

Parts of the image the drone itself covers (`blocked_px`, e.g. a landing skid in view) are masked
out of the photos by the capture service and left out of the overlaps here (`usable_px`).

A camera turned on its mount (`mount_yaw_deg`: where the image's top edge points, clockwise from the
drone's nose seen from above) still gets the orientation asked for: the mission turns the drone
(`yaw_offset_deg`) so the image's top edge faces the direction of travel, or across it.
"""
from __future__ import annotations

from dataclasses import dataclass

Rect = tuple[int, int, int, int]          # x0, y0, x1, y1 in image pixels


@dataclass(frozen=True)
class Camera:
    name: str
    focal_mm: float
    sensor_w_mm: float
    sensor_h_mm: float
    image_w_px: int
    image_h_px: int
    blocked_px: tuple[Rect, ...] = ()
    mount_yaw_deg: float = 0.0          # image top: 0 = towards the nose, 90 = the drone's right, -90 = its left
    profile: str = ""                   # the config profile this camera came from

    @classmethod
    def from_config(cls, c: dict) -> "Camera":
        return cls(c["name"], float(c["focal_mm"]), float(c["sensor_w_mm"]), float(c["sensor_h_mm"]),
                   int(c["image_w_px"]), int(c["image_h_px"]),
                   tuple(tuple(int(v) for v in r) for r in c.get("blocked_px") or ()),
                   float(c.get("mount_yaw_deg") or 0.0), str(c.get("profile") or ""))


def wrap180(deg: float) -> float:
    """An angle in (-180, 180]."""
    d = (deg + 180.0) % 360.0 - 180.0
    return 180.0 if d == -180.0 else d


def yaw_offset_deg(cam: Camera, camera_top_forward: bool = True) -> float:
    """The drone's heading on the passes minus the direction of travel (+ = nose to the right).

    0 for a camera whose top faces the nose: the drone faces the way it flies (WP_YAW_BEHAVIOR does
    it). A camera turned on its mount needs the drone turned the other way, so the image's top edge
    still faces the direction of travel. With `camera_top_forward` off the top edge faces across the
    lanes, on whichever side keeps the nose nearer the direction of travel."""
    if camera_top_forward:
        return wrap180(-cam.mount_yaw_deg)
    return min((wrap180(-cam.mount_yaw_deg + 90.0), wrap180(-cam.mount_yaw_deg - 90.0)), key=abs)


@dataclass(frozen=True)
class Footprint:
    gsd_cm: float        # ground sample distance, cm per pixel
    across_m: float      # usable footprint across the lanes
    along_m: float       # usable footprint along the lanes
    spacing_m: float     # lane spacing for the side overlap
    trigger_m: float     # camera trigger distance for the front overlap


def usable_px(cam: Camera, camera_top_forward: bool = True) -> tuple[float, float]:
    """(across, along) image size in pixels left for the overlaps once `blocked_px` is set aside.

    Across the lanes the usable part stays symmetric about the image centre: passes alternate
    direction and the drone faces its direction of travel, so something on the left of the image is
    left of the track on one pass and right of it on the next. Along the lanes any band through the
    centre will do. A blocked part off to one side along the lanes only shortens the trigger
    distance, so that is preferred to losing width across them."""
    a_len, l_len = (cam.image_w_px, cam.image_h_px) if camera_top_forward else (cam.image_h_px, cam.image_w_px)
    a_c, l_c = a_len / 2.0, l_len / 2.0
    half_a, lo_l, hi_l = a_c, 0.0, float(l_len)
    for x0, y0, x1, y1 in cam.blocked_px:
        a0, a1, l0, l1 = (x0, x1, y0, y1) if camera_top_forward else (y0, y1, x0, x1)
        if l1 <= l_c:
            lo_l = max(lo_l, l1)
        elif l0 >= l_c:
            hi_l = min(hi_l, l0)
        elif a1 <= a_c:
            half_a = min(half_a, a_c - a1)
        elif a0 >= a_c:
            half_a = min(half_a, a0 - a_c)
        else:
            raise ValueError(f"blocked area {[x0, y0, x1, y1]} covers the centre of the image")
    return 2.0 * half_a, hi_l - lo_l


def footprint(cam: Camera, alt_m: float, front_overlap_pct: float, side_overlap_pct: float,
              camera_top_forward: bool = True) -> Footprint:
    if alt_m <= 0 or cam.focal_mm <= 0:
        raise ValueError("altitude and focal length must be positive")
    w = cam.sensor_w_mm / cam.focal_mm * alt_m
    h = cam.sensor_h_mm / cam.focal_mm * alt_m
    across, along_ = (w, h) if camera_top_forward else (h, w)
    a_len, l_len = (cam.image_w_px, cam.image_h_px) if camera_top_forward else (cam.image_h_px, cam.image_w_px)
    a_px, l_px = usable_px(cam, camera_top_forward)
    across, along_ = across * a_px / a_len, along_ * l_px / l_len
    pixel_mm = max(cam.sensor_w_mm / cam.image_w_px, cam.sensor_h_mm / cam.image_h_px)
    return Footprint(
        gsd_cm=alt_m * pixel_mm / cam.focal_mm * 100.0,
        across_m=across,
        along_m=along_,
        spacing_m=across * (1.0 - side_overlap_pct / 100.0),
        trigger_m=along_ * (1.0 - front_overlap_pct / 100.0),
    )
