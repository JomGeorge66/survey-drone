// Every sortie of the survey: flown, on the autopilot, next and forecast, each with its colour and number.
import type { PlanSortie, Sortie } from "../../api/types";
import { Pill, Section } from "../../components/ui";
import { clock, minutes } from "../../lib/format";
import { sortieColor } from "../../lib/sortieColors";
import { setUi, useStore } from "../../state/store";
import css from "./fly.module.css";

type Row = { n: number; flown?: Sortie; planned?: PlanSortie };

export function SortieList() {
  const job = useStore((s) => s.job)!;
  const fc = useStore((s) => s.live?.fc);
  const highlight = useStore((s) => s.ui.highlightSortie);
  const forecast = job.forecast;
  const rows: Row[] = [
    ...job.sorties.filter((s) => s.status === "landed").map((s) => ({ n: s.n, flown: s })),
    ...forecast.plan_sorties.map((p) => ({ n: p.n, planned: p, flown: job.sorties.find((s) => s.n === p.n && s.status !== "landed") })),
  ];
  const remaining = forecast.plan_sorties.reduce((t, s) => t + s.est_s, 0);
  return (
    <Section title="Sorties" id="sec-sorties"
      actions={remaining > 0 && <span className="muted num">{minutes(remaining, 0)} to go</span>}>
      {forecast.error && <p className={css.err}>{forecast.error}</p>}
      {rows.length === 0 && <p className="muted">No sorties yet.</p>}
      <ol className={css.sorties} onMouseLeave={() => setUi({ highlightSortie: null })}>
        {rows.map((r) => (
          <li key={`${r.n}-${r.planned?.status ?? r.flown?.status}`}
            className={css.sortie}
            data-active={highlight === r.n || undefined}
            tabIndex={0}
            onMouseEnter={() => setUi({ highlightSortie: r.n })}
            onFocus={() => setUi({ highlightSortie: r.n })}
            onBlur={() => setUi({ highlightSortie: null })}>
            <span className={css.swatch} style={{ background: sortieColor(r.n) }}>S{r.n}</span>
            <div className={css.sortieBody}>
              <div className={css.sortieHead}>
                <StatusPill row={r} matches={fc?.matches ?? null} />
                <span className="muted num">{detail(r)}</span>
              </div>
              {r.planned && <Budget est={r.planned.est_s} budget={r.planned.budget_s} />}
              {r.flown && (r.flown.status !== "uploaded" || r.flown.flights > 0) && (
                <div className={css.sortieMeta}>
                  {r.flown.air_s > 0 && <span>{minutes(r.flown.air_s)} in the air</span>}
                  <span>{r.flown.images} photos</span>
                  {r.flown.triggers > 0 && <span>{r.flown.triggers} triggers</span>}
                  {r.flown.landed_at && <span>landed {clock(r.flown.landed_at)}</span>}
                </div>
              )}
              {r.flown && r.flown.status === "uploaded" && (
                <div className={css.sortieMeta}>
                  <span className="num">mission {r.flown.digest}</span>
                  <span>{r.flown.mission_items} items</span>
                  <span>uploaded {clock(r.flown.uploaded_at)}</span>
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </Section>
  );
}

function detail(r: Row): string {
  const p = r.planned;
  if (p) return `${p.passes} pass${p.passes === 1 ? "" : "es"} · ${minutes(p.est_s)} of ${minutes(p.budget_s)}`;
  const f = r.flown!;
  const n = new Set(f.work.map((w) => w.pass_id)).size;
  return `${n} pass${n === 1 ? "" : "es"}`;
}

function StatusPill({ row, matches }: { row: Row; matches: boolean | null }) {
  const f = row.flown;
  const status = row.planned?.status ?? f?.status;
  if (status === "landed" && f) {
    if (f.result === "complete") return <Pill level="ok">Done</Pill>;
    if (f.result === "partial") return <Pill level="warn">Partly flown</Pill>;
    return <Pill level="block">Nothing covered</Pill>;
  }
  if (status === "flying") return <Pill level="accent" icon="next">Flying</Pill>;
  if (status === "uploaded") {
    if (matches === false || (f && !f.verified)) return <Pill level="block">Not on the autopilot</Pill>;
    if (matches === null) return <Pill icon="refresh">Checking</Pill>;
    return <Pill level="accent" icon="check">On the autopilot</Pill>;
  }
  if (status === "next") return <Pill icon="upload">Next to upload</Pill>;
  return <Pill icon={false}>Forecast</Pill>;
}

/** Estimated time against the pack's budget. */
function Budget({ est, budget }: { est: number; budget: number }) {
  const f = budget > 0 ? Math.min(1, est / budget) : 0;
  return (
    <div className={css.budget} title={`${minutes(est)} estimated, ${minutes(budget)} available`}>
      <div style={{ width: `${f * 100}%` }} />
    </div>
  );
}
