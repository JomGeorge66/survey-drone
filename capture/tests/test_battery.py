"""Unit tests for the resting-voltage battery % estimate.  Run: python3 -m unittest discover -s tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.geo import REST_CURVES, battery_rest_pct  # noqa: E402

LIION_POINTS = [(4.20, 100), (4.08, 90), (3.98, 80), (3.88, 70), (3.79, 60), (3.71, 50),
                (3.64, 40), (3.57, 30), (3.48, 20), (3.35, 10), (3.22, 5), (2.80, 0)]


class RestPctTest(unittest.TestCase):
    def test_default_is_liion(self):
        self.assertEqual(battery_rest_pct(6 * 3.71, 6), 50)
        self.assertEqual(battery_rest_pct(6 * 3.71, 6), battery_rest_pct(6 * 3.71, 6, "liion"))

    def test_liion_curve_points(self):
        self.assertEqual(REST_CURVES["liion"], LIION_POINTS)
        for v, pct in LIION_POINTS:
            with self.subTest(v=v):
                self.assertEqual(battery_rest_pct(6 * v, 6, "liion"), pct)

    def test_liion_interpolates(self):
        self.assertEqual(battery_rest_pct(6 * 3.835, 6), 65)    # midway 3.88/70 and 3.79/60
        self.assertEqual(battery_rest_pct(6 * 3.05, 6), 3)      # 3.22/5 .. 2.80/0 -> 2.98
        self.assertEqual(battery_rest_pct(3 * 3.93, 3), 75)     # cell count respected

    def test_clamps(self):
        for chem in REST_CURVES:
            with self.subTest(chem=chem):
                self.assertEqual(battery_rest_pct(6 * 4.35, 6, chem), 100)
                self.assertEqual(battery_rest_pct(6 * 2.50, 6, chem), 0)

    def test_monotonic(self):
        for chem in REST_CURVES:
            prev = -1
            for mv in range(2700, 4300, 5):
                pct = battery_rest_pct(6 * mv / 1000.0, 6, chem)
                self.assertGreaterEqual(pct, prev, f"{chem} at {mv} mV")
                prev = pct

    def test_curves_well_formed(self):
        for chem, curve in REST_CURVES.items():
            with self.subTest(chem=chem):
                self.assertEqual(curve[0][1], 100)
                self.assertEqual(curve[-1][1], 0)
                volts = [v for v, _ in curve]
                self.assertEqual(volts, sorted(volts, reverse=True))

    def test_liion_reads_higher_than_lipo_midrange(self):
        # 3.75 V/cell is ~25 % on a LiPo but ~55 % on this Li-ion pack.
        self.assertEqual(battery_rest_pct(6 * 3.75, 6, "lipo"), 25)
        self.assertEqual(battery_rest_pct(6 * 3.75, 6, "liion"), 55)

    def test_unknown_inputs(self):
        self.assertEqual(battery_rest_pct(0, 6), -1)
        self.assertEqual(battery_rest_pct(24.0, 0), -1)
        with self.assertRaises(ValueError):
            battery_rest_pct(24.0, 6, "nimh")


class ConfigChemistryTest(unittest.TestCase):
    def _load(self, text):
        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            f.write(text)
        try:
            return config.load(f.name)
        finally:
            os.unlink(f.name)

    def test_default_liion(self):
        self.assertEqual(config.DEFAULTS["battery"]["chemistry"], "liion")
        self.assertEqual(self._load("battery:\n  cells: 3\n")["battery"]["chemistry"], "liion")

    def test_select_lipo(self):
        cfg = self._load("battery:\n  chemistry: lipo\n")
        self.assertEqual(cfg["battery"]["chemistry"], "lipo")
        self.assertEqual(cfg["battery"]["cells"], 6)

    def test_bad_chemistry_rejected(self):
        with self.assertRaises(ValueError):
            self._load("battery:\n  chemistry: LiIon\n")


if __name__ == "__main__":
    unittest.main()
