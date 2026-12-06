"""Camera profiles: `camera` names one of `cameras`; another camera is one more profile."""
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401  (sets sys.path)

from surveydash import config


def load_yaml(text: str) -> dict:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "c.yaml"
        p.write_text(text, encoding="utf-8")
        return config.load(str(p))


class CameraProfileTest(unittest.TestCase):
    def test_default_is_the_drones_wide_zed_x(self):
        c = config.load(None)["camera"]
        self.assertEqual((c["profile"], c["focal_mm"]), ("zedx-2.2mm", 2.17))
        self.assertEqual(c["blocked_px"], [[150, 110, 470, 1200]])

    def test_switch_profile_by_name(self):
        c = load_yaml("camera: zedx-4mm\n")["camera"]
        self.assertEqual((c["profile"], c["focal_mm"], c["blocked_px"]), ("zedx-4mm", 4.0, []))

    def test_new_profile_in_the_config_file(self):
        c = load_yaml("camera: rededge-test\n"
                      "cameras:\n"
                      "  rededge-test: {name: RE test, focal_mm: 5.5, sensor_w_mm: 4.8, sensor_h_mm: 3.6,\n"
                      "                 image_w_px: 1456, image_h_px: 1088, exposure_us: 1000}\n")["camera"]
        self.assertEqual((c["profile"], c["image_w_px"], c["blocked_px"]), ("rededge-test", 1456, []))
        self.assertIn("zedx-2.2mm", config.DEFAULTS["cameras"])          # the built-in ones stay

    def test_inline_camera_from_an_older_config_still_works(self):
        c = load_yaml("camera: {name: old, focal_mm: 4.0, sensor_w_mm: 5.76, sensor_h_mm: 3.6,\n"
                      "         image_w_px: 1920, image_h_px: 1200, exposure_us: 800}\n")["camera"]
        self.assertEqual((c["profile"], c["focal_mm"]), ("custom", 4.0))

    def test_turned_camera_profile(self):
        self.assertEqual(config.load(None)["camera"]["mount_yaw_deg"], 0)
        c = load_yaml("camera: zedx-2.2mm-turned\n")["camera"]
        self.assertEqual((c["profile"], c["mount_yaw_deg"], c["blocked_px"]),
                         ("zedx-2.2mm-turned", 90, [[0, 1090, 1920, 1200]]))
        c = load_yaml("camera: rededge-test\n"
                      "cameras:\n"
                      "  rededge-test: {name: RE test, focal_mm: 5.5, sensor_w_mm: 4.8, sensor_h_mm: 3.6,\n"
                      "                 image_w_px: 1456, image_h_px: 1088, exposure_us: 1000}\n")["camera"]
        self.assertEqual(c["mount_yaw_deg"], 0)                        # not given: faces forward
        with self.assertRaisesRegex(ValueError, "mount_yaw_deg"):
            load_yaml("cameras:\n  zedx-2.2mm: {mount_yaw_deg: 900}\n")

    def test_unknown_profile_and_bad_blocked_area_are_refused(self):
        with self.assertRaisesRegex(ValueError, "not one of the profiles"):
            load_yaml("camera: nope\n")
        with self.assertRaisesRegex(ValueError, "blocked_px"):
            load_yaml("cameras:\n  zedx-2.2mm: {blocked_px: [[150, 110, 2470, 1200]]}\n")
        with self.assertRaisesRegex(ValueError, "centre"):
            load_yaml("cameras:\n  zedx-2.2mm: {blocked_px: [[900, 500, 1000, 700]]}\n")


if __name__ == "__main__":
    unittest.main()
