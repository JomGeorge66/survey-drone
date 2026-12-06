"""HTTP + WebSocket API. Commands are REST calls; live state is pushed over one WebSocket.

    WS   /ws                                hello on connect, then state (4 Hz), job (on change), event
    GET  /api/health                        liveness
    GET  /api/state                         the same payload as the WebSocket hello
    GET  /api/jobs                          saved surveys
    POST /api/jobs                          new survey {name, boundary?}
    POST /api/jobs/{id}/activate            open a saved survey
    PUT  /api/job/name                      {name}
    PUT  /api/job/boundary                  {boundary: [[lat, lon], ...]}
    PUT  /api/job/params                    SurveyParams
    POST /api/job/passes/{id}               {covered: bool}   operator override, disarmed only
    PUT  /api/battery/manual                {rest_v: float | null}
    POST /api/job/upload                    {expected_n?: int}   upload + read back the next sortie
    POST /api/job/verify                    read the autopilot's mission back and compare
    GET  /api/job/sorties/{n}/mission.waypoints | /api/job/next/mission.waypoints
    GET  /api/job/export.geojson | /api/job/boundary.poly

Refusals are HTTP 409 with {"message", "checks"}; the UI shows both. There is deliberately no CORS
middleware: only the dashboard's own page (or the Vite dev proxy) can call the API from a browser.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .checks import Check
from .controller import Blocked, Controller
from .models import LatLonT, SurveyParams

log = logging.getLogger("api")


class NewJob(BaseModel):
    name: str = Field("", max_length=80)
    boundary: Optional[list[LatLonT]] = None


class Name(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


class Boundary(BaseModel):
    boundary: list[LatLonT] = Field(..., max_length=500)


class PassMark(BaseModel):
    covered: bool


class ManualVoltage(BaseModel):
    rest_v: Optional[float] = Field(None, gt=0, lt=100)


class UploadRequest(BaseModel):
    expected_n: Optional[int] = None


def _check_dict(c) -> dict:
    return c.__dict__ if isinstance(c, Check) else {"id": "info", "level": "block", "label": str(c), "detail": ""}


def create_app(controller: Controller, background: bool = True, static_dir: Optional[Path] = None) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        task = None
        if background:
            controller.link.start()
            controller.capture.start()
            task = asyncio.create_task(controller.run())
        try:
            yield
        finally:
            if task:
                task.cancel()
            controller.link.stop()
            controller.capture.stop()

    app = FastAPI(title="Paddy survey dashboard", version=__version__, lifespan=lifespan)

    @app.exception_handler(Blocked)
    async def blocked(_: Request, exc: Blocked):
        return JSONResponse(status_code=409, content={"message": exc.message,
                                                      "checks": [_check_dict(c) for c in exc.checks]})

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/state")
    async def state():
        return JSONResponse(json.loads(json.dumps(controller.hello_payload(), default=str)))

    @app.get("/api/jobs")
    async def jobs():
        return controller.store.summaries()

    @app.post("/api/jobs")
    async def new_job(body: NewJob):
        job = controller.new_job(body.name, body.boundary)
        return {"id": job.id}

    @app.post("/api/jobs/{job_id}/activate")
    async def activate(job_id: str):
        try:
            job = controller.activate_job(job_id)
        except ValueError as e:
            raise Blocked(str(e)) from None
        return {"id": job.id}

    @app.put("/api/job/name")
    async def rename(body: Name):
        controller.rename(body.name)
        return {"ok": True}

    @app.put("/api/job/boundary")
    async def boundary(body: Boundary):
        controller.set_boundary(body.boundary)
        job = controller.job
        return {"plan_error": job.plan_error, "passes": len(job.plan.passes) if job.plan else 0}

    @app.put("/api/job/params")
    async def params(body: SurveyParams):
        controller.set_params(body)
        job = controller.job
        return {"plan_error": job.plan_error, "passes": len(job.plan.passes) if job.plan else 0}

    @app.post("/api/job/passes/{pass_id}")
    async def mark(pass_id: int, body: PassMark):
        controller.mark_pass(pass_id, body.covered)
        return {"ok": True}

    @app.put("/api/battery/manual")
    async def manual(body: ManualVoltage):
        controller.set_manual_rest_v(body.rest_v)
        return {"ok": True}

    @app.post("/api/job/upload")
    async def upload(body: UploadRequest):
        s = await controller.upload_next(body.expected_n)
        return {"n": s.n, "items": len(s.mission), "digest": s.digest, "verified": s.verified}

    @app.post("/api/job/verify")
    async def verify():
        return {"matches": await controller.verify_fc()}

    def _text(text: str, filename: str) -> PlainTextResponse:
        return PlainTextResponse(text, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.get("/api/job/sorties/{n}/mission.waypoints")
    async def sortie_waypoints(n: int):
        return _text(*controller.waypoints(n))

    @app.get("/api/job/next/mission.waypoints")
    async def next_waypoints():
        return _text(*controller.waypoints(None))

    @app.get("/api/job/export.geojson")
    async def export_geojson():
        job = controller.job
        return JSONResponse(controller.geojson(),
                            headers={"Content-Disposition": f'attachment; filename="{job.id if job else "survey"}.geojson"'})

    @app.get("/api/job/boundary.poly")
    async def boundary_poly():
        job = controller.require_job()
        lines = ["#saved by surveydash"] + [f"{lat:.8f} {lon:.8f}" for lat, lon in job.boundary]
        return _text("\n".join(lines) + "\n", f"{job.id}.poly")

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        await websocket.accept()
        try:
            await websocket.send_text(json.dumps(controller.hello_payload(), default=str))
            controller.clients.add(websocket)
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            controller.clients.discard(websocket)

    if static_dir and (static_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="ui")
    return app
