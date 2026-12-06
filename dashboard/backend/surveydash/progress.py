"""Coverage tracking: which parts of which passes have actually been photographed.

Each pass keeps one number, `done_to`: metres from its entry point that are covered. Coverage only
grows while the drone flies the camera-on leg of that pass continuously in AUTO, with fresh
telemetry. A pilot takeover, a telemetry gap or re-entering AUTO ahead of the covered part all
stop it from growing. The rule is deliberately conservative: an uncertain stretch is flown again
rather than left as a hole in the orthomosaic.

A resumed pass starts `backoff` metres before `done_to`, so the first new photo overlaps the last
old one even if the drone was a little past its last trigger point when it left the pass.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from .mission import NAV_RETURN_TO_LAUNCH, NAV_TAKEOFF, NAV_WAYPOINT
from .models import LatLonT, Plan, Sortie, Work
from .planner import progress_on_pass

DONE_EPS_M = 1.0
STALE_S = 3.0


def remaining_work(plan: Plan, done_to: dict[int, float], backoff_m: float) -> list[Work]:
    out = []
    for p in plan.passes:
        d = done_to.get(p.id, 0.0)
        if d >= p.length_m - DONE_EPS_M:
            continue
        start = max(0.0, d - backoff_m) if d > 0 else 0.0
        out.append(Work(pass_id=p.id, from_m=round(start, 2), to_m=p.length_m))
    return out


def passes_done(plan: Plan, done_to: dict[int, float]) -> int:
    return sum(1 for p in plan.passes if done_to.get(p.id, 0.0) >= p.length_m - DONE_EPS_M)


@dataclass
class Update:
    pass_id: int
    done_to: float
    completed: bool


class SortieTracker:
    """Follows one uploaded sortie while it flies. Feed it events and position samples in order."""

    def __init__(self, sortie: Sortie, plan: Plan, tolerance_m: float):
        self.sortie, self.plan = sortie, plan
        self.passes = {p.id: p for p in plan.passes}
        self.tol = tolerance_m
        self.exit_seq: dict[int, int] = {}     # exit waypoint seq -> work index
        self.work_of_seq: dict[int, int] = {}
        self.nav_seqs = [it.seq for it in sortie.mission[1:]
                         if it.command in (NAV_WAYPOINT, NAV_TAKEOFF, NAV_RETURN_TO_LAUNCH)]
        self.inferred_seq = -1                 # nav item the autopilot moved to after the last ITEM_REACHED
        for it in sortie.mission:
            if it.work is not None:
                self.work_of_seq[it.seq] = it.work
                if it.role == "exit":
                    self.exit_seq[it.seq] = it.work
        self.leg: Optional[int] = None
        self.continuous = False
        self.last_t: Optional[float] = None

    def current_work(self, seq: int) -> Optional[int]:
        return self.work_of_seq.get(seq)

    def on_sample(self, t: float, armed: bool, mode: str, seq: int, pos: Optional[LatLonT],
                  done_to: dict[int, float]) -> list[Update]:
        gap = self.last_t is not None and t - self.last_t > STALE_S
        self.last_t = t
        # MISSION_CURRENT arrives at 2 Hz; ITEM_REACHED tells us sooner that the next leg has begun
        seq = max(seq, self.inferred_seq)
        w_idx = self.exit_seq.get(seq)
        if not armed or mode != "AUTO" or pos is None or w_idx is None:
            self.leg, self.continuous = None, False
            return []
        work = self.sortie.work[w_idx]
        p = self.passes[work.pass_id]
        s = progress_on_pass(p, pos)
        frontier = max(done_to.get(p.id, 0.0), 0.0)
        if self.leg != w_idx or gap or not self.continuous:
            # (re)joining the camera-on leg: only continuous if we are not ahead of what is covered
            self.leg = w_idx
            self.continuous = s <= max(frontier, work.from_m) + self.tol and work.from_m <= frontier + self.tol
        if not self.continuous:
            return []
        new = min(max(s, frontier), work.to_m)
        if new > frontier + 0.05:
            done_to[p.id] = round(new, 2)
            return [Update(p.id, done_to[p.id], done_to[p.id] >= p.length_m - DONE_EPS_M)]
        return []

    def on_item_reached(self, seq: int, done_to: dict[int, float]) -> list[Update]:
        self.inferred_seq = next((s for s in self.nav_seqs if s > seq), self.inferred_seq)
        w_idx = self.exit_seq.get(seq)
        if w_idx is None or w_idx != self.leg or not self.continuous:
            return []
        work = self.sortie.work[w_idx]
        p = self.passes[work.pass_id]
        if done_to.get(p.id, 0.0) >= work.to_m:
            return []
        done_to[p.id] = round(work.to_m, 2)
        self.leg, self.continuous = None, False
        return [Update(p.id, done_to[p.id], done_to[p.id] >= p.length_m - DONE_EPS_M)]

    def interrupt(self) -> None:
        """Link lost, reboot or disarm: coverage must be re-established from the next sample."""
        self.leg, self.continuous, self.last_t, self.inferred_seq = None, False, None, -1


def sortie_result(sortie: Sortie, plan: Plan, done_to: dict[int, float]) -> str:
    """complete: every piece fully covered; partial: some coverage; none: nothing new."""
    passes = {p.id: p for p in plan.passes}
    covered = [min(done_to.get(w.pass_id, 0.0), w.to_m) - w.from_m for w in sortie.work]
    full = all(done_to.get(w.pass_id, 0.0) >= min(w.to_m, passes[w.pass_id].length_m) - DONE_EPS_M
               for w in sortie.work)
    if full:
        return "complete"
    return "partial" if any(c > DONE_EPS_M for c in covered) else "none"
