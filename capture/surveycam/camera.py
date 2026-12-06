"""Cameras. The grab loop runs continuously; a capture request is fulfilled with the NEXT frame
grabbed after the trigger (<= 1/fps later). Each frame carries its own exposure timestamp converted
to the local monotonic clock, and the pose is interpolated at exactly that time, so the delay
does not affect the geotag.

Exposure (camera.exposure_mode): in lock_in_flight the camera runs its auto-exposure, capped at
max_exposure_us and metered away from the drone's own parts (mask_px). The service freezes it once
per flight (lock_exposure) and lets it go at disarm (unlock_exposure). The camera calls happen on the
grab thread; the service only posts requests. Each frame carries the settings it was taken with.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

log = logging.getLogger("camera")

EXPOSURE_KEYS = ("exposure_time_us", "analog_gain", "digital_gain")


class Frame:
    __slots__ = ("mono", "wall", "left", "right", "seq", "settings")

    def __init__(self, mono, wall, left, right=None, seq=0, settings=None):
        self.mono, self.wall, self.left, self.right, self.seq = mono, wall, left, right, seq
        self.settings = settings or {}


def _widest_gap(spans, size: int) -> tuple[int, int]:
    """The longest stretch of 0..size not covered by any (start, end) span; (0, 0) if none."""
    best, x = (0, 0), 0
    for b0, b1 in sorted(spans) + [(size, size)]:
        if b0 - x > best[1] - best[0]:
            best = (x, b0)
        x = max(x, b1)
    return best


def free_band(mask_px, width: int, height: int) -> tuple[int, int, int, int]:
    """The largest full-height band of columns or full-width band of rows clear of every mask
    rectangle, as (x, y, w, h): where the auto-exposure meters, so the drone's dark skid does not make
    it brighten the photos. A skid down one side leaves columns, one along the top or bottom (camera
    turned 90 degrees on its mount) leaves rows."""
    rects = list(mask_px or [])
    if not rects:
        return 0, 0, width, height
    x0, x1 = _widest_gap([(max(0, int(r[0])), min(width, int(r[2]))) for r in rects], width)
    y0, y1 = _widest_gap([(max(0, int(r[1])), min(height, int(r[3]))) for r in rects], height)
    if max((x1 - x0) * height, (y1 - y0) * width) <= 0:
        return 0, 0, width, height
    if (x1 - x0) * height >= (y1 - y0) * width:
        return x0, 0, x1 - x0, height
    return 0, y0, width, y1 - y0


def mask_png(mask_px, width: int, height: int) -> bytes:
    """OpenDroneMap / WebODM image mask: black where the drone covers the image, white elsewhere."""
    import cv2
    m = np.full((height, width), 255, np.uint8)
    for x0, y0, x1, y1 in mask_px:
        m[int(y0):int(y1), int(x0):int(x1)] = 0
    ok, buf = cv2.imencode(".png", m)
    if not ok:
        raise RuntimeError("could not encode the image mask")
    return buf.tobytes()


def brightness(img, mask_px) -> float:
    """Mean pixel value (0..255) of a photo outside the mask, on a 1-in-8 subsample."""
    s = 8
    small = img[::s, ::s]
    keep = np.ones(small.shape[:2], bool)
    for x0, y0, x1, y1 in mask_px or []:
        keep[int(y0) // s:-(-int(y1) // s), int(x0) // s:-(-int(x1) // s)] = False
    return float(small[keep].mean()) if keep.any() else float(small.mean())


class CameraBase:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.ok = False
        self.error = "starting"
        self.info: dict = {}
        self.settings: dict = {}
        self.live: dict = {}              # what the auto-exposure is doing now (read about once a second)
        self.gain_max = None              # top of the auto analog-gain range (mdB), read at open
        self.exposure_locked = False
        self._locked_values = None        # exposure, analog and digital gain frozen for this flight
        self._exp_req = None              # ("lock", callback) or ("unlock", None), done on the grab thread
        self.frames = 0
        self._pending = []           # list of callbacks waiting for the next frame
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    @property
    def auto_mode(self) -> bool:
        return self.cfg.get("exposure_mode", "lock_in_flight") == "lock_in_flight"

    def start(self):
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()

    def stop(self, timeout=15.0):
        """Stop the grab loop and wait for the camera to be closed (a ZED open takes ~5 s)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def request_capture(self, callback, want_right=False):
        with self._lock:
            self._pending.append((callback, want_right))

    def grab_blocking(self, timeout=1.5):
        box, ev = {}, threading.Event()

        def cb(fr):
            box["f"] = fr
            ev.set()

        self.request_capture(cb)
        ev.wait(timeout)
        return box.get("f")

    def lock_exposure(self, callback=None):
        """Freeze the auto-exposure where it is now. callback(settings) once done (settings is None
        if the camera could not report its exposure). Only in lock_in_flight mode."""
        if self.auto_mode:
            self._exp_req = ("lock", callback)

    def unlock_exposure(self):
        if self.auto_mode:
            self._exp_req = ("unlock", None)

    @property
    def light_low(self) -> bool:
        """The auto-exposure is at its longest exposure and highest gain, so it cannot make the
        photos as bright as it wants: too dark to survey."""
        if not self.auto_mode or self.exposure_locked:
            return False
        exp, gain = self.live.get("exposure_time_us"), self.live.get("analog_gain")
        if exp is None or gain is None:
            return False
        at_cap = exp >= 0.95 * float(self.cfg.get("max_exposure_us", 1500))
        return at_cap and (gain >= 0.95 * float(self.gain_max or 16000) or (self.live.get("digital_gain") or 1) > 1)

    def _take_pending(self):
        with self._lock:
            p, self._pending = self._pending, []
        return p

    def _frame_settings(self) -> dict:
        """The settings a frame grabbed now was taken with."""
        if self.auto_mode and not self.exposure_locked:
            s = self._read_exposure()
            s["white_balance_k"] = self.settings.get("white_balance_k")
            return s
        return dict(self.settings)

    def _do_exposure_request(self):
        req, self._exp_req = self._exp_req, None
        if req is None:
            return
        kind, cb = req
        if kind == "unlock":
            if self.exposure_locked:
                self.exposure_locked = False
                self._apply_settings()
                log.info("exposure back to auto")
            return
        if not self.exposure_locked:
            cur = self._read_exposure()
            if any(cur.get(k) is None for k in EXPOSURE_KEYS):
                log.warning("exposure not locked: the camera did not report %s", cur)
                if cb:
                    cb(None)
                return
            self._locked_values = cur
            self.exposure_locked = True
            self._apply_settings()
            log.info("exposure locked: %s", self.settings)
        if cb:
            cb(dict(self.settings))

    def _read_exposure(self) -> dict:
        raise NotImplementedError

    def _apply_settings(self):
        raise NotImplementedError

    def _run(self):
        raise NotImplementedError


class FakeCamera(CameraBase):
    """Synthetic frames for bench/SITL testing without a ZED. Its auto-exposure reports `live`."""

    def __init__(self, cfg: dict):
        super().__init__(cfg)
        self.live = {"exposure_time_us": 500, "analog_gain": 2000, "digital_gain": 1}

    def _read_exposure(self) -> dict:
        return dict(self.live)

    def _apply_settings(self):
        if self.exposure_locked:
            self.settings = dict(self._locked_values, white_balance_k=self.cfg.get("white_balance_k"), locked=True)
        elif self.auto_mode:
            self.settings = {"aec_agc": 1, "white_balance_k": self.cfg.get("white_balance_k")}
        else:
            self.settings = {k: self.cfg.get(k) for k in EXPOSURE_KEYS + ("white_balance_k",)}

    def _run(self):
        import cv2
        w, h = 1920, 1200
        yy, xx = np.mgrid[0:h, 0:w]
        base = np.dstack([(xx * 255 // w), (yy * 255 // h), np.full_like(xx, 90)]).astype(np.uint8)
        fps = self.cfg.get("fps", 15)
        self.info = {"model": "FAKE", "fx": 1333.0, "fy": 1333.0, "cx": w / 2, "cy": h / 2,
                     "width": w, "height": h, "serial": 0}
        self._apply_settings()
        self.ok, self.error = True, None
        seq = 0
        while not self._stop.is_set():
            t0 = time.monotonic()
            self._do_exposure_request()
            pend = self._take_pending()
            if pend:
                img = base.copy()
                cv2.putText(img, time.strftime("%H:%M:%S") + f" #{seq}", (60, 160),
                            cv2.FONT_HERSHEY_SIMPLEX, 4, (255, 255, 255), 8)
                fr = Frame(t0, time.time(), img, img if any(p[1] for p in pend) else None, seq,
                           self._frame_settings())
                for cb, _ in pend:
                    cb(fr)
            seq += 1
            self.frames += 1
            time.sleep(max(0.0, 1.0 / fps - (time.monotonic() - t0)))


class ZedCamera(CameraBase):
    """ZED X over GMSL2 (ZED Link Duo) via the ZED SDK Python API (pyzed)."""

    def _open(self):
        import pyzed.sl as sl
        self.sl = sl
        init = sl.InitParameters()
        init.camera_resolution = getattr(sl.RESOLUTION, self.cfg.get("resolution", "HD1200"))
        init.camera_fps = int(self.cfg.get("fps", 15))
        init.depth_mode = sl.DEPTH_MODE.NONE        # stills only; saves GPU/CPU
        init.camera_disable_self_calib = not self.cfg.get("self_calibration", False)
        init.sdk_verbose = 0
        zed = self.zed = sl.Camera()               # set first so _close() also closes a failed open
        err = zed.open(init)
        if err != sl.ERROR_CODE.SUCCESS:
            raise RuntimeError(f"zed.open: {err}")
        ci = zed.get_camera_information()
        cc = ci.camera_configuration
        lc = cc.calibration_parameters.left_cam
        self.info = {"model": str(ci.camera_model), "serial": int(ci.serial_number),
                     "width": int(cc.resolution.width), "height": int(cc.resolution.height),
                     "fx": float(lc.fx), "fy": float(lc.fy), "cx": float(lc.cx), "cy": float(lc.cy),
                     "h_fov": float(getattr(lc, "h_fov", 0.0)), "v_fov": float(getattr(lc, "v_fov", 0.0)),
                     "firmware": int(getattr(cc, "firmware_version", 0))}
        self._apply_settings()
        log.info("ZED open: %s", self.info)

    def _set(self, name, value):
        sl = self.sl
        vs = getattr(sl.VIDEO_SETTINGS, name, None)
        if vs is None:
            log.warning("VIDEO_SETTINGS.%s not in this SDK", name)
            return None
        try:
            self.zed.set_camera_settings(vs, int(value))
            return self._get(name)
        except Exception as e:
            log.warning("set %s=%s failed: %s", name, value, e)
            return None

    def _get(self, name):
        vs = getattr(self.sl.VIDEO_SETTINGS, name, None)
        if vs is None:
            return None
        try:
            r = self.zed.get_camera_settings(vs)
            return r[1] if isinstance(r, tuple) else r
        except Exception as e:
            log.warning("get %s failed: %s", name, e)
            return None

    def _read_exposure(self) -> dict:
        return {"exposure_time_us": self._get("EXPOSURE_TIME"), "analog_gain": self._get("ANALOG_GAIN"),
                "digital_gain": self._get("DIGITAL_GAIN")}

    def _set_exposure(self, values: dict) -> dict:
        self._set("AEC_AGC", 0)
        return {"exposure_time_us": self._set("EXPOSURE_TIME", values["exposure_time_us"]),
                "analog_gain": self._set("ANALOG_GAIN", values["analog_gain"]),
                "digital_gain": self._set("DIGITAL_GAIN", values["digital_gain"])}

    def _auto_exposure(self) -> dict:
        """Auto-exposure capped at max_exposure_us, metered on the part of the image clear of mask_px."""
        sl, c = self.sl, self.cfg
        s = {"aec_agc": self._set("AEC_AGC", 1)}
        cap = int(c.get("max_exposure_us", 1500))
        try:
            r = self.zed.get_camera_settings_range(sl.VIDEO_SETTINGS.AUTO_EXPOSURE_TIME_RANGE)
            lo = int(r[1]) if r[0] == sl.ERROR_CODE.SUCCESS else 28
            err = self.zed.set_camera_settings_range(sl.VIDEO_SETTINGS.AUTO_EXPOSURE_TIME_RANGE, lo, cap)
            if err != sl.ERROR_CODE.SUCCESS:
                log.warning("auto-exposure cap %d us not applied: %s", cap, err)
            r = self.zed.get_camera_settings_range(sl.VIDEO_SETTINGS.AUTO_EXPOSURE_TIME_RANGE)
            s["exposure_range_us"] = [int(r[1]), int(r[2])]
            if int(r[2]) > cap * 1.05:
                log.warning("auto-exposure range reads %s, cap %d us: photos may blur", s["exposure_range_us"], cap)
            g = self.zed.get_camera_settings_range(sl.VIDEO_SETTINGS.AUTO_ANALOG_GAIN_RANGE)
            if g[0] == sl.ERROR_CODE.SUCCESS:
                self.gain_max = int(g[2])
                s["analog_gain_range"] = [int(g[1]), int(g[2])]
            x, y, w, h = free_band(c.get("mask_px"), int(self.info["width"]), int(self.info["height"]))
            roi = sl.Rect()
            roi.x, roi.y, roi.width, roi.height = x, y, w, h
            err = self.zed.set_camera_settings_roi(sl.VIDEO_SETTINGS.AEC_AGC_ROI, roi)
            if err != sl.ERROR_CODE.SUCCESS:
                log.warning("auto-exposure metering area %s not applied: %s", (x, y, w, h), err)
            else:
                s["metering_px"] = [x, y, w, h]
        except Exception as e:
            log.warning("auto-exposure limits not applied: %s", e)
        return s

    def _apply_settings(self):
        c = self.cfg
        s = {}
        if self.exposure_locked:
            s = dict(self._set_exposure(self._locked_values), locked=True)
        elif self.auto_mode:
            s = self._auto_exposure()
        elif c.get("exposure_time_us") is None and c.get("analog_gain") is None:
            s["aec_agc"] = self._set("AEC_AGC", 1)
        else:
            self._set("AEC_AGC", 0)
            if c.get("exposure_time_us") is not None:
                s["exposure_time_us"] = self._set("EXPOSURE_TIME", c["exposure_time_us"])
            if c.get("analog_gain") is not None:
                s["analog_gain"] = self._set("ANALOG_GAIN", c["analog_gain"])
            if c.get("digital_gain") is not None:
                s["digital_gain"] = self._set("DIGITAL_GAIN", c["digital_gain"])
        if c.get("white_balance_k") is None:
            s["wb_auto"] = self._set("WHITEBALANCE_AUTO", 1)
        else:
            self._set("WHITEBALANCE_AUTO", 0)
            s["white_balance_k"] = self._set("WHITEBALANCE_TEMPERATURE", c["white_balance_k"])
        self.settings = s
        log.info("camera settings read back: %s", s)

    def set_exposure(self, exposure_us=None, gain=None, wb_k=None):
        """Change locked settings between flights (from the web page)."""
        if exposure_us is not None:
            self.cfg["exposure_time_us"] = exposure_us
        if gain is not None:
            self.cfg["analog_gain"] = gain
        if wb_k is not None:
            self.cfg["white_balance_k"] = wb_k
        self._reapply = True

    def _run(self):
        self._reapply = False
        while not self._stop.is_set():
            try:
                self._open()
                self._grab_loop()
            except Exception as e:
                self.ok, self.error = False, str(e)
                log.warning("ZED error: %s; retrying in 3 s", e)
                self._close()
                self._stop.wait(3)
        self._close()
        log.info("ZED closed")

    def _close(self):
        zed, self.zed = getattr(self, "zed", None), None
        if zed is not None:
            try:
                zed.close()
            except Exception:
                pass

    def _grab_loop(self):
        sl = self.sl
        rt = sl.RuntimeParameters()
        left, right = sl.Mat(), sl.Mat()
        fails = 0
        reapplied_after_start = False
        self.ok, self.error = True, None
        while not self._stop.is_set():
            err = self.zed.grab(rt)
            if err != sl.ERROR_CODE.SUCCESS:
                fails += 1
                if fails > 30:
                    raise RuntimeError(f"grab failing: {err}")
                time.sleep(0.02)
                continue
            fails = 0
            self.frames += 1
            if (self.frames == 15 and not reapplied_after_start) or self._reapply:
                self._apply_settings()       # some settings only stick after streaming starts
                reapplied_after_start, self._reapply = True, False
            self._do_exposure_request()
            if self.auto_mode and not self.exposure_locked and self.frames % 15 == 0:
                self.live = self._read_exposure()
            pend = self._take_pending()
            if not pend:
                continue
            ts_ns = self.zed.get_timestamp(sl.TIME_REFERENCE.IMAGE).get_nanoseconds()
            now_wall, now_mono = time.time(), time.monotonic()
            frame_mono = now_mono - (now_wall - ts_ns / 1e9)
            self.zed.retrieve_image(left, sl.VIEW.LEFT)
            l_img = left.get_data()[:, :, :3].copy()           # BGRA -> BGR
            r_img = None
            if any(p[1] for p in pend):
                self.zed.retrieve_image(right, sl.VIEW.RIGHT)
                r_img = right.get_data()[:, :, :3].copy()
            fr = Frame(frame_mono, ts_ns / 1e9, l_img, r_img, self.frames, self._frame_settings())
            for cb, _ in pend:
                try:
                    cb(fr)
                except Exception:
                    log.exception("capture callback failed")


def make_camera(cfg: dict) -> CameraBase:
    return FakeCamera(cfg) if cfg.get("type") == "fake" else ZedCamera(cfg)
