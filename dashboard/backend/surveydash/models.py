"""Data shapes shared by the planner, the job store and the HTTP/WebSocket API.

These are pydantic models so a job file read from disk, or a request from the browser, is validated
on the way in. Coordinates are always (lat, lon) in degrees; distances in metres; times in seconds.
The TypeScript mirror lives in `frontend/src/api/types.ts`; keep the two in step.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

LatLonT = tuple[float, float]
Level = Literal["info", "good", "warning", "critical"]


class SurveyParams(BaseModel):
    """What the operator chooses in the Plan tab. Bounds here are hard limits; the UI shows them."""
    model_config = ConfigDict(extra="forbid")

    alt_m: float = Field(30.0, ge=10, le=120, description="survey altitude above home; 120 m is the legal ceiling")
    front_overlap_pct: float = Field(80.0, ge=50, le=95)
    side_overlap_pct: float = Field(70.0, ge=40, le=90)
    speed_ms: float = Field(5.0, ge=1, le=10)
    lead_in_m: float = Field(10.0, ge=0, le=50, description="straight run before entering the field")
    overshoot_m: float = Field(10.0, ge=0, le=50, description="straight run after leaving the field")
    heading_deg: Optional[float] = Field(None, ge=0, lt=180, description="lane bearing; null = automatic")
    camera_top_forward: bool = True


class SurveyPass(BaseModel):
    """One straight run over the field with the camera triggering, from `a` (entry) to `b` (exit)."""
    id: int
    lane: int
    a: LatLonT
    b: LatLonT
    length_m: float
    bearing_deg: float
    shots: int


class Plan(BaseModel):
    origin: LatLonT
    heading_deg: float
    auto_heading: bool
    gsd_cm: float
    across_m: float
    along_m: float
    spacing_m: float
    trigger_m: float
    area_m2: float
    perimeter_m: float
    passes: list[SurveyPass]
    survey_m: float
    images_est: int
    # The drone's heading on the passes minus the direction of travel (+ = nose to the right). 0 = it
    # faces the way it flies; a camera turned on its mount needs the drone turned (CONDITION_YAW items).
    yaw_offset_deg: float = 0.0
    camera: Optional[str] = None        # camera profile the plan was made for (None: plans before 16 Nov)


class Work(BaseModel):
    """A piece of a pass to fly: metres from the pass's entry point `a`."""
    pass_id: int
    from_m: float
    to_m: float


class MissionItem(BaseModel):
    seq: int
    command: int
    frame: int
    params: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    lat: float = 0.0
    lon: float = 0.0
    alt: float = 0.0
    role: str = ""
    work: Optional[int] = None   # index into the sortie's work list


class Sortie(BaseModel):
    """A sortie that has been uploaded to the autopilot (forecast sorties are derived, not stored)."""
    n: int
    status: Literal["uploaded", "flying", "landed"]
    work: list[Work]
    est_s: float
    budget_s: float
    pack_rest_v: Optional[float] = None
    pack_pct: Optional[int] = None
    pack_source: Literal["telemetry", "manual"] = "telemetry"
    mission: list[MissionItem]
    digest: str
    uploaded_at: str
    verified: bool = False
    armed_at: Optional[str] = None
    landed_at: Optional[str] = None
    air_s: float = 0.0
    flights: int = 0
    capture_flights: dict[str, int] = Field(default_factory=dict)   # capture service flight (F03) -> images
    images: int = 0
    triggers: int = 0
    result: Optional[Literal["complete", "partial", "none"]] = None


class Event(BaseModel):
    t: str
    level: Level = "info"
    text: str
    source: Literal["dashboard", "autopilot", "capture"] = "dashboard"


class Job(BaseModel):
    """One field survey: boundary, plan, progress and every sortie flown. Persisted as JSON."""
    schema_version: int = 1
    id: str
    name: str
    created: str
    updated: str
    boundary: list[LatLonT] = Field(default_factory=list)
    params: SurveyParams = Field(default_factory=SurveyParams)
    plan: Optional[Plan] = None
    plan_error: Optional[str] = None
    done_to: dict[int, float] = Field(default_factory=dict)   # pass id -> metres covered from `a`
    sorties: list[Sortie] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    rev: int = 0
