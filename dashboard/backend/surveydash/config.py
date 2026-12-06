"""Configuration: defaults merged with a YAML file (see config.example.yaml / config.sitl.yaml)."""
from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

from .energy import REST_CURVES
from .optics import Camera, usable_px
from .safety import check_own_sysid

DEFAULTS = {
    "data_dir": "~/surveydash-data",
    "http": {"host": "0.0.0.0", "port": 8000},
    "mavlink": {
        # SITL wired like the Jetson (docs/reference.md R10): MAVProxy --out=udp:127.0.0.1:14561
        # On the Jetson behind mavlink-router (Phase 5): udpin:127.0.0.1:14561
        "connection": "udpin:0.0.0.0:14561",
        "baud": 921600,
        "system_id": 245,          # our own GCS id: never 255 (Mission Planner)
        "component_id": 191,       # MAV_COMP_ID_ONBOARD_COMPUTER
    },
    "capture": {"url": "http://127.0.0.1:8080", "min_free_gb": 20},
    # The camera the plans are made for: one of the profiles in `cameras`. Another camera (e.g. the
    # MicaSense RedEdge-P) is one more profile there, then this line.
    "camera": "zedx-2.2mm",
    "cameras": {
        "zedx-2.2mm": {
            "name": "ZED X 2.2 mm",
            # factory calibration fx 735 px (rectified 725 px) at 1920 x 1200, 3 um pixels: f = 2.17 mm
            "focal_mm": 2.17,
            "sensor_w_mm": 5.76,
            "sensor_h_mm": 3.6,
            "image_w_px": 1920,
            "image_h_px": 1200,
            "exposure_us": 1500,    # the capture service's exposure cap: the motion-blur estimate when it is down
            # Image parts the drone covers, [x0, y0, x1, y1] px: the left landing skid (13 Nov photos).
            # The capture service masks the same area (camera.mask_px); here it is left out of the overlaps.
            "blocked_px": [[150, 110, 470, 1200]],
            # Where the image's top edge points, clockwise from the drone's nose: 0 = forward.
            # The capture service has the same setting (camera.mount_yaw_deg).
            "mount_yaw_deg": 0,
        },
        # The same camera turned 90 degrees on its mount, so the skid lies along the image's top or bottom
        # edge. The drone flies every pass turned 90 degrees, image top towards the direction of travel:
        # the skid then costs trigger distance instead of lane width (23.9 m lanes at 30 m, not 12.2).
        # PREDICTED from the 13 Nov photos until a photo with the camera turned measures the band.
        "zedx-2.2mm-turned": {
            "name": "ZED X 2.2 mm, turned 90°",
            "focal_mm": 2.17,
            "sensor_w_mm": 5.76,
            "sensor_h_mm": 3.6,
            "image_w_px": 1920,
            "image_h_px": 1200,
            "exposure_us": 1500,
            "blocked_px": [[0, 1090, 1920, 1200]],
            "mount_yaw_deg": 90,
        },
        "zedx-4mm": {
            "name": "ZED X 4 mm",
            "focal_mm": 4.0,
            "sensor_w_mm": 5.76,
            "sensor_h_mm": 3.6,
            "image_w_px": 1920,
            "image_h_px": 1200,
            "exposure_us": 1500,
            "blocked_px": [],
        },
    },
    "survey_defaults": {
        "alt_m": 30, "front_overlap_pct": 80, "side_overlap_pct": 70, "speed_ms": 5,
        "lead_in_m": 10, "overshoot_m": 10, "heading_deg": None, "camera_top_forward": True,
    },
    "limits": {"max_area_ha": 50, "max_home_distance_m": 1000},
    "battery": {"cells": 6, "chemistry": "liion", "min_start_pct": 40},
    "energy": {
        "full_pack_minutes": 20,    # PLACEHOLDER until Phase 3 measures it; flight log wins when it has data
        "reserve_pct": 30,          # land with at least this much resting charge
        "flight_log": "../../docs/flight-log.csv",   # relative to this config file
    },
    # How the drone flies, for sortie-time estimates (splitter.FlightModel). Defaults are OUR drone's
    # parameters (export of 11 Nov 2026, firmware 4.6: names in cm/s; 4.7+ renamed them to m/s).
    # If you change one of these on the drone in Mission Planner, change it here too (m/s, not cm/s).
    "vehicle": {
        "climb_ms": 1.5,         # WPNAV_SPEED_UP 150      (4.7+: WP_SPD_UP)
        "descent_ms": 1.0,       # LAND_SPEED_HIGH 0 -> WPNAV_SPEED_DN 100 (4.7+: LAND_SPD_HIGH_MS / WP_SPD_DN)
        "land_ms": 0.5,          # LAND_SPEED 50           (4.7+: LAND_SPD_MS)
        "land_alt_low_m": 10,    # LAND_ALT_LOW 1000       (4.7+: LAND_ALT_LOW_M)
        "rtl_speed_ms": 4.5,     # RTL_SPEED 450           (4.7+: RTL_SPEED_MS)
        "rtl_alt_m": 10,         # RTL_ALT 1000            (4.7+: RTL_ALT_M)
        "rtl_loit_s": 1.0,       # RTL_LOIT_TIME 1000 ms
        "accel_ms2": 1.5,        # WPNAV_ACCEL 150         (4.7+: WP_ACC)
        "jerk_ms3": 1.0,         # WPNAV_JERK 1            (4.7+: WP_JERK)
        "yaw_rate_dps": 60,      # ATC_SLEW_YAW 6000       (4.7+: ATC_RATE_WPY_MAX)
        "takeoff_s": 2.5,        # TKOFF_SLEW_TIME 2 + MOT_SPOOL_TIME 0.5
        "ground_s": 10,          # armed on the ground: pilot Loiter -> AUTO, landing detection
    },
    "progress": {"resume_backoff_triggers": 2},
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load(path: str | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    path = path or os.environ.get("SURVEYDASH_CONFIG")
    base_dir = Path.cwd()
    if path:
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"config file {p} not found")
        cfg = _merge(cfg, yaml.safe_load(p.read_text(encoding="utf-8")) or {})
        base_dir = p.resolve().parent
    cfg["_base_dir"] = str(base_dir)
    data_dir = Path(os.path.expanduser(cfg["data_dir"]))
    cfg["data_dir"] = str(data_dir if data_dir.is_absolute() else (base_dir / data_dir).resolve())
    cfg["camera"] = resolve_camera(cfg)
    validate(cfg)
    return cfg


def resolve_camera(cfg: dict) -> dict:
    """`camera` names a profile in `cameras`; an inline dict (older configs) is used as it is."""
    c = cfg["camera"]
    if isinstance(c, str):
        if c not in cfg["cameras"]:
            raise ValueError(f"camera {c!r} is not one of the profiles in cameras: {sorted(cfg['cameras'])}")
        c = dict(cfg["cameras"][c], profile=c)
    elif isinstance(c, dict):
        c = dict(c, profile=c.get("profile", "custom"))
    else:
        raise ValueError("camera must name a profile in cameras")
    c.setdefault("blocked_px", [])
    c.setdefault("mount_yaw_deg", 0)
    return c


def validate_camera(c: dict) -> None:
    for k in ("focal_mm", "sensor_w_mm", "sensor_h_mm", "image_w_px", "image_h_px", "exposure_us"):
        if float(c.get(k, 0)) <= 0:
            raise ValueError(f"camera {c.get('profile')!r}: {k} must be positive")
    w, h = int(c["image_w_px"]), int(c["image_h_px"])
    for r in c["blocked_px"]:
        if len(r) != 4 or not (0 <= r[0] < r[2] <= w and 0 <= r[1] < r[3] <= h):
            raise ValueError(f"camera {c.get('profile')!r}: blocked_px {r} must be [x0, y0, x1, y1] inside {w} x {h}")
    m = c["mount_yaw_deg"]
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not -180 <= m <= 360:
        raise ValueError(f"camera {c.get('profile')!r}: mount_yaw_deg must be degrees, -180..360 "
                         f"(0 = image top towards the nose, 90 = towards the drone's right)")
    for top_forward in (True, False):
        usable_px(Camera.from_config(c), top_forward)       # raises if a blocked part covers the centre


def validate(cfg: dict) -> None:
    check_own_sysid(cfg["mavlink"]["system_id"])
    validate_camera(cfg["camera"])
    b = cfg["battery"]
    if b["chemistry"] not in REST_CURVES:
        raise ValueError(f"battery.chemistry must be one of {sorted(REST_CURVES)}, got {b['chemistry']!r}")
    if int(b["cells"]) <= 0:
        raise ValueError("battery.cells must be positive")
    e = cfg["energy"]
    if not 0 <= float(e["reserve_pct"]) < 100 or float(e["full_pack_minutes"]) <= 0:
        raise ValueError("energy.reserve_pct must be 0..99 and energy.full_pack_minutes positive")
    old = sorted(k for k in ("climb_ms", "descent_ms", "land_ms", "land_alt_low_m", "rtl_speed_ms", "turn_s", "fixed_s")
                 if k in e)
    if old:
        raise ValueError(f"energy.{', energy.'.join(old)} moved to the 'vehicle' section (see config.example.yaml)")
    v = cfg["vehicle"]
    for k in ("climb_ms", "descent_ms", "land_ms", "rtl_speed_ms", "accel_ms2", "jerk_ms3", "yaw_rate_dps"):
        if float(v[k]) <= 0:
            raise ValueError(f"vehicle.{k} must be positive")
    for k in ("land_alt_low_m", "rtl_alt_m", "rtl_loit_s", "takeoff_s", "ground_s"):
        if float(v[k]) < 0:
            raise ValueError(f"vehicle.{k} must not be negative")
    if float(cfg["limits"]["max_home_distance_m"]) <= 0:
        raise ValueError("limits.max_home_distance_m must be positive")
