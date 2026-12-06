// Shapes sent by the backend. Mirrors dashboard/backend/surveydash/models.py and the payloads
// built in controller.py (hello_payload / state_payload / job_payload). Keep them in step.

export type LatLon = [number, number];
export type Level = "info" | "good" | "warning" | "critical";
export type PromptLevel = Level | "action";
export type CheckLevel = "ok" | "warn" | "block";

export interface SurveyParams {
  alt_m: number;
  front_overlap_pct: number;
  side_overlap_pct: number;
  speed_ms: number;
  lead_in_m: number;
  overshoot_m: number;
  heading_deg: number | null;
  camera_top_forward: boolean;
}

export interface SurveyPass {
  id: number;
  lane: number;
  a: LatLon;
  b: LatLon;
  length_m: number;
  bearing_deg: number;
  shots: number;
}

export interface Plan {
  origin: LatLon;
  heading_deg: number;
  auto_heading: boolean;
  gsd_cm: number;
  across_m: number;
  along_m: number;
  spacing_m: number;
  trigger_m: number;
  area_m2: number;
  perimeter_m: number;
  passes: SurveyPass[];
  survey_m: number;
  images_est: number;
  /** The drone's heading on the passes minus the direction of travel (+ = nose to the right); 0 = nose first. */
  yaw_offset_deg: number;
  /** Camera profile the plan was made for (null: plans made before 16 Nov). */
  camera: string | null;
}

export interface Work {
  pass_id: number;
  from_m: number;
  to_m: number;
}

export interface Sortie {
  n: number;
  status: "uploaded" | "flying" | "landed";
  work: Work[];
  est_s: number;
  budget_s: number;
  pack_rest_v: number | null;
  pack_pct: number | null;
  pack_source: "telemetry" | "manual";
  digest: string;
  mission_items: number;
  uploaded_at: string;
  verified: boolean;
  armed_at: string | null;
  landed_at: string | null;
  air_s: number;
  flights: number;
  capture_flights: Record<string, number>;
  images: number;
  triggers: number;
  result: "complete" | "partial" | "none" | null;
}

/** A sortie in the plan: the uploaded/flying one, the next to upload, or a forecast. */
export interface PlanSortie {
  n: number;
  status: "uploaded" | "flying" | "next" | "forecast";
  work: Work[];
  est_s: number;
  budget_s: number;
  dist_m: number;
  passes: number;
}

export interface Forecast {
  next: { n: number; total: number; work: Work[]; passes: number; est_s: number; budget_s: number; dist_m: number } | null;
  plan_sorties: PlanSortie[];
  error: string | null;
  first_insufficient: boolean;
  total?: number;
}

export interface LogEvent {
  t: string;
  level: Level;
  text: string;
  source: "dashboard" | "autopilot" | "capture";
}

export interface Job {
  id: string;
  name: string;
  created: string;
  updated: string;
  boundary: LatLon[];
  params: SurveyParams;
  plan: Plan | null;
  plan_error: string | null;
  done_to: Record<string, number>;
  sorties: Sortie[];
  rev: number;
  locked: boolean;
  forecast: Forecast;
  events: LogEvent[];
}

export interface JobSummary {
  id: string;
  name: string;
  created: string;
  updated: string;
  area_m2: number | null;
  passes: number;
  passes_done: number;
  sorties: number;
}

export interface Vehicle {
  connected: boolean;
  hb_age_s: number;
  sysid: number;
  armed: boolean;
  mode: string;
  lat: number | null;
  lon: number | null;
  alt_rel: number;
  alt_msl: number;
  heading: number;
  groundspeed: number;
  gps_fix: number;
  sats: number;
  hdop: number;
  batt_v: number;
  batt_a: number;
  batt_mah: number;
  rest_v: number | null;
  home: [number, number, number] | null;
  mission_seq: number;
  mission_total: number | null;
  mission_state: number | null;
  landed_state: number;
  link_error: string | null;
  pos_age_s: number | null;
}

export interface CaptureStatus {
  reachable: boolean;
  error?: string | null;
  camera_ok?: boolean;
  camera_error?: string | null;
  camera_settings?: { exposure_time_us?: number | null } | null;
  recording?: boolean;
  flight?: string | null;
  flight_images?: number;
  next_panel_tag?: string;
  free_gb?: number;
  writer_errors?: number;
  writer_last_error?: string | null;
  flight_pre_panel?: boolean | null;
  fc_camera?: { cam1_type: number | null; panel_rc: number | null; panel_rc_option: number | null } | null;
  /** capture session folder on the Jetson, e.g. 2026-11-10_FLD-002 */
  session?: string | null;
  /** survey the current session belongs to (null = filed by GPS) */
  survey_id?: string | null;
  /** survey the dashboard last sent (POST /session/survey) */
  survey_set?: string | null;
}

/** A pop-up warning from the backend (controller.alert). Shown once per id. */
export interface Alert {
  id: string;
  level: Level;
  title: string;
  detail: string;
  t: string;
}

export interface Check {
  id: string;
  level: CheckLevel;
  label: string;
  detail: string;
}

export interface Prompt {
  level: PromptLevel;
  title: string;
  detail: string;
  step: "field" | "plan" | "fly";
}

export interface LiveState {
  type: "state";
  t: number;
  vehicle: Vehicle;
  battery: { rest_v: number | null; rest_pct: number | null; source: "telemetry" | "manual" | null; usable_s: number | null; age_s: number | null };
  capture: CaptureStatus | null;
  progress: { done_to: Record<string, number>; work_index: number | null; sortie: number | null; triggers: number };
  fc: { digest: string | null; matches: boolean | null; busy: boolean; uploading: boolean };
  alerts: Alert[];
  prompt: Prompt;
  checks: Check[];
}

export interface ParamBound {
  min: number | null;
  max: number | null;
}

export interface PublicConfig {
  version: string;
  camera: {
    profile: string; name: string; focal_mm: number; sensor_w_mm: number; sensor_h_mm: number;
    image_w_px: number; image_h_px: number; exposure_us: number;
    /** Image parts the drone covers, [x0, y0, x1, y1] px: masked in the photos, left out of the overlaps. */
    blocked_px: number[][];
    /** Where the image's top edge points, clockwise from the drone's nose: 0 = forward, 90 = the drone's right. */
    mount_yaw_deg: number;
  };
  survey_defaults: SurveyParams;
  param_bounds: Record<string, ParamBound>;
  limits: { max_area_ha: number; max_home_distance_m: number };
  battery: { cells: number; chemistry: string; min_start_pct: number };
  energy: { full_pack_min: number; source: string; note: string; rows: number; reserve_pct: number };
  mavlink: { connection: string; system_id: number };
  capture_url: string | null;
}

export type ServerMessage =
  | { type: "hello"; config: PublicConfig; job: Job | null; jobs: JobSummary[]; log: LogEvent[]; state: LiveState }
  | LiveState
  | { type: "job"; job: Job | null; jobs: JobSummary[] }
  | { type: "event"; event: LogEvent };
