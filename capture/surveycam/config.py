"""Configuration: defaults merged with an optional YAML file."""
from __future__ import annotations

import copy
import os

import yaml

from .geo import REST_CURVES

DEFAULTS = {
    "data_root": "/data/surveys",
    "timezone": "Asia/Kolkata",
    "mavlink": {
        # TELEM2 on header pins 8/10:    /dev/ttyTHS1 on JetPack 6 (/dev/ttyTHS0 on JetPack 5)
        # Behind mavlink-router:         udpin:127.0.0.1:14560
        # ArduPilot SITL SERIAL2:        tcp:127.0.0.1:5763
        "connection": "/dev/ttyTHS1",
        "baud": 921600,
        "system_id": 1,          # replaced by the autopilot's own sysid once its heartbeat arrives
        "component_id": 100,     # MAV_COMP_ID_CAMERA
        "pose_rate_hz": 20,
    },
    "camera": {
        "type": "zed",           # zed | fake
        "model": "ZED X 2.2mm",
        "resolution": "HD1200",
        "fps": 15,
        "save_right": False,
        # The ZED SDK re-optimises the rectification from the scene at every open by default, so fx
        # moved 724.7 / 725.6 / 725.2 px over three opens. Off = factory calibration, same every flight.
        "self_calibration": False,
        # lock_in_flight: auto-exposure on the ground (exposure capped at max_exposure_us, metered away
        # from mask_px), locked once per flight when the drone reaches survey altitude in AUTO (or at the
        # first photo), back to auto at disarm. The photos of a flight share one setting (comparable
        # index values) and each flight suits its own light. fixed: the four values below for every
        # photo (null = auto for that one).
        "exposure_mode": "lock_in_flight",
        "max_exposure_us": 1500,     # 5 m/s x 1.5 ms = 7.5 mm of blur, under 0.2 px at 4.1 cm/px (30 m)
        "lock_alt_margin_m": 2.0,    # lock once within this of the mission altitude
        "too_dark_mean": 40,         # warn if the first photos of a flight average below this (0..255)
        "exposure_time_us": 800,     # fixed mode. ZED X (GMSL): microseconds, 28..66000
        "analog_gain": 1000,         # fixed mode. ZED X: mdB, default range 1000..16000
        "digital_gain": 1,           # fixed mode. ZED X: factor 1..256
        "white_balance_k": 5500,     # 2800..6500, step 100 (both modes)
        # Image parts the drone covers, [x0, y0, x1, y1] px of the left image: the left landing skid
        # (13 Nov photos). Each photo gets Fnn_nnnn_mask.png beside it (black = ignore, read by WebODM)
        # and the auto-exposure meters away from it. The dashboard's camera profile lists the same
        # area (blocked_px). [] = no mask.
        "mask_px": [[150, 110, 470, 1200]],
        # Where the image's top edge points, clockwise from the drone's nose (90 = camera turned so its top
        # faces the drone's right). geo.txt gives the camera's own heading (drone yaw + this), which is what
        # OpenDroneMap reads there. Must match mount_yaw_deg in the dashboard's camera profile.
        "mount_yaw_deg": 0,
        "pixel_size_mm": 0.003,
        "nominal_focal_mm": 2.17,
    },
    "battery": {
        "cells": 6,                  # set to your pack (used for resting-voltage % estimate)
        "chemistry": "liion",        # liion | lipo: which resting-voltage curve to use (geo.REST_CURVES)
        "warn_below_pct": 90,
        "hot_swap": False,           # set true once a hold-up supply keeps Pixhawk + Jetson alive through swaps
        "set_fc_charge": True,       # tell the Pixhawk the real charge of a partly used pack (needs BATT_OPTIONS=1 on DroneCAN)
    },
    "reminders": {
        "enabled": True,
        "no_trigger_warn_s": 90,     # warn if this long in AUTO with zero images in the flight
        "panel_rc_channel": 8,       # RC switch for panel shots; its RCn_OPTION must be 9 (camera trigger)
        "disk_warn_every_s": 600,
    },
    "storage": {"min_free_gb": 20},
    "clock": {"set_from_gps": True, "max_drift_s": 2.0},
    "session": {
        "match_radius_m": 400,
        # The dashboard's active survey names the session, but only while the drone is within this
        # distance of the survey boundary; farther away the survey is clearly not the one being flown.
        "survey_radius_m": 300,
    },
    "shutdown": {"rc_channel": 0, "hold_s": 3.0},   # 0 = disabled; e.g. 9 = hold RC9 high 3 s while disarmed
    "http": {"enabled": True, "port": 8080},
    "telemetry_hz": 2,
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
    path = path or os.environ.get("SURVEYCAM_CONFIG")
    if path and os.path.exists(path):
        with open(path) as f:
            cfg = _merge(cfg, yaml.safe_load(f) or {})
    chem = cfg["battery"].get("chemistry")
    if chem not in REST_CURVES:
        raise ValueError(f"battery.chemistry must be one of {sorted(REST_CURVES)}, got {chem!r}")
    validate_camera(cfg["camera"])
    return cfg


def validate_camera(c: dict) -> None:
    if c.get("exposure_mode") not in ("lock_in_flight", "fixed"):
        raise ValueError(f"camera.exposure_mode must be lock_in_flight or fixed, got {c.get('exposure_mode')!r}")
    if float(c.get("max_exposure_us") or 0) <= 0:
        raise ValueError("camera.max_exposure_us must be positive")
    for r in c.get("mask_px") or []:
        if len(r) != 4 or not (0 <= r[0] < r[2] and 0 <= r[1] < r[3]):
            raise ValueError(f"camera.mask_px {r} must be [x0, y0, x1, y1] with x0 < x1 and y0 < y1")
    m = c.get("mount_yaw_deg", 0)
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not -180 <= m <= 360:
        raise ValueError(f"camera.mount_yaw_deg must be degrees, -180..360 (0 = image top towards the nose), got {m!r}")
