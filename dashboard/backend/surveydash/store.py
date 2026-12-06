"""Job files on disk: one JSON per field survey, written atomically, plus which one is active.

    <data_dir>/jobs/<id>.json      the Job (models.Job)
    <data_dir>/active.json         {"id": "<id>"}

Jobs are never deleted by the dashboard; old surveys stay on disk as a record.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
from datetime import datetime
from pathlib import Path
from typing import Optional

from pydantic import ValidationError

from .models import Job, SurveyParams

log = logging.getLogger("store")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class JobStore:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.jobs_dir = self.dir / "jobs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.active_path = self.dir / "active.json"

    def new(self, name: str, params: SurveyParams) -> Job:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        t = now_iso()
        job = Job(id=f"{stamp}-{secrets.token_hex(2)}", name=name.strip() or f"Survey {stamp[:8]}",
                  created=t, updated=t, params=params)
        self.save(job)
        self.set_active(job.id)
        return job

    def path(self, job_id: str) -> Path:
        if not job_id or any(c in job_id for c in "/\\.") or len(job_id) > 64:
            raise ValueError(f"bad job id {job_id!r}")
        return self.jobs_dir / f"{job_id}.json"

    def save(self, job: Job) -> None:
        job.updated = now_iso()
        write_json_atomic(self.path(job.id), job.model_dump_json(indent=1))

    def load(self, job_id: str) -> Optional[Job]:
        try:
            return Job.model_validate_json(self.path(job_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (ValidationError, ValueError) as e:
            log.error("job %s is unreadable: %s", job_id, e)
            return None

    def set_active(self, job_id: str) -> None:
        write_json_atomic(self.active_path, json.dumps({"id": job_id}))

    def load_active(self) -> Optional[Job]:
        try:
            job_id = json.loads(self.active_path.read_text(encoding="utf-8"))["id"]
        except (FileNotFoundError, KeyError, ValueError):
            return None
        return self.load(job_id)

    def summaries(self) -> list[dict]:
        out = []
        for p in sorted(self.jobs_dir.glob("*.json"), reverse=True):
            job = self.load(p.stem)
            if job is None:
                continue
            passes = len(job.plan.passes) if job.plan else 0
            done = sum(1 for ps in (job.plan.passes if job.plan else [])
                       if job.done_to.get(ps.id, 0.0) >= ps.length_m - 1.0)
            out.append({"id": job.id, "name": job.name, "created": job.created, "updated": job.updated,
                        "area_m2": job.plan.area_m2 if job.plan else None, "passes": passes,
                        "passes_done": done, "sorties": len(job.sorties)})
        return out
