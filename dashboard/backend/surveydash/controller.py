"""The controller: the one place that changes the job.

It runs on the asyncio event loop. The MAVLink thread and the capture poller only produce telemetry
snapshots and events; `tick()` (4 Hz) consumes them, updates coverage and sortie state, and the
broadcast loop pushes the result to every browser. HTTP handlers call the controller's methods on
the same loop, so job state has a single writer and needs no locks.
"""
from __future__ import annotations

import asyncio
import json
import logging
import queue
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from . import __version__, geo
from .capture import CaptureClient
from .checks import Check, Context, NextSortie, next_action, panel_switch, upload_checks
from .energy import load_energy_model, rest_pct
from .link import Telemetry, VehicleLink
from .mission import build_sortie, compare, digest, waypoints_file
from .models import Event, Job, LatLonT, Level, Sortie, SurveyParams, Work
from .optics import Camera
from .planner import PlanError, clean_boundary, plan_survey
from .progress import SortieTracker, Update, passes_done, remaining_work, sortie_result
from .safety import validate_mission
from .splitter import FlightModel, SplitError, SplitResult, split
from .store import JobStore, now_iso

log = logging.getLogger("controller")

TICK_S = 0.25
LIVE_LOG = 300
JOB_EVENTS = 300
VERIFY_RETRY_S = 10.0
FC_TOTAL_GRACE_S = 3.0      # MISSION_CURRENT (2 Hz) may still show the old total right after an upload
CAPTURE_COMP_ID = 100
NO_IMAGES_ALERT_TRIGGERS = 4   # covered this many trigger distances with 0 photos saved -> pop-up


class Blocked(Exception):
    """An operation was refused; `checks` explain why (shown in the UI)."""

    def __init__(self, message: str, checks: Optional[list] = None):
        super().__init__(message)
        self.message = message
        self.checks = checks or []


def _param_bounds() -> dict:
    """Min/max of each numeric SurveyParams field, so the UI's inputs match the server's limits."""
    out = {}
    for name, prop in SurveyParams.model_json_schema()["properties"].items():
        spec = next((s for s in prop.get("anyOf", [prop]) if s.get("type") == "number"), None)
        if spec:
            out[name] = {"min": spec.get("minimum", spec.get("exclusiveMinimum")),
                         "max": spec.get("maximum", spec.get("exclusiveMaximum"))}
    return out


def _sev_level(severity: int) -> Level:
    return "critical" if severity <= 2 else "warning" if severity <= 4 else "info"


class Controller:
    def __init__(self, cfg: dict, link: VehicleLink, capture: CaptureClient, store: JobStore):
        self.cfg = cfg
        self.link, self.capture, self.store = link, capture, store
        self.camera = Camera.from_config(cfg["camera"])
        b, e = cfg["battery"], cfg["energy"]
        self.cells, self.chemistry = int(b["cells"]), b["chemistry"]
        self.energy = load_energy_model(e, self.cells, self.chemistry, Path(cfg["_base_dir"]))
        self.fm = FlightModel.from_config(cfg["vehicle"])
        self.job: Optional[Job] = store.load_active()
        self.live_log: deque = deque(maxlen=LIVE_LOG)
        self.clients: set = set()
        self._outbox: list[dict] = []
        self.manual_rest_v: Optional[float] = None
        self.tracker: Optional[SortieTracker] = None
        self.fc_digest: Optional[str] = None       # mission last read back from the autopilot
        self.fc_total: Optional[int] = None        # MISSION_CURRENT.total expected for it
        self._fc_t = 0.0
        self.upload_lock = asyncio.Lock()
        self._verify_task: Optional[asyncio.Task] = None
        self._verify_t = 0.0
        self._armed_t: Optional[float] = None
        self._flight_progressed = False
        self._done_at_arm = 0.0                     # metres covered before this arming
        self._auto_seen = False                     # AUTO at any time since arming
        self._pre_arm: Optional[Sortie] = None      # the sortie as it was before this arming
        self._pack_swapped = False
        self.alerts: dict[str, dict] = {}           # pop-up warnings, by id (the UI shows each once)
        self._forecast_key: Any = None
        self._forecast: dict = {}
        self._forecast_t = 0.0
        self._dirty = False
        self._save_t = 0.0
        self._job_ui_dirty = True
        self._started = time.time()
        self.tel = Telemetry()
        if self.job:
            log.info("active job %s (%s)", self.job.id, self.job.name)

    # ------------------------------------------------------------------ main loop
    async def run(self) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("tick failed")
            await self.broadcast()
            await asyncio.sleep(TICK_S)

    def tick(self) -> None:
        self.tel = tel = self.link.snapshot()
        while True:
            try:
                ev = self.link.events.get_nowait()
            except queue.Empty:
                break
            self._on_link_event(ev)
        self._tell_capture()
        self._watch_capture()
        self._watch_flight(tel)
        self._watch_fc_mission(tel)
        self._schedule_verify(tel)
        if self._dirty and time.monotonic() - self._save_t > 1.0:
            self._save()

    # ------------------------------------------------------------------ link events
    def _on_link_event(self, ev: tuple) -> None:
        kind = ev[0]
        if kind == "connected":
            self.fc_digest = None
            self.event("good", f"Autopilot connected (sysid {ev[1]}).")
        elif kind == "lost":
            if self.tracker:
                self.tracker.interrupt()
            self.event("critical", "Lost telemetry from the autopilot.")
        elif kind == "reboot":
            self.manual_rest_v = None
            cur = self.current_sortie
            self._pack_swapped = bool(cur and cur.status == "landed")
            if self.tracker:
                self.tracker.interrupt()
            self.event("warning", "Autopilot rebooted (battery swap?). Re-measuring the pack.")
        elif kind == "armed":
            self._on_arm() if ev[1] else self._on_disarm()
        elif kind == "mode":
            if ev[1] == "AUTO" and self.tel.armed:
                self._auto_seen = True
            cur = self.current_sortie
            if cur and cur.status == "flying" and ev[1] != "AUTO" and self._flight_progressed:
                self.event("warning", f"Mode {ev[1]} during sortie {cur.n}; coverage paused.")
            else:
                self.event("info", f"Mode {ev[1]}.", persist=False)
        elif kind == "pos":
            if self.tracker and self.job and self.job.plan:
                _, t, lat, lon, armed, mode, seq = ev
                self._apply_updates(self.tracker.on_sample(t, armed, mode, seq, (lat, lon), self.job.done_to))
        elif kind == "reached":
            if self.tracker and self.job:
                self._apply_updates(self.tracker.on_item_reached(ev[1], self.job.done_to))
        elif kind == "statustext":
            _, sev, text, comp = ev
            self.event(_sev_level(sev), text, source="capture" if comp == CAPTURE_COMP_ID else "autopilot",
                       persist=comp == CAPTURE_COMP_ID)
        elif kind == "feedback":
            cur = self.current_sortie
            if cur and cur.status == "flying":
                cur.triggers += 1
                self._dirty = True

    def _on_arm(self) -> None:
        self._armed_t = time.monotonic()
        self._flight_progressed = False
        self._done_at_arm = sum(self.job.done_to.values()) if self.job else 0.0
        self._auto_seen = self.tel.mode == "AUTO"
        self._pre_arm = None
        self._pack_swapped = False
        cur, job = self.current_sortie, self.job
        if job and job.plan and cur and cur.status in ("uploaded", "landed") and self.fc_matches(cur):
            self._pre_arm = cur.model_copy(deep=True)
            if cur.status == "landed":
                self.event("warning", f"Armed again with sortie {cur.n}'s mission. Upload the next sortie "
                                      "before arming next time.")
            cur.status, cur.armed_at = "flying", now_iso()
            cur.flights += 1
            self.tracker = SortieTracker(cur, job.plan, tolerance_m=job.plan.trigger_m)
            self.event("info", f"Armed for sortie {cur.n}.")
            self._changed(save_now=True)
        else:
            self.tracker = None
            self.event("critical", "Armed with a mission the dashboard has not verified. Coverage is not tracked.")
        self._verify_t = 0.0
        self._schedule_verify(self.tel, force=True)

    def _on_disarm(self) -> None:
        cur, job = self.current_sortie, self.job
        self.tracker = None
        for k in [k for k in self.alerts if k.startswith(("nopanel-", "noimg-"))]:
            del self.alerts[k]
        if not (cur and job and job.plan and cur.status == "flying"):
            return
        if not self._auto_seen and self._pre_arm is not None:
            # Armed and disarmed without AUTO (e.g. to take a forgotten panel shot): the autopilot
            # never started the mission, so the sortie is still the one to fly.
            job.sorties[-1] = self._pre_arm
            self._pre_arm = None
            self.event("info", f"Disarmed without switching to AUTO: sortie {cur.n} was not flown and is still "
                               "ready.")
            self._changed(save_now=True)
            return
        cur.status, cur.landed_at = "landed", now_iso()
        if self._armed_t is not None:
            cur.air_s = round(cur.air_s + time.monotonic() - self._armed_t, 1)
        cur.result = sortie_result(cur, job.plan, job.done_to)
        cur.images = sum(cur.capture_flights.values())
        done = passes_done(job.plan, job.done_to)
        cap = self.capture.status()
        no_photos = bool(cap and cap.get("reachable") and self._flight_progressed and cur.images == 0)
        level = "critical" if no_photos else "good" if cur.result == "complete" else "warning"
        self.event(level, f"Sortie {cur.n} landed ({cur.result}): {done}/{len(job.plan.passes)} passes covered, "
                          f"{cur.images} images.")
        if no_photos:
            self.alert(f"zero-{cur.n}-{cur.flights}", "critical", f"Sortie {cur.n} landed with no photos",
                       "The capture service saved 0 images, but the passes were marked as covered from the "
                       "flight path. Fix the camera trigger (see the checks), then untick those passes in the "
                       "pass table so they are flown again.")
        self._changed(save_now=True)

    def _apply_updates(self, ups: list[Update]) -> None:
        if not ups:
            return
        self._flight_progressed = True
        self._dirty = True
        for u in ups:
            if u.completed:
                self.event("good", f"Pass {u.pass_id + 1} covered.", persist=False)
                self._job_ui_dirty = True

    # ------------------------------------------------------------------ watchers
    def _tell_capture(self) -> None:
        """The capture service files photos under the active survey (one session folder per survey
        per day). A survey without a boundary cannot be flown, so it is not sent until it has one."""
        job = self.job
        if job and len(job.boundary) >= 3:
            self.capture.set_survey({"id": job.id, "name": job.name, "boundary": [list(p) for p in job.boundary]})

    def _watch_capture(self) -> None:
        cap = self.capture.status()
        cur = self.current_sortie
        if not (cap and cap.get("reachable") and cur and cur.status == "flying"):
            return
        flight, images = cap.get("flight"), cap.get("flight_images")
        if cap.get("recording") and flight and isinstance(images, int) and cur.capture_flights.get(flight) != images:
            cur.capture_flights[flight] = images
            cur.images = sum(cur.capture_flights.values())
            self._dirty = True

    def _watch_flight(self, tel: Telemetry) -> None:
        """Pop-ups while armed: no pre-flight panel shot, and no photos while flying a pass."""
        if not tel.armed:
            return
        if tel.mode == "AUTO":
            self._auto_seen = True
        cap, cur = self.capture.status(), self.current_sortie
        if not (cap and cap.get("reachable") and cap.get("recording") and cur and cur.status == "flying"):
            return
        flight = cap.get("flight") or "?"
        if cap.get("flight_pre_panel") is False and not self._auto_seen:
            self.alert(f"nopanel-{flight}", "warning", f"No pre-flight panel shot for {flight}",
                       f"Disarm now if you want it: take the panel shot (flick {panel_switch(cap)} over the grey panel), then "
                       "arm again. Disarming before AUTO does not use up the sortie.")
        job = self.job
        covered = sum(job.done_to.values()) - self._done_at_arm if job and job.plan else 0.0
        if (job and job.plan and cap.get("flight_images") == 0
                and covered > NO_IMAGES_ALERT_TRIGGERS * job.plan.trigger_m):
            self.alert(f"noimg-{cur.n}-{cur.flights}", "critical", "Flying a pass but no photos are being taken",
                       "The capture service has saved 0 images in this flight. Check the camera and the "
                       "autopilot's CAM1_TYPE (must be 5). RTL now to save the pack, or finish and re-fly.")

    def alert(self, key: str, level: Level, title: str, detail: str) -> None:
        if key in self.alerts:
            return
        self.alerts[key] = {"id": key, "level": level, "title": title, "detail": detail, "t": now_iso()}
        self.event(level, f"{title}. {detail}", persist=True)

    def _total_differs(self) -> bool:
        tel = self.tel
        return (self.fc_total is not None and tel.mission_total is not None and tel.mission_total != self.fc_total
                and time.monotonic() - self._fc_t > FC_TOTAL_GRACE_S)

    def _set_fc(self, items: list) -> None:
        self.fc_digest, self.fc_total, self._fc_t = digest(items), len(items) - 1, time.monotonic()

    def _watch_fc_mission(self, tel: Telemetry) -> None:
        if self.fc_digest and tel.connected and not self.link.busy and self._total_differs():
            self.fc_digest = None
            self.event("warning", "The mission on the autopilot changed (Mission Planner?). Reading it back.")

    def _schedule_verify(self, tel: Telemetry, force: bool = False) -> None:
        if not (tel.connected and self.current_sortie) or self.link.busy or self.upload_lock.locked():
            return
        if self._verify_task and not self._verify_task.done():
            return
        if not force and (self.fc_digest is not None or time.monotonic() - self._verify_t < VERIFY_RETRY_S):
            return
        self._verify_t = time.monotonic()
        self._verify_task = asyncio.get_running_loop().create_task(self.verify_fc(quiet=True))

    def fc_matches(self, cur: Optional[Sortie]) -> Optional[bool]:
        if cur is None or self.fc_digest is None:
            return None
        if self._total_differs():
            return False
        return self.fc_digest == cur.digest

    # ------------------------------------------------------------------ derived state
    @property
    def current_sortie(self) -> Optional[Sortie]:
        return self.job.sorties[-1] if self.job and self.job.sorties else None

    def locked(self) -> bool:
        job = self.job
        return bool(job and (any(v > 0 for v in job.done_to.values()) or any(s.flights for s in job.sorties)))

    def pack(self) -> tuple[Optional[float], Optional[int], Optional[str]]:
        if self.manual_rest_v is not None:
            v, src = self.manual_rest_v, "manual"
        elif self.tel.rest_v is not None:
            v, src = self.tel.rest_v, "telemetry"
        else:
            return None, None, None
        pct = rest_pct(v, self.cells, self.chemistry)
        return v, (pct if pct >= 0 else None), src

    def _home(self) -> Optional[tuple]:
        tel = self.tel
        if tel.home:
            return tel.home
        if tel.lat is not None and tel.gps_fix >= 3:
            return (tel.lat, tel.lon, tel.alt_msl)
        return None

    def _budgets(self) -> tuple[float, float]:
        reserve = float(self.cfg["energy"]["reserve_pct"])
        full = self.energy.usable_s(100, reserve)
        _, pct, _ = self.pack()
        return (self.energy.usable_s(pct, reserve) if pct is not None else full), full

    def _split(self, done_to: dict, first_budget: float, full_budget: float) -> SplitResult:
        job = self.job
        backoff = float(self.cfg["progress"]["resume_backoff_triggers"]) * job.plan.trigger_m
        home = self._home()
        return split(job.plan, job.params, remaining_work(job.plan, done_to, backoff),
                     home[:2] if home else None, first_budget, full_budget, self.fm)

    def forecast(self) -> dict:
        """Sorties still to fly, as {next, plan_sorties, error}. Cached; cheap to call every tick."""
        job = self.job
        if not job or not job.plan:
            return {"next": None, "plan_sorties": [], "error": None, "first_insufficient": False}
        cur = self.current_sortie
        first_budget, full_budget = self._budgets()
        home = self._home()
        key = (job.rev, json.dumps(job.done_to, sort_keys=True), round(first_budget), round(full_budget),
               tuple(round(x, 4) for x in home[:2]) if home else None,
               cur.status if cur else None)
        if key == self._forecast_key or (self.tel.armed and time.monotonic() - self._forecast_t < 2.0 and self._forecast):
            return self._forecast
        out: dict = {"next": None, "plan_sorties": [], "error": None, "first_insufficient": False}
        try:
            nxt = self._split(job.done_to, first_budget, full_budget)
            pending = cur if cur and cur.status in ("uploaded", "flying") else None
            next_n = (cur.n if cur.status == "uploaded" else cur.n + 1) if cur else 1
            rows = []
            if pending:
                hyp = dict(job.done_to)
                for w in pending.work:
                    hyp[w.pass_id] = max(hyp.get(w.pass_id, 0.0), w.to_m)
                rows.append(self._row(pending.n, pending.status, pending.work, pending.est_s, pending.budget_s))
                future = self._split(hyp, full_budget, full_budget).sorties
                base_n = pending.n + 1
            else:
                future = nxt.sorties
                base_n = next_n
            for i, s in enumerate(future):
                status = "next" if (i == 0 and not pending) else "forecast"
                rows.append(self._row(base_n + i, status, s.work, s.est_s, s.budget_s, s.dist_m))
            total = (pending.n if pending else next_n - 1) + len(future)
            if nxt.sorties:
                s0 = nxt.sorties[0]
                out["next"] = {"n": next_n, "total": max(total, next_n), "work": [w.model_dump() for w in s0.work],
                               "passes": len({w.pass_id for w in s0.work}), "est_s": s0.est_s, "budget_s": s0.budget_s,
                               "dist_m": s0.dist_m}
            out["plan_sorties"] = rows
            out["first_insufficient"] = nxt.first_pack_insufficient
            out["total"] = total
        except SplitError as e:
            out["error"] = str(e)
        if out != self._forecast:
            self._job_ui_dirty = True
        self._forecast, self._forecast_key, self._forecast_t = out, key, time.monotonic()
        return out

    @staticmethod
    def _row(n: int, status: str, work: list[Work], est_s: float, budget_s: float, dist_m: float = 0.0) -> dict:
        return {"n": n, "status": status, "work": [w.model_dump() for w in work], "est_s": est_s,
                "budget_s": budget_s, "dist_m": dist_m, "passes": len({w.pass_id for w in work})}

    def context(self) -> Context:
        tel, job = self.tel, self.job
        fc = self.forecast()
        v, pct, src = self.pack()
        cap = self.capture.status()
        ctx = Context(
            link_ok=tel.connected, armed=tel.armed, mode=tel.mode, gps_fix=tel.gps_fix, sats=tel.sats,
            max_home_distance_m=float(self.cfg["limits"]["max_home_distance_m"]), transfer_busy=self.link.busy,
            mission_seq=tel.mission_seq, mission_state=tel.mission_state, rest_v=v, rest_pct=pct, rest_source=src,
            min_start_pct=float(self.cfg["battery"]["min_start_pct"]), capture=cap,
            job_id=job.id if job else None,
            capture_min_free_gb=float(self.cfg["capture"]["min_free_gb"]),
            camera_profile=self.cfg["camera"]["profile"],
            camera_mount={k: self.cfg["camera"][k] for k in ("mount_yaw_deg", "blocked_px")},
            plan_camera=job.plan.camera if job and job.plan else None,
            energy_source=self.energy.source, energy_full_min=self.energy.full_pack_min,
            has_boundary=bool(job and len(job.boundary) >= 3), plan_error=job.plan_error if job else None,
            total_passes=len(job.plan.passes) if job and job.plan else 0,
            passes_done=passes_done(job.plan, job.done_to) if job and job.plan else 0,
            split_error=fc.get("error"), first_insufficient=fc.get("first_insufficient", False),
            current=self.current_sortie, fc_matches=self.fc_matches(self.current_sortie),
            flight_progressed=self._flight_progressed, pack_swapped=self._pack_swapped)
        if fc.get("next"):
            nx = fc["next"]
            ctx.next = NextSortie(nx["n"], nx["total"], nx["passes"], nx["est_s"], nx["budget_s"])
        home = self._home()
        if job and len(job.boundary) >= 3 and home:
            frame = geo.LocalFrame.around(job.boundary)
            ctx.field_distance_m = round(geo.distance_to_polygon(frame.to_xy(home[:2]),
                                                                 [frame.to_xy(p) for p in job.boundary]), 1)
        ctx.flying_label = self._flying_label()
        return ctx

    def _flying_label(self) -> str:
        cur, job = self.current_sortie, self.job
        if not (self.tracker and cur and job and job.plan and self.tel.armed):
            return ""
        idx = self.tracker.current_work(self.tel.mission_seq)
        parts = []
        if idx is not None:
            w = cur.work[idx]
            parts.append(f"Pass {idx + 1} of {len(cur.work)} (field pass {w.pass_id + 1})")
        cap = self.capture.status()
        if cap and cap.get("reachable") and cap.get("recording"):
            parts.append(f"{cap.get('flight_images', 0)} images")
        if self._armed_t is not None:
            parts.append(f"{(time.monotonic() - self._armed_t) / 60:.1f} min armed")
        return " · ".join(parts) or "In AUTO."

    # ------------------------------------------------------------------ events and saving
    def event(self, level: Level, text: str, source: str = "dashboard", persist: bool = True) -> None:
        ev = Event(t=now_iso(), level=level, text=text, source=source)
        self.live_log.append(ev)
        self._outbox.append({"type": "event", "event": ev.model_dump()})
        log.log(logging.WARNING if level in ("warning", "critical") else logging.INFO, "[%s] %s", source, text)
        if persist and self.job:
            self.job.events.append(ev)
            del self.job.events[:-JOB_EVENTS]
            self._dirty = True

    def _changed(self, save_now: bool = False) -> None:
        if self.job:
            self.job.rev += 1
        self._job_ui_dirty = True
        self._dirty = True
        if save_now:
            self._save()

    def _save(self) -> None:
        if self.job:
            self.store.save(self.job)
        self._dirty, self._save_t = False, time.monotonic()

    # ------------------------------------------------------------------ operator actions
    def require_job(self) -> Job:
        if not self.job:
            raise Blocked("No survey is open. Create one first.")
        return self.job

    def _require_editable(self) -> Job:
        job = self.require_job()
        if self.locked():
            raise Blocked("This survey has started, so its plan is fixed. Start a new survey of the field to change it.")
        return job

    def new_job(self, name: str, boundary: Optional[list[LatLonT]] = None) -> Job:
        if self.tel.armed:
            raise Blocked("Disarm before starting a new survey.")
        params = SurveyParams(**self.cfg["survey_defaults"])
        self.job = self.store.new(name, params)
        self.tracker, self.fc_digest = None, None
        if boundary:
            self.job.boundary = clean_boundary(boundary)
            self._replan()
        self.event("info", f"New survey \"{self.job.name}\".")
        self._changed(save_now=True)
        return self.job

    def activate_job(self, job_id: str) -> Job:
        if self.tel.armed:
            raise Blocked("Disarm before switching surveys.")
        job = self.store.load(job_id)
        if job is None:
            raise Blocked(f"Survey {job_id} not found.")
        self.store.set_active(job_id)
        self.job, self.tracker, self.fc_digest = job, None, None
        self._changed()
        return job

    def rename(self, name: str) -> None:
        job = self.require_job()
        job.name = name.strip()[:80] or job.name
        self._changed(save_now=True)

    def set_boundary(self, boundary: list[LatLonT]) -> None:
        job = self._require_editable()
        try:
            job.boundary = clean_boundary(boundary) if boundary else []
        except PlanError as e:
            raise Blocked(str(e)) from None
        self._replan()
        self._changed(save_now=True)

    def set_params(self, params: SurveyParams) -> None:
        job = self._require_editable()
        job.params = params
        self._replan()
        self._changed(save_now=True)

    def _replan(self) -> None:
        job = self.job
        dropped = [s.n for s in job.sorties if s.flights == 0]
        job.sorties = [s for s in job.sorties if s.flights > 0]
        if dropped:
            self.event("warning", "Plan changed: the uploaded sortie is out of date. Upload again before flying.")
        if len(job.boundary) < 3:
            job.plan, job.plan_error = None, None
            return
        home = self._home()
        try:
            job.plan = plan_survey(job.boundary, job.params, self.camera, home[:2] if home else None,
                                   float(self.cfg["limits"]["max_area_ha"]))
            job.plan_error = None
        except PlanError as e:
            job.plan, job.plan_error = None, str(e)

    def mark_pass(self, pass_id: int, done: bool) -> None:
        job = self.require_job()
        if self.tel.armed:
            raise Blocked("Disarm before changing coverage by hand.")
        if not job.plan or not 0 <= pass_id < len(job.plan.passes):
            raise Blocked(f"There is no pass {pass_id + 1}.")
        p = job.plan.passes[pass_id]
        job.done_to[p.id] = p.length_m if done else 0.0
        self.event("warning", f"Pass {p.id + 1} marked {'covered' if done else 'not covered'} by the operator.")
        self._changed(save_now=True)

    def set_manual_rest_v(self, volts: Optional[float]) -> None:
        if volts is not None:
            per_cell = volts / self.cells
            if not 2.5 <= per_cell <= 4.35:
                raise Blocked(f"{volts:.2f} V is {per_cell:.2f} V per cell for a {self.cells}S pack; check the reading.")
            self.event("info", f"Pack voltage entered by hand: {volts:.2f} V.")
        self.manual_rest_v = volts
        self._job_ui_dirty = True

    async def upload_next(self, expected_n: Optional[int] = None) -> Sortie:
        if self.upload_lock.locked():
            raise Blocked("An upload is already running.")
        async with self.upload_lock:
            job = self.require_job()
            ctx = self.context()
            checks = upload_checks(ctx)
            if any(c.level == "block" for c in checks):
                raise Blocked("Upload blocked.", checks)
            fc = self.forecast()
            nxt = fc["next"]
            if expected_n is not None and nxt["n"] != expected_n:
                raise Blocked(f"The plan changed: the next sortie is now {nxt['n']}. Review it and upload again.")
            work = [Work(**w) for w in nxt["work"]]
            home = self._home()
            items = build_sortie(job.plan, job.params, work, home[:2], home[2])
            problems = validate_mission(items, job.plan, job.params, job.boundary, home[:2],
                                        float(self.cfg["limits"]["max_home_distance_m"]))
            if problems:
                self.event("critical", "Built mission failed its safety check: " + "; ".join(problems[:3]))
                raise Blocked("The built mission failed its safety check. Nothing was uploaded.",
                              [Check("mission", "block", p) for p in problems])
            n = nxt["n"]
            self.event("info", f"Uploading sortie {n}: {len(items)} items.")
            try:
                await asyncio.wait_for(asyncio.wrap_future(self.link.upload(items)), 60)
            except Exception as e:
                self.fc_digest = None
                self.event("critical", f"Upload of sortie {n} failed: {e or type(e).__name__}. The autopilot's "
                                       "mission is unknown: do not fly it until an upload succeeds.")
                raise Blocked(f"Upload failed: {e or type(e).__name__}") from None
            try:
                got = await asyncio.wait_for(asyncio.wrap_future(self.link.download()), 60)
            except Exception as e:
                self.fc_digest = None
                self.event("critical", f"Read-back of sortie {n} failed: {e or type(e).__name__}. Do not fly; upload again.")
                raise Blocked(f"Read-back failed: {e or type(e).__name__}") from None
            diffs = compare(items, got)
            v, pct, src = self.pack()
            sortie = Sortie(n=n, status="uploaded", work=work, est_s=nxt["est_s"], budget_s=nxt["budget_s"],
                            pack_rest_v=v, pack_pct=pct, pack_source=src or "telemetry", mission=items,
                            digest=digest(items), uploaded_at=now_iso(), verified=not diffs)
            cur = self.current_sortie
            if cur and cur.status == "uploaded" and cur.flights == 0:
                job.sorties[-1] = sortie
            else:
                job.sorties.append(sortie)
            self._set_fc(got)
            self._changed(save_now=True)
            if diffs:
                self.event("critical", f"Sortie {n} read back differently from what was sent: {diffs[0]}. Do not fly it.")
                raise Blocked("The autopilot holds a different mission than the one sent.",
                              [Check("readback", "block", d) for d in diffs])
            for k in [k for k in self.alerts if k.startswith("zero-")]:
                del self.alerts[k]
            self.event("good", f"Sortie {n} uploaded and read back: all {len(items)} items match.")
            return sortie

    async def verify_fc(self, quiet: bool = False) -> Optional[bool]:
        """Read the autopilot's mission back and compare it with the current sortie."""
        cur = self.current_sortie
        try:
            got = await asyncio.wait_for(asyncio.wrap_future(self.link.download()), 60)
        except Exception as e:
            if not quiet:
                raise Blocked(f"Read-back failed: {e}") from None
            log.warning("mission read-back failed: %s", e)
            return None
        before = self.fc_matches(cur)
        self._set_fc(got)
        now = self.fc_matches(cur)
        if cur and now is False and before is not False:
            self.event("warning", f"The autopilot's mission ({len(got)} items) is not sortie {cur.n}.")
        elif cur and now and not quiet:
            self.event("good", f"Autopilot mission matches sortie {cur.n}.")
        self._job_ui_dirty = True
        return now

    # ------------------------------------------------------------------ exports
    def waypoints(self, n: Optional[int]) -> tuple[str, str]:
        job = self.require_job()
        if n is None:
            fc = self.forecast()
            if not fc.get("next"):
                raise Blocked("Nothing left to fly.")
            home = self._home() or (*job.plan.origin, 0.0)
            items = build_sortie(job.plan, job.params, [Work(**w) for w in fc["next"]["work"]], home[:2], home[2])
            return waypoints_file(items), f"{job.id}_sortie{fc['next']['n']}_preview.waypoints"
        for s in job.sorties:
            if s.n == n:
                return waypoints_file(s.mission), f"{job.id}_sortie{n}.waypoints"
        raise Blocked(f"Sortie {n} has not been uploaded.")

    def geojson(self) -> dict:
        job = self.require_job()
        feats = []
        if len(job.boundary) >= 3:
            ring = [[lon, lat] for lat, lon in job.boundary] + [[job.boundary[0][1], job.boundary[0][0]]]
            feats.append({"type": "Feature", "properties": {"kind": "boundary", "name": job.name},
                          "geometry": {"type": "Polygon", "coordinates": [ring]}})
        for p in (job.plan.passes if job.plan else []):
            feats.append({"type": "Feature",
                          "properties": {"kind": "pass", "pass": p.id + 1, "lane": p.lane + 1,
                                         "length_m": p.length_m, "covered_m": job.done_to.get(p.id, 0.0)},
                          "geometry": {"type": "LineString", "coordinates": [[p.a[1], p.a[0]], [p.b[1], p.b[0]]]}})
        return {"type": "FeatureCollection", "features": feats}

    # ------------------------------------------------------------------ UI payloads
    def public_config(self) -> dict:
        cfg = self.cfg
        return {
            "version": __version__,
            "camera": cfg["camera"],
            "survey_defaults": cfg["survey_defaults"],
            "param_bounds": _param_bounds(),
            "limits": cfg["limits"],
            "battery": cfg["battery"],
            "energy": {"full_pack_min": self.energy.full_pack_min, "source": self.energy.source,
                       "note": self.energy.note, "rows": self.energy.rows, "reserve_pct": cfg["energy"]["reserve_pct"]},
            "mavlink": {"connection": cfg["mavlink"]["connection"], "system_id": cfg["mavlink"]["system_id"]},
            "capture_url": cfg["capture"]["url"] or None,
        }

    def job_payload(self) -> Optional[dict]:
        job = self.job
        if not job:
            return None
        d = job.model_dump(mode="json", exclude={"events": True, "sorties": {"__all__": {"mission"}}})
        for s, sd in zip(job.sorties, d["sorties"]):
            sd["mission_items"] = len(s.mission)
        fc = self.forecast()
        d["locked"] = self.locked()
        d["forecast"] = fc
        d["events"] = [e.model_dump() for e in job.events[-100:]]
        return d

    def state_payload(self) -> dict:
        tel = self.tel
        ctx = self.context()
        v, pct, src = self.pack()
        reserve = float(self.cfg["energy"]["reserve_pct"])
        vehicle = tel.public()
        vehicle["pos_age_s"] = round(time.monotonic() - tel.pos_t, 1) if tel.pos_t else None
        cur = self.current_sortie
        return {
            "type": "state",
            "t": time.time(),
            "vehicle": vehicle,
            "battery": {"rest_v": v, "rest_pct": pct, "source": src,
                        "usable_s": self.energy.usable_s(pct, reserve) if pct is not None else None,
                        "age_s": round(time.monotonic() - tel.rest_v_t, 1) if tel.rest_v_t and src == "telemetry" else None},
            "capture": self.capture.status(),
            "progress": {"done_to": self.job.done_to if self.job else {},
                         "work_index": self.tracker.current_work(tel.mission_seq) if self.tracker else None,
                         "sortie": cur.n if cur and cur.status == "flying" else None,
                         "triggers": cur.triggers if cur and cur.status == "flying" else 0},
            "fc": {"digest": self.fc_digest, "matches": self.fc_matches(cur), "busy": self.link.busy,
                   "uploading": self.upload_lock.locked()},
            "alerts": list(self.alerts.values()),
            "prompt": asdict(next_action(ctx)),
            "checks": [asdict(c) for c in upload_checks(ctx)],
        }

    def hello_payload(self) -> dict:
        return {"type": "hello", "config": self.public_config(), "job": self.job_payload(),
                "jobs": self.store.summaries(), "log": [e.model_dump() for e in self.live_log],
                "state": self.state_payload()}

    async def broadcast(self) -> None:
        if not self.clients:
            self._outbox.clear()
            return
        msgs = [self.state_payload()]
        if self._job_ui_dirty:
            self._job_ui_dirty = False
            msgs.append({"type": "job", "job": self.job_payload(), "jobs": self.store.summaries()})
        msgs.extend(self._outbox)
        self._outbox = []
        texts = [json.dumps(m, default=str) for m in msgs]
        for ws in list(self.clients):
            try:
                for t in texts:
                    await ws.send_text(t)
            except Exception:
                self.clients.discard(ws)
