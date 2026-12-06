"""EXIF geotags: panel shots get them too, and a row without a GPS fix (0.0 / 0.0) never does."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from surveycam import report  # noqa: E402

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover
    cv2 = None


def row(file, lat, lon, alt="12.5"):
    return {"file": file, "lat": lat, "lon": lon, "alt_msl": alt,
            "time_local": "2026-11-13T00:49:59.891+05:30", "yaw": "0", "pitch": "0", "roll": "0"}


class HasFix(unittest.TestCase):
    def test_rows(self):
        self.assertTrue(report.has_fix(row("a", "16.8352", "81.5349")))
        self.assertFalse(report.has_fix(row("a", "0.0", "0.0")))
        self.assertFalse(report.has_fix(row("a", "", "")))
        self.assertFalse(report.has_fix(row("a", "None", "None")))


class GeoTxt(unittest.TestCase):
    """OpenDroneMap reads geo.txt's yaw as where the image's top edge points: the drone's yaw plus the
    camera's turn on its mount."""

    def geo(self, mount_yaw_deg):
        with tempfile.TemporaryDirectory() as d:
            fd = Path(d)
            (fd / "images.csv").write_text("file,lat,lon,alt_msl,yaw,pitch,roll\n"
                                           "images/F01_0001.tif,16.8352,81.5349,40.1,300.5,1.2,-0.4\n"
                                           "images/F01_0002.tif,0.0,0.0,0.0,0,0,0\n")
            report.write_geo_txt(fd, mount_yaw_deg)
            return (fd / "geo.txt").read_text().splitlines()

    def test_camera_facing_forward(self):
        self.assertEqual(self.geo(0), ["EPSG:4326", "F01_0001.tif 81.5349 16.8352 40.1 300.5 1.2 -0.4"])

    def test_camera_turned_on_its_mount(self):
        self.assertEqual(self.geo(90)[1], "F01_0001.tif 81.5349 16.8352 40.1 30.50 1.2 -0.4")
        self.assertEqual(self.geo(-90)[1], "F01_0001.tif 81.5349 16.8352 40.1 210.50 1.2 -0.4")


@unittest.skipUnless(shutil.which("exiftool") and cv2, "needs exiftool + cv2")
class PanelGeotag(unittest.TestCase):
    def gps(self, p):
        out = subprocess.run(["exiftool", "-n", "-s3", "-GPSLatitude", "-GPSLongitude", str(p)],
                             capture_output=True, text=True).stdout.split()
        return [float(x) for x in out]

    def test_panel_shot_tagged_nofix_not(self):
        with tempfile.TemporaryDirectory() as d:
            sdir = Path(d)
            (sdir / "calibration").mkdir()
            for n in ("pre_F01_01.tif", "pre_F01_02.tif"):
                cv2.imwrite(str(sdir / "calibration" / n), np.zeros((8, 8, 3), np.uint8))
            report.exif_geotag(sdir, {"fx": 724.7, "width": 1920, "height": 1200}, {},
                               rows=[row("calibration/pre_F01_01.tif", "16.8352023", "81.5349609")])
            report.exif_geotag(sdir, {}, {}, rows=[row("calibration/pre_F01_02.tif", "0.0", "0.0")])
            lat, lon = self.gps(sdir / "calibration" / "pre_F01_01.tif")
            self.assertAlmostEqual(lat, 16.8352023, places=6)
            self.assertAlmostEqual(lon, 81.5349609, places=6)
            self.assertEqual(self.gps(sdir / "calibration" / "pre_F01_02.tif"), [])


if __name__ == "__main__":
    unittest.main()
