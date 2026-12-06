// The UI's single store: what the server last told us, plus a few view settings.
// Components read it with useStore(selector) and never keep server state of their own.
import { useSyncExternalStore } from "react";
import type { Job, JobSummary, LatLon, LiveState, LogEvent, PublicConfig, ServerMessage } from "../api/types";
import type { SocketStatus } from "../api/socket";

export type Tab = "field" | "plan" | "fly";
export type MapMode = "view" | "draw" | "edit";

export interface UiNotice {
  level: "info" | "good" | "warning" | "critical";
  text: string;
  items?: string[];
}

export interface UiState {
  tab: Tab;
  notices: Partial<Record<Tab, UiNotice>>;
  mapMode: MapMode;
  draft: LatLon[];
  highlightSortie: number | null;
  follow: boolean;
  showFootprints: boolean;
  basemap: "satellite" | "streets";
  /** Pop-up alerts already acknowledged in this browser tab. */
  dismissedAlerts: string[];
}

export interface AppState {
  socket: SocketStatus;
  lastStateAt: number;
  config: PublicConfig | null;
  job: Job | null;
  jobs: JobSummary[];
  live: LiveState | null;
  log: LogEvent[];
  ui: UiState;
}

const LOG_MAX = 300;

let state: AppState = {
  socket: "connecting",
  lastStateAt: 0,
  config: null,
  job: null,
  jobs: [],
  live: null,
  log: [],
  ui: {
    tab: "fly",
    notices: {},
    mapMode: "view",
    draft: [],
    highlightSortie: null,
    follow: false,
    showFootprints: false,
    basemap: "satellite",
    dismissedAlerts: [],
  },
};

const listeners = new Set<() => void>();

export function getState(): AppState {
  return state;
}

export function setState(patch: Partial<AppState>): void {
  state = { ...state, ...patch };
  listeners.forEach((l) => l());
}

export function setUi(patch: Partial<UiState>): void {
  setState({ ui: { ...state.ui, ...patch } });
}

export function setNotice(tab: Tab, notice: UiNotice | null): void {
  const notices = { ...state.ui.notices };
  if (notice) notices[tab] = notice;
  else delete notices[tab];
  setUi({ notices });
}

export function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

/**
 * Select a slice. Return stored references or primitives, never a freshly built object or array
 * (`s => [a, b]`, `s => x ?? []`): useSyncExternalStore would see a new value on every read and
 * re-render until React gives up (error #185).
 */
export function useStore<T>(selector: (s: AppState) => T): T {
  return useSyncExternalStore(subscribe, () => selector(state));
}

export function applyServerMessage(m: ServerMessage): void {
  switch (m.type) {
    case "hello":
      setState({
        config: m.config,
        job: m.job,
        jobs: m.jobs,
        log: m.log.slice(-LOG_MAX),
        live: m.state,
        lastStateAt: Date.now(),
        ui: { ...state.ui, tab: state.ui.tab === "fly" && !m.job?.boundary.length ? "field" : state.ui.tab },
      });
      break;
    case "state":
      setState({ live: m, lastStateAt: Date.now() });
      break;
    case "job":
      setState({ job: m.job, jobs: m.jobs });
      break;
    case "event":
      setState({ log: [...state.log, m.event].slice(-LOG_MAX) });
      break;
  }
}

/** Live data older than this is shown as stale rather than as current. */
export const STALE_MS = 2500;
