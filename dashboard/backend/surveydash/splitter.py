"""Sortie splitter: remaining work -> battery-sized sorties.

Every sortie is a complete AUTO mission: takeoff at home, fly to the first pass, fly passes, RTL and
land. Its time is estimated from distances and the drone's own speeds and accelerations
(FlightModel, config `vehicle`), and it must fit in the
pack's usable time (resting charge minus the reserve). Sortie 1 uses the pack on the drone now;
later sorties assume a full pack and are re-split for real when that pack is measured.

The split prefers ending sorties on pass boundaries. A pass is only cut mid-way when it alone does
not fit a sortie. After the greedy split the sorties are rebalanced so the last one is not a stub.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from . import geo
from .models import LatLonT, Plan, SurveyParams, Work

BALANCE_ITERATIONS = 30


@dataclass(frozen=True)
class FlightModel:
    """How the drone flies a sortie, from its own parameters (config `vehicle`; docs/drone-params.md).

    Checked in SITL with the drone's motion parameters (ardupilot/params/sitl_drone_motion.parm,
    11 Nov): ArduCopter flies each straight leg with jerk-limited acceleration, climbs and descends at
    the set rates, and slows to ~2-3 m/s at the turns between passes without stopping. Timing every
    leg as start-from-rest/stop-at-the-end is a few seconds per pass conservative.
    """
    climb_ms: float = 1.5        # WPNAV_SPEED_UP (4.7+: WP_SPD_UP): AUTO takeoff climb rate
    descent_ms: float = 1.0      # LAND_SPEED_HIGH, or WPNAV_SPEED_DN when that is 0: down to LAND_ALT_LOW
    land_ms: float = 0.5         # LAND_SPEED below LAND_ALT_LOW
    land_alt_low_m: float = 10.0  # LAND_ALT_LOW
    rtl_speed_ms: float = 4.5    # RTL_SPEED (0 = WPNAV_SPEED)
    rtl_alt_m: float = 10.0      # RTL_ALT: RTL climbs to this first if the survey is lower
    rtl_loit_s: float = 1.0      # RTL_LOIT_TIME
    accel_ms2: float = 1.5       # WPNAV_ACCEL
    jerk_ms3: float = 1.0        # WPNAV_JERK
    yaw_rate_dps: float = 60.0   # ATC_SLEW_YAW: turning to face home before the RTL leg
    takeoff_s: float = 2.5       # TKOFF_SLEW_TIME + MOT_SPOOL_TIME: throttle ramp before it climbs
    ground_s: float = 10.0       # armed on the ground: pilot switching Loiter -> AUTO, landing detection

    def leg_s(self, d: float, v: float) -> float:
        """Time for a straight leg of `d` metres from rest to rest, cruising at `v` (S-curve:
        acceleration limited to accel_ms2, its rate of change to jerk_ms3)."""
        if d <= 0 or v <= 0:
            return 0.0
        a, j = self.accel_ms2, self.jerk_ms3

        def ramp(vp: float) -> tuple[float, float]:     # (time, distance) to reach vp from rest
            t = vp / a + a / j if vp >= a * a / j else 2.0 * (vp / j) ** 0.5
            return t, vp * t / 2.0

        t_acc, d_acc = ramp(v)
        if 2 * d_acc <= d:
            return 2 * t_acc + (d - 2 * d_acc) / v
        lo, hi = 0.0, v                                 # too short to reach v: find the peak speed
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if 2 * ramp(mid)[1] < d else (lo, mid)
        return 2 * ramp(lo)[0]

    def overhead_s(self, alt_m: float) -> float:
        """Everything except the horizontal legs: ground time, takeoff, RTL turn and loiter, descent."""
        rtl_alt = max(alt_m, self.rtl_alt_m)
        descent = (max(0.0, rtl_alt - self.land_alt_low_m) / self.descent_ms
                   + min(rtl_alt, self.land_alt_low_m) / self.land_ms)
        return (self.ground_s + self.takeoff_s + alt_m / self.climb_ms + (rtl_alt - alt_m) / self.climb_ms
                + 180.0 / self.yaw_rate_dps + self.rtl_loit_s + descent)

    @classmethod
    def from_config(cls, v: dict) -> "FlightModel":
        return cls(**{k: float(v[k]) for k in cls.__dataclass_fields__ if k in v})


class SplitError(ValueError):
    pass


@dataclass
class SortiePlan:
    work: list[Work]
    est_s: float
    budget_s: float
    dist_m: float = 0.0
    passes: list[int] = field(default_factory=list)


@dataclass
class SplitResult:
    sorties: list[SortiePlan]
    first_pack_insufficient: bool


class Estimator:
    def __init__(self, plan: Plan, params: SurveyParams, home: LatLonT, fm: FlightModel):
        self.params, self.fm = params, fm
        self.frame = geo.LocalFrame(plan.origin)
        self.home = self.frame.to_xy(home)
        self.passes = {p.id: (self.frame.to_xy(p.a), self.frame.to_xy(p.b)) for p in plan.passes}
        self.overhead_s = fm.overhead_s(params.alt_m)
        self.v = params.speed_ms

    def ends(self, w: Work) -> tuple[geo.XY, geo.XY]:
        a, b = self.passes[w.pass_id]
        return geo.along(a, b, w.from_m - self.params.lead_in_m), geo.along(a, b, w.to_m + self.params.overshoot_m)

    def work_s(self, w: Work) -> float:
        """Lead-in, the pass and the overshoot are one straight leg."""
        return self.fm.leg_s(self.work_m(w), self.v)

    def transit_s(self, d: float) -> float:
        """From home to the first pass, or from one pass to the next."""
        return self.fm.leg_s(d, self.v)

    def work_m(self, w: Work) -> float:
        return self.params.lead_in_m + (w.to_m - w.from_m) + self.params.overshoot_m

    def return_s(self, end: geo.XY) -> float:
        return self.fm.leg_s(geo.dist(end, self.home), self.fm.rtl_speed_ms)

    def sortie_s(self, works: Sequence[Work]) -> float:
        if not works:
            return 0.0
        t = self.overhead_s
        pos = self.home
        for w in works:
            s, e = self.ends(w)
            t += self.transit_s(geo.dist(pos, s)) + self.work_s(w)
            pos = e
        return t + self.return_s(pos)

    def sortie_m(self, works: Sequence[Work]) -> float:
        d, pos = 0.0, self.home
        for w in works:
            s, e = self.ends(w)
            d += geo.dist(pos, s) + self.work_m(w)
            pos = e
        return d + geo.dist(pos, self.home)


def _max_chunk(est: Estimator, w: Work, budget: float) -> float:
    """Longest piece of `w` (from its start) that fits one sortie on its own."""
    lo, hi = 0.0, w.to_m - w.from_m
    for _ in range(40):
        mid = (lo + hi) / 2
        if est.sortie_s([Work(pass_id=w.pass_id, from_m=w.from_m, to_m=w.from_m + mid)]) <= budget:
            lo = mid
        else:
            hi = mid
    return lo


def _greedy(est: Estimator, work: Sequence[Work], budgets, min_chunk_m: float) -> list[list[Work]]:
    sorties: list[list[Work]] = []
    queue = list(work)
    cur: list[Work] = []
    body = 0.0          # sortie time so far without the return leg
    end = est.home
    while queue:
        w = queue[0]
        budget = budgets(len(sorties))
        s, e = est.ends(w)
        base = est.overhead_s if not cur else body
        start_from = est.home if not cur else end
        candidate = base + est.transit_s(geo.dist(start_from, s)) + est.work_s(w)
        if candidate + est.return_s(e) <= budget:
            cur.append(w)
            body, end = candidate, e
            queue.pop(0)
            continue
        if cur:
            sorties.append(cur)
            cur, body, end = [], 0.0, est.home
            continue
        length = _max_chunk(est, w, budget)
        if length < min(min_chunk_m, w.to_m - w.from_m):
            raise SplitError(f"a {budget / 60:.1f} min sortie cannot fit even {min_chunk_m:.0f} m of pass {w.pass_id + 1}")
        cut = w.from_m + length
        sorties.append([Work(pass_id=w.pass_id, from_m=w.from_m, to_m=round(cut, 2))])
        queue[0] = Work(pass_id=w.pass_id, from_m=round(cut, 2), to_m=w.to_m)
        if queue[0].to_m - queue[0].from_m < 0.5:
            queue.pop(0)
    if cur:
        sorties.append(cur)
    return sorties


def split(plan: Plan, params: SurveyParams, work: Sequence[Work], home: Optional[LatLonT],
          first_budget_s: float, full_budget_s: float, fm: FlightModel = FlightModel(),
          min_chunk_m: Optional[float] = None) -> SplitResult:
    if not work:
        return SplitResult([], False)
    home = home or plan.origin
    est = Estimator(plan, params, home, fm)
    min_chunk = min_chunk_m if min_chunk_m is not None else max(3 * plan.trigger_m, 20.0)

    first_insufficient = False
    try:
        _greedy(est, work[:1], lambda i: first_budget_s, min_chunk)
    except SplitError:
        first_insufficient = True
    first = full_budget_s if first_insufficient else first_budget_s

    def budgets_for(cap: float):
        return lambda i: min(first if i == 0 else full_budget_s, cap)

    try:
        base = _greedy(est, work, budgets_for(float("inf")), min_chunk)
    except SplitError as e:
        raise SplitError(f"Even a full pack is too small: {e}. Check energy.full_pack_minutes.") from None

    # Rebalance: the smallest common cap that still needs no more sorties than the greedy split.
    lo, hi = 0.0, max(first, full_budget_s)
    best = base
    for _ in range(BALANCE_ITERATIONS):
        mid = (lo + hi) / 2
        try:
            trial = _greedy(est, work, budgets_for(mid), min_chunk)
        except SplitError:
            lo = mid
            continue
        if len(trial) <= len(base):
            hi, best = mid, trial
        else:
            lo = mid

    out = []
    for i, ws in enumerate(best):
        out.append(SortiePlan(work=ws, est_s=round(est.sortie_s(ws), 1),
                              budget_s=round(first if i == 0 else full_budget_s, 1),
                              dist_m=round(est.sortie_m(ws), 1), passes=[w.pass_id for w in ws]))
    return SplitResult(out, first_insufficient)
