"""The ZED calls behind the exposure lock, against a stub pyzed.sl that records them.

The calls and their signatures are the ZED SDK 5.5.1 Python API as read on the Jetson (13 Nov):
set_camera_settings_range(setting, min, max), get_camera_settings_range(setting) -> (err, min, max),
set_camera_settings_roi(setting, Rect, eye=SIDE.BOTH, reset=False).
"""
import os
import sys
import types
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

OK = "SUCCESS"
NAMES = ("AEC_AGC", "AEC_AGC_ROI", "AUTO_EXPOSURE_TIME_RANGE", "AUTO_ANALOG_GAIN_RANGE", "EXPOSURE_TIME",
         "ANALOG_GAIN", "DIGITAL_GAIN", "WHITEBALANCE_AUTO", "WHITEBALANCE_TEMPERATURE")


class Rect:
    x = y = width = height = 0


class StubZed:
    last = None

    def __init__(self):
        StubZed.last = self
        self.calls = []
        self.values = {"AEC_AGC": 1, "EXPOSURE_TIME": 9404, "ANALOG_GAIN": 10333, "DIGITAL_GAIN": 1}
        self.ranges = {"AUTO_EXPOSURE_TIME_RANGE": (28, 66000), "AUTO_ANALOG_GAIN_RANGE": (1000, 16000)}
        self.unreadable = set()

    def open(self, init):
        return OK

    def close(self):
        pass

    def get_camera_information(self):
        lc = NS(fx=725.0, fy=725.0, cx=966.0, cy=609.0)
        cc = NS(resolution=NS(width=1920, height=1200), firmware_version=2001, calibration_parameters=NS(left_cam=lc))
        return NS(camera_model="ZED X", serial_number=1, camera_configuration=cc)

    def set_camera_settings(self, vs, value=-1):
        self.calls.append(("set", vs, value))
        self.values[vs] = value
        return OK

    def get_camera_settings(self, vs):
        if vs in self.unreadable:
            raise RuntimeError("not readable")
        return (OK, self.values.get(vs, 0))

    def set_camera_settings_range(self, vs, mini=-1, maxi=-1):
        self.calls.append(("range", vs, mini, maxi))
        self.ranges[vs] = (mini, maxi)
        return OK

    def get_camera_settings_range(self, vs):
        return (OK,) + self.ranges[vs]

    def set_camera_settings_roi(self, vs, roi, eye=None, reset=False):
        self.calls.append(("roi", vs, (roi.x, roi.y, roi.width, roi.height)))
        return OK


def install_stub_sl():
    sl = types.ModuleType("pyzed.sl")
    sl.ERROR_CODE = NS(SUCCESS=OK)
    sl.RESOLUTION = NS(HD1200="HD1200")
    sl.DEPTH_MODE = NS(NONE="NONE")
    sl.VIDEO_SETTINGS = NS(**{n: n for n in NAMES})
    sl.InitParameters = lambda: NS()
    sl.Rect = Rect
    sl.Camera = StubZed
    pkg = types.ModuleType("pyzed")
    pkg.sl = sl
    sys.modules["pyzed"], sys.modules["pyzed.sl"] = pkg, sl


class ZedExposureTest(unittest.TestCase):
    def setUp(self):
        install_stub_sl()
        from surveycam import config
        from surveycam.camera import ZedCamera
        self.cfg = dict(config.DEFAULTS["camera"])
        self.cam = ZedCamera(self.cfg)

    def open(self):
        self.cam._open()
        return StubZed.last

    def test_auto_exposure_is_capped_and_metered_clear_of_the_skid(self):
        z = self.open()
        self.assertIn(("set", "AEC_AGC", 1), z.calls)
        self.assertIn(("range", "AUTO_EXPOSURE_TIME_RANGE", 28, 1500), z.calls)
        self.assertIn(("roi", "AEC_AGC_ROI", (470, 0, 1450, 1200)), z.calls)
        self.assertEqual(self.cam.gain_max, 16000)
        self.assertEqual(self.cam.settings["exposure_range_us"], [28, 1500])
        self.assertEqual(self.cam.settings["metering_px"], [470, 0, 1450, 1200])
        self.assertEqual(self.cam.settings["white_balance_k"], 5500)

    def test_lock_freezes_the_current_auto_values_and_unlock_restores_auto(self):
        z = self.open()
        z.values.update(EXPOSURE_TIME=640, ANALOG_GAIN=3200, DIGITAL_GAIN=1)
        got = []
        self.cam.lock_exposure(got.append)
        z.calls.clear()
        self.cam._do_exposure_request()
        self.assertTrue(self.cam.exposure_locked)
        self.assertEqual(z.calls[:4], [("set", "AEC_AGC", 0), ("set", "EXPOSURE_TIME", 640),
                                       ("set", "ANALOG_GAIN", 3200), ("set", "DIGITAL_GAIN", 1)])
        self.assertEqual((got[0]["exposure_time_us"], got[0]["analog_gain"], got[0]["locked"]), (640, 3200, True))
        self.assertEqual(self.cam._frame_settings()["exposure_time_us"], 640)
        self.cam._apply_settings()                     # the reapply after streaming starts keeps the lock
        self.assertEqual(z.values["AEC_AGC"], 0)
        self.cam.unlock_exposure()
        z.calls.clear()
        self.cam._do_exposure_request()
        self.assertFalse(self.cam.exposure_locked)
        self.assertIn(("set", "AEC_AGC", 1), z.calls)
        self.assertIn(("range", "AUTO_EXPOSURE_TIME_RANGE", 28, 1500), z.calls)

    def test_unreadable_exposure_is_not_locked(self):
        z = self.open()
        z.unreadable.add("EXPOSURE_TIME")
        got = []
        self.cam.lock_exposure(got.append)
        self.cam._do_exposure_request()
        self.assertFalse(self.cam.exposure_locked)
        self.assertEqual(got, [None])

    def test_auto_photos_record_their_own_exposure(self):
        z = self.open()
        z.values.update(EXPOSURE_TIME=300, ANALOG_GAIN=1500)
        s = self.cam._frame_settings()
        self.assertEqual((s["exposure_time_us"], s["analog_gain"], s["white_balance_k"]), (300, 1500, 5500))

    def test_fixed_mode_sets_the_configured_values(self):
        self.cfg["exposure_mode"] = "fixed"
        z = self.open()
        self.assertIn(("set", "AEC_AGC", 0), z.calls)
        self.assertIn(("set", "EXPOSURE_TIME", 800), z.calls)
        self.assertFalse(any(c[0] in ("range", "roi") for c in z.calls))
        self.cam.lock_exposure(lambda s: None)
        self.cam._do_exposure_request()
        self.assertFalse(self.cam.exposure_locked)


if __name__ == "__main__":
    unittest.main()
