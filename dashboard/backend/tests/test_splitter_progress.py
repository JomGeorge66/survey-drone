"""Sortie splitting, coverage tracking and resume points."""
import unittest

import helpers  # noqa: F401
from helpers import HOME, TEN_ACRES, ZED_X, params, rectangle

from surveydash.mission import build_sortie
from surveydash.models import Sortie, Work
from surveydash.planner import plan_survey, point_on_pass
from surveydash.progress import SortieTracker, passes_done, remaining_work, sortie_result
from surveydash.splitter import Estimator, FlightModel, SplitError, _greedy, split

PARAMS = params()
PLAN = plan_survey(TEN_ACRES, PARAMS, ZED_X, home=HOME)
FULL = [Work(pass_id=p.id, from_m=0, to_m=p.length_m) for p in PLAN.passes]
FM = FlightModel()


def covered_lengths(sorties):
    out = {}
    for s in sorties:
        for w in s.work:
            out[w.pass_id] = out.get(w.pass_id, 0.0) + (w.to_m - w.from_m)
    return out


class SplitTest(unittest.TestCase):
    def test_one_sortie_when_the_pack_is_big(self):
        r = split(PLAN, PARAMS, FULL, HOME, 3600, 3600, FM)
        self.assertEqual(len(r.sorties), 1)
        self.assertFalse(r.first_pack_insufficient)

    def test_every_sortie_fits_and_work_is_covered_exactly_once(self):
        est = Estimator(PLAN, PARAMS, HOME, FM)
        total = est.sortie_s(FULL)
        budget = total / 2.6
        r = split(PLAN, PARAMS, FULL, HOME, budget, budget, FM)
        self.assertGreaterEqual(len(r.sorties), 3)      # every sortie also pays for takeoff, transit and landing
        for s in r.sorties:
            self.assertLessEqual(s.est_s, budget + 0.01)
            self.assertAlmostEqual(s.est_s, est.sortie_s(s.work), delta=0.2)
        lengths = covered_lengths(r.sorties)
        for p in PLAN.passes:
            self.assertAlmostEqual(lengths[p.id], p.length_m, delta=0.05)
        order = [w.pass_id for s in r.sorties for w in s.work]
        self.assertEqual(order, sorted(order))

    def test_balanced_not_a_stub(self):
        est = Estimator(PLAN, PARAMS, HOME, FM)
        budget = est.sortie_s(FULL) / 2.1      # greedy leaves a short last sortie
        greedy = _greedy(est, FULL, lambda i: budget, 20.0)
        g_times = [est.sortie_s(ws) for ws in greedy]
        self.assertLess(min(g_times), 0.6 * max(g_times), "premise: the greedy split ends in a stub")
        r = split(PLAN, PARAMS, FULL, HOME, budget, budget, FM)
        times = [s.est_s for s in r.sorties]
        self.assertEqual(len(times), len(greedy))      # rebalancing never adds a sortie
        self.assertGreater(min(times), 0.6 * max(times))

    def test_low_first_pack_gets_a_short_first_sortie(self):
        est = Estimator(PLAN, PARAMS, HOME, FM)
        full = est.sortie_s(FULL) / 2.5
        r = split(PLAN, PARAMS, FULL, HOME, full * 0.75, full, FM)
        self.assertFalse(r.first_pack_insufficient)
        self.assertLessEqual(r.sorties[0].est_s, full * 0.75 + 0.01)
        self.assertEqual(r.sorties[0].budget_s, round(full * 0.75, 1))

    def test_flat_pack_flagged(self):
        r = split(PLAN, PARAMS, FULL, HOME, 30, 1200, FM)
        self.assertTrue(r.first_pack_insufficient)
        self.assertEqual(r.sorties[0].budget_s, 1200)

    def test_long_pass_is_cut_between_sorties(self):
        # home in the middle of a 1.5 km lane: flying the whole lane needs ~11 min, each half ~6.5
        field = rectangle(w=1500, h=20, east=-750, north=-10)
        p = params(heading_deg=90)
        plan = plan_survey(field, p, ZED_X, home=HOME)
        work = [Work(pass_id=q.id, from_m=0, to_m=q.length_m) for q in plan.passes]
        r = split(plan, p, work, HOME, 450, 450, FM)
        self.assertTrue(all(s.est_s <= 450 for s in r.sorties))
        self.assertGreater(len(r.sorties), 1)
        pieces = [w for s in r.sorties for w in s.work]
        self.assertEqual(pieces[0].from_m, 0)
        for a, b in zip(pieces, pieces[1:]):
            if a.pass_id == b.pass_id:
                self.assertAlmostEqual(a.to_m, b.from_m, delta=0.01)   # chunks join without gaps

    def test_impossible_budget(self):
        with self.assertRaises(SplitError):
            split(PLAN, PARAMS, FULL, HOME, 50, 50, FM)

    def test_nothing_to_do(self):
        r = split(PLAN, PARAMS, [], HOME, 100, 100, FM)
        self.assertEqual(r.sorties, [])


def make_sortie(work):
    items = build_sortie(PLAN, PARAMS, work, HOME, 10.0)
    return Sortie(n=1, status="flying", work=work, est_s=0, budget_s=0, mission=items, digest="x",
                  uploaded_at="now")


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.p0 = PLAN.passes[0]
        self.work = [Work(pass_id=0, from_m=0, to_m=self.p0.length_m),
                     Work(pass_id=1, from_m=0, to_m=PLAN.passes[1].length_m)]
        self.sortie = make_sortie(self.work)
        self.seq = {(it.role, it.work): it.seq for it in self.sortie.mission}
        self.tr = SortieTracker(self.sortie, PLAN, tolerance_m=PLAN.trigger_m)
        self.done = {}
        self.t = 0.0

    def fly(self, start, end, seq, mode="AUTO", step=1.25, pass_=None):
        p = pass_ or self.p0
        d = start
        ups = []
        while d <= end + 1e-9:
            self.t += 0.25
            ups += self.tr.on_sample(self.t, True, mode, seq, point_on_pass(p, d), self.done)
            d += step
        return ups

    def test_full_pass_in_auto(self):
        exit_seq = self.seq[("exit", 0)]
        self.fly(0, 100, exit_seq)
        self.assertAlmostEqual(self.done[0], 100, delta=1.3)
        ups = self.tr.on_item_reached(exit_seq, self.done)
        self.assertTrue(ups and ups[0].completed)
        self.assertEqual(self.done[0], self.p0.length_m)

    def test_no_coverage_outside_the_camera_leg(self):
        self.fly(-10, 0, self.seq[("entry", 0)])
        self.assertEqual(self.done, {})

    def test_pilot_takeover_and_return_behind_the_frontier(self):
        exit_seq = self.seq[("exit", 0)]
        self.fly(0, 80, exit_seq)
        self.fly(81, 90, exit_seq, mode="LOITER")              # pilot nudges forward in Loiter
        self.assertAlmostEqual(self.done[0], 80, delta=1.3)
        self.fly(82, 120, exit_seq)                             # back in AUTO 2 m ahead: within tolerance
        self.assertAlmostEqual(self.done[0], 120, delta=1.3)

    def test_rejoining_far_ahead_is_not_counted(self):
        exit_seq = self.seq[("exit", 0)]
        self.fly(0, 60, exit_seq)
        self.fly(61, 100, exit_seq, mode="LOITER")
        self.fly(100, 150, exit_seq)                             # 40 m gap: photos missing there
        self.assertAlmostEqual(self.done[0], 60, delta=1.3)
        self.assertEqual(self.tr.on_item_reached(exit_seq, self.done), [])
        self.assertAlmostEqual(self.done[0], 60, delta=1.3)

    def test_telemetry_gap_breaks_continuity(self):
        exit_seq = self.seq[("exit", 0)]
        self.fly(0, 50, exit_seq)
        self.t += 10.0                                           # 10 s with no telemetry
        self.fly(100, 150, exit_seq)
        self.assertAlmostEqual(self.done[0], 50, delta=1.3)

    def test_resume_point_backs_off(self):
        exit_seq = self.seq[("exit", 0)]
        self.fly(0, 90, exit_seq)
        rem = remaining_work(PLAN, self.done, backoff_m=2 * PLAN.trigger_m)
        self.assertEqual(rem[0].pass_id, 0)
        self.assertAlmostEqual(rem[0].from_m, self.done[0] - 2 * PLAN.trigger_m, delta=0.01)
        self.assertEqual(len(rem), len(PLAN.passes))
        # a resumed piece is tracked from behind the frontier, and continues it
        sortie = make_sortie(rem[:1])
        tr = SortieTracker(sortie, PLAN, tolerance_m=PLAN.trigger_m)
        seq = next(it.seq for it in sortie.mission if it.role == "exit")
        d, t = rem[0].from_m, 100.0
        while d < 150:
            t += 0.25
            tr.on_sample(t, True, "AUTO", seq, point_on_pass(self.p0, d), self.done)
            d += 1.25
        self.assertGreater(self.done[0], 145)

    def test_results(self):
        self.assertEqual(sortie_result(self.sortie, PLAN, {}), "none")
        self.assertEqual(sortie_result(self.sortie, PLAN, {0: 50.0}), "partial")
        full = {0: self.p0.length_m, 1: PLAN.passes[1].length_m}
        self.assertEqual(sortie_result(self.sortie, PLAN, full), "complete")
        self.assertEqual(passes_done(PLAN, full), 2)

    def test_disarmed_samples_ignored(self):
        exit_seq = self.seq[("exit", 0)]
        self.t += 0.25
        self.assertEqual(self.tr.on_sample(self.t, False, "AUTO", exit_seq, point_on_pass(self.p0, 10), self.done), [])


class FlightModelTest(unittest.TestCase):
    """Sortie time from the drone's own parameters (config `vehicle`, docs/drone-params.md)."""

    def test_leg_physics(self):
        fm = FlightModel(accel_ms2=1.5, jerk_ms3=1.0)
        self.assertEqual(fm.leg_s(0, 5), 0.0)
        # long leg: two S-curve ramps (v/a + a/j = 4.83 s each, 12.1 m each) plus cruise
        self.assertAlmostEqual(fm.leg_s(250, 5), 2 * (5 / 1.5 + 1.5) + (250 - 5 * (5 / 1.5 + 1.5)) / 5, places=6)
        # never faster than cruising the whole way, and monotonic in distance
        for d in (1, 5, 13, 24, 25, 100):
            self.assertGreater(fm.leg_s(d, 5), d / 5)
            self.assertGreater(fm.leg_s(d + 1, 5), fm.leg_s(d, 5))
        # gentler acceleration (this drone: WPNAV_ACCEL 150) takes longer than SITL's default 250
        self.assertGreater(fm.leg_s(100, 5), FlightModel(accel_ms2=2.5).leg_s(100, 5))

    def test_overhead_from_drone_parameters(self):
        fm = FlightModel()      # defaults are the drone's: climb 1.5, descent 1.0, land 0.5 below 10 m
        expect = 10 + 2.5 + 30 / 1.5 + 180 / 60 + 1.0 + (30 - 10) / 1.0 + 10 / 0.5
        self.assertAlmostEqual(fm.overhead_s(30), expect)
        # below RTL_ALT (10 m) RTL first climbs to it, so an 8 m survey costs the same as a 10 m one
        self.assertAlmostEqual(fm.overhead_s(8), fm.overhead_s(10))
        self.assertLess(fm.overhead_s(10), fm.overhead_s(12))

    def test_matches_sitl_with_the_drones_parameters(self):
        """11 Nov: SITL 4.7.2 with ardupilot/params/sitl_drone_motion.parm flew these sorties
        (first N passes of a w x h field 20 m east / 40 m north of home), arm to disarm. The harness
        armed and switched to AUTO at once, so ground time was ~4 s, not the field's 10."""
        import dataclasses
        fm = dataclasses.replace(FlightModel(), ground_s=4.0)
        for speed, alt, n, w, h, sitl_s in [(3, 20, 2, 150, 100, 209.3), (5, 30, 3, 230, 176, 325.4),
                                            (7, 40, 4, 300, 200, 359.9)]:
            with self.subTest(speed=speed, alt=alt):
                p = params(speed_ms=speed, alt_m=alt)
                plan = plan_survey(rectangle(w=w, h=h), p, ZED_X, home=HOME)
                work = [Work(pass_id=q.id, from_m=0.0, to_m=q.length_m) for q in plan.passes[:n]]
                est = Estimator(plan, p, HOME, fm).sortie_s(work)
                self.assertLess(abs(est - sitl_s) / sitl_s, 0.04, f"estimate {est:.1f} s vs SITL {sitl_s} s")
                self.assertGreater(est, sitl_s * 0.99, "should not be optimistic")

    def test_old_energy_keys_are_refused(self):
        from surveydash import config
        cfg = config.load(None)
        cfg["energy"]["turn_s"] = 6
        with self.assertRaisesRegex(ValueError, "moved to the 'vehicle' section"):
            config.validate(cfg)


if __name__ == "__main__":
    unittest.main()
