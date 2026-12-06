// Every pass with its coverage. The operator can correct coverage by hand (disarmed only), e.g. if
// photos were found missing on the Jetson; it is logged as an operator change.
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api/http";
import { sortieColor } from "../../lib/sortieColors";
import { attempt } from "../../state/actions";
import { useStore } from "../../state/store";
import css from "./fly.module.css";

export function PassTable() {
  const job = useStore((s) => s.job)!;
  const doneLive = useStore((s) => s.live?.progress.done_to);
  const armed = useStore((s) => s.live?.vehicle.armed ?? false);
  const [arming, setArming] = useState<string | null>(null);
  const done = doneLive ?? job.done_to;
  const plan = job.plan!;
  const sortieOf = useMemo(() => {
    const m = new Map<number, number>();
    for (const s of job.forecast.plan_sorties) for (const w of s.work) if (!m.has(w.pass_id)) m.set(w.pass_id, s.n);
    return m;
  }, [job.forecast.plan_sorties]);

  useEffect(() => {
    if (!arming) return;
    const t = window.setTimeout(() => setArming(null), 4000);
    return () => window.clearTimeout(t);
  }, [arming]);

  const covered = plan.passes.filter((p) => (done[String(p.id)] ?? 0) >= p.length_m - 1).length;

  return (
    <details className={css.passes}>
      <summary>
        <span className={css.passesTitle}>Passes</span>
        <span className="muted num">
          {covered} of {plan.passes.length} covered
        </span>
      </summary>
      <div className={css.tableWrap}>
        <table className={css.table}>
          <thead>
            <tr>
              <th scope="col">Pass</th>
              <th scope="col">Length</th>
              <th scope="col">Covered</th>
              <th scope="col">Sortie</th>
              <th scope="col">
                <span className="sr-only">Correct</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {plan.passes.map((p) => {
              const d = Math.min(done[String(p.id)] ?? 0, p.length_m);
              const full = d >= p.length_m - 1;
              const n = sortieOf.get(p.id);
              const key = `${p.id}:${full ? "undo" : "done"}`;
              return (
                <tr key={p.id}>
                  <td className="num">{p.id + 1}</td>
                  <td className="num">{Math.round(p.length_m)} m</td>
                  <td>
                    <div className={css.cover} title={`${Math.round(d)} of ${Math.round(p.length_m)} m`}>
                      <div style={{ width: `${(d / p.length_m) * 100}%` }} />
                    </div>
                  </td>
                  <td>{n ? <span className={css.swatchSmall} style={{ background: sortieColor(n) }}>S{n}</span> : full ? "done" : "–"}</td>
                  <td>
                    <button type="button" className={css.linkBtn} disabled={armed}
                      onClick={() => {
                        if (arming !== key) return setArming(key);
                        setArming(null);
                        void attempt("fly", () => api.markPass(p.id, !full));
                      }}>
                      {arming === key ? "Confirm" : full ? "Mark not covered" : "Mark covered"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </details>
  );
}
