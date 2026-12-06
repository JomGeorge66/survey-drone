// Operator actions that call the backend and report the outcome in the panel that asked.
import { ApiError, api } from "../api/http";
import type { LatLon } from "../api/types";
import { getState, setNotice, setUi, type Tab } from "./store";

export async function attempt<T>(tab: Tab, fn: () => Promise<T>, success?: string): Promise<T | undefined> {
  try {
    const out = await fn();
    setNotice(tab, success ? { level: "good", text: success } : null);
    return out;
  } catch (e) {
    const err = e instanceof ApiError ? e : new ApiError(String(e), 0);
    const items = err.checks.filter((c) => c.level !== "ok").map((c) => (c.detail ? `${c.label}: ${c.detail}` : c.label));
    setNotice(tab, { level: "critical", text: err.message, items });
    return undefined;
  }
}

export async function saveBoundary(pts: LatLon[]): Promise<boolean> {
  const res = await attempt("field", () => api.setBoundary(pts));
  if (res?.plan_error) setNotice("field", { level: "warning", text: res.plan_error });
  return res !== undefined;
}

export function startDrawing(): void {
  setNotice("field", null);
  setUi({ mapMode: "draw", draft: [], tab: "field" });
}

export function cancelDrawing(): void {
  setUi({ mapMode: "view", draft: [] });
}

export function addVertex(p: LatLon): void {
  setUi({ draft: [...getState().ui.draft, p] });
}

export function undoVertex(): void {
  setUi({ draft: getState().ui.draft.slice(0, -1) });
}

export async function finishDrawing(): Promise<void> {
  const pts = getState().ui.draft;
  if (pts.length < 3) {
    setNotice("field", { level: "warning", text: "Add at least 3 corners before finishing." });
    return;
  }
  if (await saveBoundary(pts)) setUi({ mapMode: "view", draft: [] });
}
