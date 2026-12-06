"""Exposure in lock_in_flight mode: auto on the ground, locked once per flight at survey altitude (or
at the first photo), auto again at disarm; the light-too-low and photos-too-dark warnings; a mask
beside every survey photo. Runs without SITL or a camera: the fake camera's exposure requests are
handled by hand, as its grab thread would.
"""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

import cv2
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.camera import Frame, brightness, free_band, mask_png  # noqa: E402
from surveycam.service import Service  # noqa: E402
from surveycam.storage import Writer  # noqa: E402

PINNED = {"exposure_time_us": 1500, "analog_gain": 16000, "digital_gain": 1}    # dusk: AE at its limits
DAYLIGHT = {"exposure_time_us": 640, "analog_gain": 3200, "digital_gain": 1}


class ServiceExposureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = config.load(None)
        cfg.update(data_root=self.tmp.name, http={"enabled": False})
        cfg["camera"]["type"] = "fake"
        cfg["clock"]["set_from_gps"] = False
        cfg["battery"]["set_fc_charge"] = False
        self.svc = Service(cfg)
        self.svc._finalize_flight = lambda f: None          # no report thread racing the cleanup
        self.cam = self.svc.cam
        self.cam.ok = True
        self.cam.live = dict(DAYLIGHT)
        self.cam._apply_settings()
        self.said = []
        self.svc.say = lambda text, *a: self.said.append(text)
        self.svc.mav.request_mission = lambda cb: None
        self.jobs = []
        self.svc.writer.submit = self.jobs.append
        st = self.svc.mav.state
        st.connected, st.gps_fix, st.lat, st.lon = True, 3, 16.802, 81.524
        st.params.update(CAM1_TYPE=5, RC12_OPTION=9)
        self.t = 1000.0

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, dt=0.25):
        self.t += dt
        with unittest.mock.patch("time.monotonic", return_value=self.t):
            self.svc.tick()
        self.cam._do_exposure_request()          # what the grab thread does every frame

    def arm(self, mission_alt=30.0):
        st = self.svc.mav.state
        st.armed, st.mode, st.rel_alt = True, "LOITER", 0.0
        self.tick()
        f = self.svc.flight
        if mission_alt is not None:
            f["rec"]["mission_alt_m"] = mission_alt
        return f

    def fly_to(self, rel_alt, mode="AUTO"):
        st = self.svc.mav.state
        st.mode, st.rel_alt = mode, rel_alt
        self.tick()

    def photo(self, kind="survey", trig=2, value=100):
        img = np.full((1200, 1920, 3), value, np.uint8)
        img[110:, 150:470] = 5                                  # the dark skid
        fr = Frame(self.t, time.time(), img, settings=self.cam._frame_settings())
        self.svc._on_frame(fr, kind, self.t, trig)
        return self.jobs[-1]

    def test_locks_once_at_survey_altitude_and_unlocks_at_disarm(self):
        f = self.arm()
        self.fly_to(15.0)
        self.assertFalse(self.cam.exposure_locked)                # still climbing
        self.fly_to(28.5)
        self.assertTrue(self.cam.exposure_locked)
        lock = f["rec"]["exposure_lock"]
        self.assertEqual((lock["exposure_time_us"], lock["analog_gain"], lock["when"]), (640, 3200, "at survey altitude"))
        self.assertIn("CAM: F01 exposure locked 0.64ms 3.2dB", self.said)
        self.assertTrue(all(len(s) <= 50 for s in self.said))
        self.cam.live = {"exposure_time_us": 200, "analog_gain": 1000, "digital_gain": 1}   # a brighter spell
        self.fly_to(30.0)
        self.assertEqual(f["rec"]["exposure_lock"]["exposure_time_us"], 640)    # one lock per flight
        job = self.photo()
        self.assertEqual((job["csv_row"]["exposure_time_us"], job["csv_row"]["analog_gain"]), (640, 3200))
        self.svc.mav.state.armed = False
        self.tick()
        self.assertFalse(self.cam.exposure_locked)                # auto again for the post panel

    def test_locks_at_the_first_photo_without_a_mission_altitude(self):
        f = self.arm(mission_alt=None)
        self.fly_to(30.0)
        self.assertFalse(self.cam.exposure_locked)
        self.svc.on_trigger(self.t, 2)
        self.cam._do_exposure_request()
        self.assertTrue(self.cam.exposure_locked)
        self.assertEqual(f["rec"]["exposure_lock"]["when"], "at the first photo")

    def test_not_in_auto_no_lock(self):
        self.arm()
        self.fly_to(30.0, mode="LOITER")
        self.assertFalse(self.cam.exposure_locked)

    def test_each_flight_gets_its_own_lock(self):
        self.arm()
        self.fly_to(30.0)
        self.svc.mav.state.armed = False
        self.tick()
        self.cam.live = {"exposure_time_us": 900, "analog_gain": 5000, "digital_gain": 1}
        f2 = self.arm()
        self.fly_to(30.0)
        self.assertEqual(f2["n"], 2)
        self.assertEqual(f2["rec"]["exposure_lock"]["exposure_time_us"], 900)

    def test_failed_lock_is_reported_once(self):
        f = self.arm()
        self.cam.live = {"exposure_time_us": None, "analog_gain": None, "digital_gain": None}
        self.fly_to(30.0)
        self.fly_to(30.0)
        self.assertFalse(self.cam.exposure_locked)
        self.assertEqual(sum("NOT locked" in s for s in self.said), 1)
        self.assertNotIn("exposure_lock", f["rec"])

    def test_fixed_mode_never_locks(self):
        self.cam.cfg["exposure_mode"] = "fixed"
        self.cam.live = dict(PINNED)
        self.cam._apply_settings()
        f = self.arm()
        self.fly_to(30.0)
        self.svc.on_trigger(self.t, 2)
        self.cam._do_exposure_request()
        self.assertFalse(self.cam.exposure_locked)
        self.assertNotIn("exposure_lock", f["rec"])
        self.assertEqual(self.photo()["csv_row"]["exposure_time_us"], 800)
        self.assertFalse(self.cam.light_low)

    def test_light_too_low_on_the_ground_and_at_arming(self):
        self.cam.live = dict(PINNED)
        for _ in range(12):                                       # 3 s: not yet
            self.tick()
        self.assertFalse(any("LIGHT TOO LOW" in s for s in self.said))
        for _ in range(12):                                       # past 5 s
            self.tick()
        self.assertEqual(sum("LIGHT TOO LOW" in s for s in self.said), 1)
        with unittest.mock.patch("time.monotonic", return_value=self.t):
            self.assertTrue(self.svc.status()["light_low"])
        self.arm()
        self.assertIn("CAM: F01 LIGHT TOO LOW - photos dark", self.said)

    def test_light_recovers(self):
        self.cam.live = dict(PINNED)
        for _ in range(24):
            self.tick()
        self.cam.live = dict(DAYLIGHT)
        self.tick()
        with unittest.mock.patch("time.monotonic", return_value=self.t):
            self.assertFalse(self.svc.status()["light_low"])
        self.arm()
        self.assertFalse(any("F01 LIGHT TOO LOW" in s for s in self.said))

    def test_digital_gain_means_light_too_low(self):
        self.cam.live = {"exposure_time_us": 1500, "analog_gain": 9000, "digital_gain": 2}
        self.assertTrue(self.cam.light_low)
        self.cam.live = {"exposure_time_us": 1500, "analog_gain": 9000, "digital_gain": 1}
        self.assertFalse(self.cam.light_low)

    def test_dark_first_photos_warn_once(self):
        f = self.arm()
        for b in (12, 14, 9, 13, 15, 14, 12):
            self.svc._image_saved(f, False, b)
        self.assertEqual(sum("PHOTOS TOO DARK" in s for s in self.said), 1)
        self.assertIn("CAM: F01 PHOTOS TOO DARK (mean 13)", self.said)
        self.assertEqual(f["rec"]["too_dark"], 13)
        self.assertEqual(f["rec"]["images"], 7)

    def test_bright_photos_no_warning(self):
        f = self.arm()
        for _ in range(6):
            self.svc._image_saved(f, False, 110.0)
        self.assertFalse(any("TOO DARK" in s for s in self.said))
        self.assertNotIn("too_dark", f["rec"])

    def test_survey_photo_gets_a_mask_and_its_brightness_skips_the_skid(self):
        self.arm()
        job = self.photo(value=100)
        self.assertEqual(job["mask_path"].name, "F01_0001_mask.png")
        self.assertEqual(job["mask_path"].parent, job["left_path"].parent)
        m = cv2.imdecode(np.frombuffer(job["mask_png"], np.uint8), cv2.IMREAD_GRAYSCALE)
        self.assertEqual(m.shape, (1200, 1920))
        self.assertEqual((m[600, 300], m[600, 1000], m[50, 300]), (0, 255, 255))
        self.assertAlmostEqual(job["csv_row"]["brightness"], 100.0, delta=0.5)

    def test_panel_shot_has_no_mask(self):
        job = self.photo(kind="panel", trig=1)
        self.assertNotIn("mask_png", job)
        self.assertIn("brightness", job["csv_row"])

    def test_no_mask_configured(self):
        self.svc.cfg["camera"]["mask_px"] = []
        self.arm()
        self.assertNotIn("mask_png", self.photo())

    def test_status_reports_the_mount_for_the_dashboards_check(self):
        self.assertEqual(self.svc.status()["camera_mount"], {"mount_yaw_deg": 0, "mask_px": [[150, 110, 470, 1200]]})


class HelpersTest(unittest.TestCase):
    def test_free_band_is_the_widest_clear_strip(self):
        self.assertEqual(free_band([[150, 110, 470, 1200]], 1920, 1200), (470, 0, 1450, 1200))
        self.assertEqual(free_band([], 1920, 1200), (0, 0, 1920, 1200))
        self.assertEqual(free_band([[0, 0, 300, 1200], [1500, 0, 1920, 1200]], 1920, 1200), (300, 0, 1200, 1200))

    def test_free_band_below_a_skid_along_the_top_or_bottom(self):
        """Camera turned 90 degrees on its mount: the skid is a strip of rows, so the metering keeps rows."""
        self.assertEqual(free_band([[0, 1090, 1920, 1200]], 1920, 1200), (0, 0, 1920, 1090))
        self.assertEqual(free_band([[300, 0, 1600, 110]], 1920, 1200), (0, 110, 1920, 1090))

    def test_mask_png_and_brightness(self):
        m = cv2.imdecode(np.frombuffer(mask_png([[10, 20, 30, 40]], 64, 48), np.uint8), cv2.IMREAD_GRAYSCALE)
        self.assertEqual(int((m == 0).sum()), 20 * 20)
        img = np.full((1200, 1920, 3), 80, np.uint8)
        img[:, 150:470] = 0
        self.assertAlmostEqual(brightness(img, [[150, 0, 470, 1200]]), 80.0, delta=0.01)
        self.assertLess(brightness(img, []), 80.0)

    def test_writer_saves_the_mask_beside_the_photo(self):
        with tempfile.TemporaryDirectory() as d:
            w = Writer()
            w.start()
            img = np.zeros((48, 64, 3), np.uint8)
            png = mask_png([[0, 0, 10, 48]], 64, 48)
            w.submit({"left": img, "left_path": os.path.join(d, "F01_0001.tif"),
                      "mask_path": os.path.join(d, "F01_0001_mask.png"), "mask_png": png})
            w.drain(5)
            self.assertEqual(w.errors, 0, w.last_error)
            with open(os.path.join(d, "F01_0001_mask.png"), "rb") as fh:
                self.assertEqual(fh.read(), png)

    def test_config_checks_the_exposure_settings(self):
        c = dict(config.DEFAULTS["camera"])
        config.validate_camera(c)
        with self.assertRaises(ValueError):
            config.validate_camera(dict(c, exposure_mode="auto"))
        with self.assertRaises(ValueError):
            config.validate_camera(dict(c, mask_px=[[470, 0, 150, 1200]]))
        config.validate_camera(dict(c, mount_yaw_deg=-90))
        for bad in (900, "90", True):
            with self.assertRaisesRegex(ValueError, "mount_yaw_deg"):
                config.validate_camera(dict(c, mount_yaw_deg=bad))


if __name__ == "__main__":
    unittest.main()
