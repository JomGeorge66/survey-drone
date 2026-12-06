"""Camera geometry and grid planning.  Run from dashboard/backend: python -m unittest discover -s tests"""
import dataclasses
import math
import unittest

import helpers  # noqa: F401  (sets sys.path)
from helpers import FRAME, HOME, TEN_ACRES, ZED_X, ZED_X_TURNED, ZED_X_WIDE, field_xy, params, rectangle

from surveydash import geo
from surveydash.optics import Camera, footprint, usable_px, yaw_offset_deg
from surveydash.planner import PlanError, clean_boundary, plan_survey, point_on_pass, progress_on_pass


class FootprintTest(unittest.TestCase):
    def test_matches_mission_planner_reference(self):
        # docs/reference.md: 30 m -> 2.3 cm/px, 43 x 27 m, lanes 13 m, trigger 5.4 m
        fp = footprint(ZED_X, 30, 80, 70)
        self.assertAlmostEqual(fp.gsd_cm, 2.25, places=2)
        self.assertAlmostEqual(fp.across_m, 43.2, places=1)
        self.assertAlmostEqual(fp.along_m, 27.0, places=1)
        self.assertEqual(round(fp.spacing_m), 13)
        self.assertAlmostEqual(fp.trigger_m, 5.4, places=2)
        # 40 m -> 3.0 cm/px, 58 x 36 m, lanes 17 m, trigger 7.2 m
        fp = footprint(ZED_X, 40, 80, 70)
        self.assertAlmostEqual(fp.gsd_cm, 3.0, places=2)
        self.assertEqual(round(fp.spacing_m), 17)
        self.assertAlmostEqual(fp.trigger_m, 7.2, places=2)

    def test_camera_rotated_swaps_axes(self):
        fp = footprint(ZED_X, 30, 80, 70, camera_top_forward=False)
        self.assertAlmostEqual(fp.across_m, 27.0, places=1)
        self.assertAlmostEqual(fp.trigger_m, 43.2 * 0.2, places=2)

    def test_rejects_nonsense(self):
        with self.assertRaises(ValueError):
            footprint(ZED_X, 0, 80, 70)


class BlockedFootprintTest(unittest.TestCase):
    """The drone's own skid in the image: masked in the photos and left out of the overlaps."""

    def test_skid_on_one_side_keeps_the_clear_middle_across(self):
        # skid at x 150-470 of 1920: 490 px clear left of the centre, so 2 x 490 = 980 px across
        self.assertEqual(usable_px(ZED_X_WIDE), (980.0, 1200.0))
        fp = footprint(ZED_X_WIDE, 30, 80, 70)
        self.assertAlmostEqual(fp.gsd_cm, 4.15, places=2)
        whole_w = 5.76 / 2.17 * 30                                  # 79.6 m
        self.assertAlmostEqual(fp.across_m, whole_w * 980 / 1920, places=2)      # 40.6 m
        self.assertAlmostEqual(fp.spacing_m, 12.19, places=2)
        self.assertAlmostEqual(fp.along_m, 3.6 / 2.17 * 30, places=2)              # 49.8 m: skid runs along
        self.assertAlmostEqual(fp.trigger_m, 9.95, places=2)

    def test_rotated_camera_loses_trigger_distance_instead(self):
        # camera top sideways: lanes run along the image's x axis, the skid band shortens it to 1450 px
        self.assertEqual(usable_px(ZED_X_WIDE, camera_top_forward=False), (1200.0, 1450.0))
        fp = footprint(ZED_X_WIDE, 30, 80, 70, camera_top_forward=False)
        self.assertAlmostEqual(fp.across_m, 3.6 / 2.17 * 30, places=2)
        self.assertAlmostEqual(fp.along_m, 5.76 / 2.17 * 30 * 1450 / 1920, places=2)

    def test_part_off_to_one_side_along_the_lanes_costs_only_trigger_distance(self):
        cam = Camera("c", 4.0, 5.76, 3.6, 1920, 1200, ((0, 0, 1920, 200),))       # top 200 rows
        self.assertEqual(usable_px(cam), (1920.0, 1000.0))

    def test_blocked_centre_is_refused(self):
        cam = Camera("c", 4.0, 5.76, 3.6, 1920, 1200, ((900, 500, 1000, 700),))
        with self.assertRaisesRegex(ValueError, "centre"):
            usable_px(cam)

    def test_lanes_follow_the_usable_width(self):
        plan = plan_survey(rectangle(w=200, h=120), params(heading_deg=90), ZED_X_WIDE)
        self.assertEqual(len(plan.passes), math.ceil(120 / 12.19))
        self.assertAlmostEqual(plan.trigger_m, 9.95, places=2)


class TurnedCameraTest(unittest.TestCase):
    """The camera turned 90 degrees on its mount: the skid lies along the image's bottom edge, and the
    drone flies every pass turned 90 degrees so the image's top edge still faces the way it flies."""

    def test_heading_offset(self):
        self.assertEqual(yaw_offset_deg(ZED_X_WIDE), 0.0)                    # faces the way it flies
        self.assertEqual(yaw_offset_deg(ZED_X_TURNED), -90.0)                 # nose left, its right side leads
        self.assertEqual(yaw_offset_deg(dataclasses.replace(ZED_X_TURNED, mount_yaw_deg=-90.0)), 90.0)
        self.assertEqual(yaw_offset_deg(dataclasses.replace(ZED_X_TURNED, mount_yaw_deg=270.0)), 90.0)
        # image top across the lanes: the turned camera flies nose first, the forward one sideways
        self.assertEqual(yaw_offset_deg(ZED_X_TURNED, camera_top_forward=False), 0.0)
        self.assertEqual(yaw_offset_deg(ZED_X_WIDE, camera_top_forward=False), 90.0)

    def test_skid_along_the_bottom_costs_only_trigger_distance(self):
        self.assertEqual(usable_px(ZED_X_TURNED), (1920.0, 1090.0))
        fp = footprint(ZED_X_TURNED, 30, 80, 70)
        self.assertAlmostEqual(fp.spacing_m, 23.89, places=2)                            # 12.19 with the skid across
        self.assertAlmostEqual(fp.trigger_m, 3.6 / 2.17 * 30 * 1090 / 1200 * 0.2, places=2)  # 9.05 (9.95)

    def test_fewer_passes_and_photos(self):
        field = rectangle(w=200, h=120)
        now = plan_survey(field, params(heading_deg=90), ZED_X_WIDE)
        turned = plan_survey(field, params(heading_deg=90), ZED_X_TURNED)
        self.assertEqual((len(now.passes), len(turned.passes)), (10, 6))
        self.assertLess(turned.images_est, now.images_est)
        self.assertEqual((now.yaw_offset_deg, turned.yaw_offset_deg), (0.0, -90.0))
        self.assertEqual((now.camera, turned.camera), ("ZED X 2.2 mm", "zedx-2.2mm-turned"))


def xy(p):
    return FRAME.to_xy(p)


class GridTest(unittest.TestCase):
    def test_rectangle_lanes_cover_the_field(self):
        plan = plan_survey(rectangle(w=200, h=120), params(heading_deg=90), ZED_X)
        # lanes run east-west, spaced 12.96 m, centred: ceil(120 / 12.96) = 10 lanes
        self.assertEqual(len(plan.passes), 10)
        ys = sorted(xy(p.a)[1] for p in plan.passes)
        gaps = [b - a for a, b in zip(ys, ys[1:])]
        for g in gaps:
            self.assertAlmostEqual(g, 12.96, delta=0.05)
        # outer lanes sit no more than half a spacing inside the edges (footprint covers the rest)
        self.assertLessEqual(ys[0] - 40.0, 12.96 / 2 + 0.05)
        self.assertLessEqual(160.0 - ys[-1], 12.96 / 2 + 0.05)
        for p in plan.passes:
            self.assertAlmostEqual(p.length_m, 200.0, delta=0.1)
        self.assertEqual(plan.images_est, sum(int(p.length_m // plan.trigger_m) + 1 for p in plan.passes))

    def test_boustrophedon_alternates_direction(self):
        plan = plan_survey(rectangle(), params(heading_deg=90), ZED_X)
        bearings = [p.bearing_deg for p in plan.passes]
        for a, b in zip(bearings, bearings[1:]):
            self.assertAlmostEqual(abs(a - b), 180.0, delta=0.5)
        # consecutive passes start where the previous one ended (same end of the field)
        for p, q in zip(plan.passes, plan.passes[1:]):
            self.assertLess(geo.dist(xy(p.b), xy(q.a)), 15.0)

    def test_auto_heading_follows_long_side(self):
        field = rectangle(w=300, h=80, angle_deg=30)
        plan = plan_survey(field, params(), ZED_X)
        self.assertTrue(plan.auto_heading)
        # long side runs at compass bearing 90 - 30 = 60 deg
        self.assertAlmostEqual(plan.heading_deg, 60.0, delta=0.5)
        self.assertEqual(len(plan.passes), math.ceil(80 / 12.96))

    def test_concave_field_is_clipped_not_boxed(self):
        # U shape: two arms with a 60 m notch between them; lanes crossing the notch split in two
        u = field_xy([(0, 0), (200, 0), (200, 150), (140, 150), (140, 60), (60, 60), (60, 150), (0, 150)])
        plan = plan_survey(u, params(heading_deg=90), ZED_X)
        poly = [xy(p) for p in u]
        notch = [xy(p) for p in field_xy([(60, 60), (140, 60), (140, 150), (60, 150)])]
        lanes = {}
        for p in plan.passes:
            lanes.setdefault(p.lane, []).append(p)
            mid = geo.lerp(xy(p.a), xy(p.b), 0.5)
            self.assertTrue(geo.point_in_polygon(mid, poly))
            self.assertFalse(geo.point_in_polygon(mid, notch))
        self.assertTrue(any(len(v) == 2 for v in lanes.values()))
        total = sum(p.length_m for p in plan.passes)
        self.assertLess(total, 200 * 150 / 12.96)   # less than a bounding-box grid would fly

    def test_starts_near_home(self):
        field = rectangle(w=200, h=120, east=20, north=40)
        far_corner = FRAME.to_ll((220, 160))
        plan = plan_survey(field, params(heading_deg=90), ZED_X, home=far_corner)
        self.assertLess(geo.dist(xy(plan.passes[0].a), xy(far_corner)), 30.0)
        plan2 = plan_survey(field, params(heading_deg=90), ZED_X, home=HOME)
        self.assertLess(geo.dist(xy(plan2.passes[0].a), (20, 40)), 30.0)

    def test_ten_acre_field(self):
        plan = plan_survey(TEN_ACRES, params(), ZED_X)
        self.assertAlmostEqual(plan.area_m2 / 4046.86, 10.0, delta=0.1)
        self.assertGreater(len(plan.passes), 10)

    def test_point_and_progress_on_pass(self):
        plan = plan_survey(rectangle(), params(heading_deg=90), ZED_X)
        p = plan.passes[0]
        self.assertAlmostEqual(progress_on_pass(p, point_on_pass(p, 73.0)), 73.0, delta=0.01)
        self.assertAlmostEqual(progress_on_pass(p, point_on_pass(p, -10.0)), -10.0, delta=0.01)


class BoundaryValidationTest(unittest.TestCase):
    def test_self_intersecting_rejected(self):
        bow = field_xy([(0, 0), (100, 100), (100, 0), (0, 100)])
        with self.assertRaisesRegex(PlanError, "crosses itself"):
            plan_survey(bow, params(), ZED_X)

    def test_too_small_and_too_big(self):
        with self.assertRaisesRegex(PlanError, "only"):
            plan_survey(field_xy([(0, 0), (10, 0), (10, 10)]), params(), ZED_X)
        with self.assertRaisesRegex(PlanError, "limit"):
            plan_survey(rectangle(w=1000, h=1000), params(), ZED_X, max_area_ha=50)

    def test_needs_three_corners_and_drops_duplicates(self):
        with self.assertRaisesRegex(PlanError, "at least 3"):
            plan_survey(field_xy([(0, 0), (100, 0)]), params(), ZED_X)
        pts = rectangle()
        cleaned = clean_boundary(pts + [pts[0]] + [pts[0]])
        self.assertEqual(len(cleaned), 4)

    def test_bad_coordinates(self):
        with self.assertRaisesRegex(PlanError, "latitude"):
            clean_boundary([(95.0, 81.0), (16.8, 81.5), (16.9, 81.6)])


if __name__ == "__main__":
    unittest.main()
