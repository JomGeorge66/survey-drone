// REST calls. Every command the UI can give the backend is here; refusals come back as
// HTTP 409 with a message and the checks that failed, and are thrown as ApiError.
import type { Check, LatLon, SurveyParams } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly checks: Check[] = [],
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The dashboard server is not reachable.", 0);
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!res.ok) {
    const d = (data ?? {}) as { message?: string; detail?: unknown; checks?: Check[] };
    const message = d.message ?? (typeof d.detail === "string" ? d.detail : validationMessage(d.detail)) ?? `HTTP ${res.status}`;
    throw new ApiError(message, res.status, d.checks ?? []);
  }
  return data as T;
}

/** FastAPI 422 bodies list each invalid field; turn the first into a sentence. */
function validationMessage(detail: unknown): string | undefined {
  if (!Array.isArray(detail) || !detail.length) return undefined;
  const first = detail[0] as { loc?: unknown[]; msg?: string };
  const field = first.loc?.[first.loc.length - 1];
  return `${field ? `${String(field).replace(/_/g, " ")}: ` : ""}${first.msg ?? "invalid value"}`;
}

export const api = {
  createJob: (name: string, boundary?: LatLon[]) => request<{ id: string }>("POST", "/api/jobs", { name, boundary }),
  activateJob: (id: string) => request<{ id: string }>("POST", `/api/jobs/${encodeURIComponent(id)}/activate`),
  rename: (name: string) => request("PUT", "/api/job/name", { name }),
  setBoundary: (boundary: LatLon[]) =>
    request<{ plan_error: string | null; passes: number }>("PUT", "/api/job/boundary", { boundary }),
  setParams: (params: SurveyParams) =>
    request<{ plan_error: string | null; passes: number }>("PUT", "/api/job/params", params),
  markPass: (id: number, covered: boolean) => request("POST", `/api/job/passes/${id}`, { covered }),
  setManualVoltage: (rest_v: number | null) => request("PUT", "/api/battery/manual", { rest_v }),
  upload: (expected_n?: number) =>
    request<{ n: number; items: number; digest: string; verified: boolean }>("POST", "/api/job/upload", { expected_n }),
  verify: () => request<{ matches: boolean | null }>("POST", "/api/job/verify"),
};

export const downloads = {
  sortie: (n: number) => `/api/job/sorties/${n}/mission.waypoints`,
  nextSortie: "/api/job/next/mission.waypoints",
  geojson: "/api/job/export.geojson",
  poly: "/api/job/boundary.poly",
};
