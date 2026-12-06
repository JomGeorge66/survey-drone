// Live view of the sortie in the air: which pass, how far along it, photos against triggers.
import { Readout, Readouts, Section } from "../../components/ui";
import { sortieColor } from "../../lib/sortieColors";
import { useStore } from "../../state/store";
import css from "./fly.module.css";

export function FlightProgress() {
  const job = useStore((s) => s.job)!;
  const progress = useStore((s) => s.live?.progress);
  const v = useStore((s) => s.live?.vehicle);
  const cap = useStore((s) => s.live?.capture);
  const sortie = job.sorties.find((s) => s.n === progress?.sortie);
  if (!sortie || !progress || !v) return null;
  const idx = progress.work_index;
  const w = idx != null ? sortie.work[idx] : null;
  const done = w ? progress.done_to[String(w.pass_id)] ?? 0 : 0;
  const frac = w ? Math.max(0, Math.min(1, (done - w.from_m) / Math.max(1, w.to_m - w.from_m))) : 0;
  const photos = cap?.reachable && cap.recording ? (cap.flight_images ?? 0) : null;
  // the capture service is polled every 2 s and writes each TIFF before counting it, so allow some lag
  const mismatch = photos != null && progress.triggers > 0 && Math.abs(photos - progress.triggers) > Math.max(6, 0.05 * progress.triggers);

  return (
    <Section title={`Sortie ${sortie.n} in the air`} id="sec-progress">
      <div className={css.passLine}>
        <span className={css.swatch} style={{ background: sortieColor(sortie.n) }}>S{sortie.n}</span>
        <div className={css.passText}>
          {w ? (
            <>
              <strong>Pass {idx! + 1} of {sortie.work.length}</strong>
              <span className="muted"> · field pass {w.pass_id + 1} · {Math.round(Math.max(0, done - w.from_m))} of {Math.round(w.to_m - w.from_m)} m</span>
            </>
          ) : (
            <strong>{v.mode === "AUTO" ? "Between passes" : `${v.mode}: camera passes paused`}</strong>
          )}
        </div>
      </div>
      <div className={css.track} aria-label="Progress along this pass" role="progressbar" aria-valuenow={Math.round(frac * 100)}
        aria-valuemin={0} aria-valuemax={100}>
        <div style={{ width: `${frac * 100}%`, background: sortieColor(sortie.n) }} />
      </div>
      <Readouts>
        <Readout label="Altitude" value={v.alt_rel.toFixed(1)} unit="m" />
        <Readout label="Ground speed" value={v.groundspeed.toFixed(1)} unit="m/s" />
        <Readout label="Photos saved" value={photos ?? "–"} title="From the capture service" />
        <Readout label="Triggers sent" value={progress.triggers} title="CAMERA_FEEDBACK from the autopilot" />
      </Readouts>
      {mismatch && <p className={css.err}>Photos saved are falling behind the triggers. Check the capture service.</p>}
    </Section>
  );
}
