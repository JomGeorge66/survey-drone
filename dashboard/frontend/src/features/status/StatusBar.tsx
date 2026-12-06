// The header: survey name and the vehicle's vital signs, each as a labelled cell with a state.
import { useState } from "react";
import { Icon } from "../../components/Icon";
import { GPS_FIX, clock, fixed } from "../../lib/format";
import { NEXT_THEME, applyTheme, loadTheme, type ThemeChoice } from "../../lib/theme";
import { useStore } from "../../state/store";
import { useStale } from "../../state/useStale";
import css from "./status.module.css";

type Tone = "ok" | "warn" | "crit" | "off";

function Cell({ label, value, tone, title }: { label: string; value: React.ReactNode; tone: Tone; title?: string }) {
  return (
    <div className={css.cell} data-tone={tone} title={title}>
      <span className={css.cellLabel}>
        <span className={css.dot} aria-hidden="true" />
        {label}
      </span>
      <span className={css.cellValue}>{value}</span>
    </div>
  );
}

export function StatusBar() {
  const name = useStore((s) => s.job?.name);
  const live = useStore((s) => s.live);
  const minStart = useStore((s) => s.config?.battery.min_start_pct ?? 40);
  const stale = useStale();
  const [theme, setTheme] = useState<ThemeChoice>(loadTheme);
  const v = live?.vehicle;
  const b = live?.battery;
  const cap = live?.capture;
  const off = stale === "server";

  const link: [Tone, string] = off ? ["off", "–"] : v?.connected ? ["ok", `sysid ${v.sysid}`] : ["crit", "no heartbeat"];
  const mode: [Tone, string] = off || !v?.connected ? ["off", "–"] : [v.armed ? "crit" : "ok", `${v.mode} · ${v.armed ? "ARMED" : "disarmed"}`];
  const gps: [Tone, string] = off || !v?.connected ? ["off", "–"] : [v.gps_fix >= 3 ? "ok" : "warn", `${GPS_FIX[v.gps_fix] ?? v.gps_fix} · ${v.sats} sats`];
  const pack: [Tone, string] =
    off ? ["off", "–"]
      : v?.armed ? ["ok", `${fixed(v.batt_v, 1)} V in flight`]
      : !b || b.rest_v == null ? ["off", "measuring"]
      : [(b.rest_pct ?? 0) < minStart ? "warn" : "ok", `${b.rest_v.toFixed(1)} V · ~${b.rest_pct ?? "?"} %${b.source === "manual" ? " (meter)" : ""}`];
  const camera: [Tone, string] =
    off || !cap ? ["off", cap === null ? "not configured" : "–"]
      : !cap.reachable ? ["warn", "unreachable"]
      : !cap.camera_ok ? ["crit", "not working"]
      : ["ok", cap.recording ? `${cap.flight} · ${cap.flight_images ?? 0} img` : `ready · ${Math.round(cap.free_gb ?? 0)} GB`];

  const cycleTheme = () => {
    const t = NEXT_THEME[theme];
    applyTheme(t);
    setTheme(t);
  };

  return (
    <header className={css.bar}>
      <div className={css.brand}>
        <svg viewBox="0 0 32 32" width="26" height="26" aria-hidden="true">
          <rect width="32" height="32" rx="6" fill="currentColor" />
          <path d="M7 10h18M7 16h18M7 22h18" stroke="#e8c547" strokeWidth="3" strokeLinecap="round" />
        </svg>
        <div className={css.titles}>
          <span className={css.app}>Paddy Survey</span>
          <span className={css.job}>{name ?? "No survey open"}</span>
        </div>
      </div>
      <div className={css.cells}>
        <Cell label="Link" value={link[1]} tone={link[0]} title={v?.link_error ?? undefined} />
        <Cell label="Mode" value={mode[1]} tone={mode[0]} />
        <Cell label="GPS" value={gps[1]} tone={gps[0]} />
        <Cell label="Pack" value={pack[1]} tone={pack[0]} title="Resting voltage, disarmed and below 1.5 A. Never ArduPilot's battery %." />
        <Cell label="Camera" value={camera[1]} tone={camera[0]}
              title={cap?.reachable && cap.session ? `Photos go to ${cap.session} on the Jetson` : undefined} />
        <button type="button" className={css.theme} onClick={cycleTheme} title={`Theme: ${theme}. Click to change.`}>
          <Icon name={theme === "dark" ? "moon" : theme === "light" ? "sun" : "auto"} />
          <span className="sr-only">Theme {theme}</span>
        </button>
      </div>
      {stale === "server" && (
        <div className={css.banner} role="alert">
          <Icon name="stop" />
          No data from the dashboard server since {live ? clock(new Date(live.t * 1000).toISOString()) : "start-up"}. The
          screen is frozen; check that python -m surveydash is running.
        </div>
      )}
    </header>
  );
}
