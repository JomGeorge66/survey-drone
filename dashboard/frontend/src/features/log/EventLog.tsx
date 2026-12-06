// Everything that happened, newest first: dashboard events, autopilot and capture-service messages.
import { useMemo, useState } from "react";
import { Icon, LEVEL_ICON } from "../../components/Icon";
import type { LogEvent } from "../../api/types";
import { clock } from "../../lib/format";
import { useStore } from "../../state/store";
import css from "./log.module.css";

const SOURCES: Record<LogEvent["source"], string> = { dashboard: "DASH", autopilot: "FC", capture: "CAM" };
type Filter = "all" | LogEvent["source"];

export function EventLog() {
  const log = useStore((s) => s.log);
  const [filter, setFilter] = useState<Filter>("all");
  const rows = useMemo(() => log.filter((e) => filter === "all" || e.source === filter).slice(-150).reverse(), [log, filter]);
  return (
    <details className={css.log} open>
      <summary className={css.head}>
        <span className={css.title}>Log</span>
        <span className={css.filters} onClick={(e) => e.preventDefault()}>
          {(["all", "dashboard", "autopilot", "capture"] as Filter[]).map((f) => (
            <button key={f} type="button" aria-pressed={filter === f} onClick={() => setFilter(f)}>
              {f === "all" ? "All" : SOURCES[f]}
            </button>
          ))}
        </span>
      </summary>
      <ol className={css.list} aria-live="off">
        {rows.length === 0 && <li className={css.empty}>Nothing yet.</li>}
        {rows.map((e, i) => (
          <li key={`${e.t}-${i}-${e.text}`} className={css.row} data-level={e.level}>
            <span className={css.time}>{clock(e.t)}</span>
            <span className={css.src}>{SOURCES[e.source]}</span>
            <span className={css.icon}>
              <Icon name={LEVEL_ICON[e.level] ?? "info"} size={13} />
            </span>
            <span className={css.text}>{e.text}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
