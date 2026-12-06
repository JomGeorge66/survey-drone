// The pack on the drone: resting charge, what it can fly, and where the endurance figure comes from.
import { useState } from "react";
import { api } from "../../api/http";
import { Button, Pill, Readout, Readouts, Row, Section } from "../../components/ui";
import { minutes } from "../../lib/format";
import { attempt } from "../../state/actions";
import { useStore } from "../../state/store";
import css from "./fly.module.css";

export function PackSection() {
  const b = useStore((s) => s.live?.battery);
  const cfg = useStore((s) => s.config);
  const armed = useStore((s) => s.live?.vehicle.armed ?? false);
  const [volts, setVolts] = useState("");
  if (!cfg) return null;
  const e = cfg.energy;
  const fullS = e.full_pack_min * 60 * (1 - e.reserve_pct / 100);
  const pct = b?.rest_pct ?? null;

  return (
    <Section title="Pack" id="sec-pack">
      <Readouts>
        <Readout label="Resting voltage" value={b?.rest_v != null ? b.rest_v.toFixed(2) : "–"} unit="V"
          title={b?.source === "manual" ? "Entered from a meter" : "Disarmed, under 1.5 A"} />
        <Readout label={armed ? "Charge at takeoff" : "Charge"} value={pct != null ? `~${pct}` : "–"} unit="%" />
        <Readout label="Flying left" value={b?.usable_s != null ? minutes(b.usable_s) : "–"} title={`Down to the ${e.reserve_pct} % reserve`} />
        <Readout label="Full pack" value={minutes(fullS)} title={`${e.full_pack_min} min to empty, less the ${e.reserve_pct} % reserve`} />
      </Readouts>
      <ChargeMeter pct={pct} reserve={e.reserve_pct} minStart={cfg.battery.min_start_pct} />
      <Row>
        {e.source === "flight-log" ? (
          <Pill level="ok">Flight time from {e.rows} logged flights</Pill>
        ) : (
          <Pill level="warn" title={e.note}>Flight time is a placeholder: {e.full_pack_min} min per pack</Pill>
        )}
        <span className="muted">
          {cfg.battery.cells}S {cfg.battery.chemistry === "liion" ? "Li-ion" : "LiPo"}
          {b?.source === "manual" ? " · meter reading" : b?.age_s != null ? ` · read ${Math.round(b.age_s)} s ago` : ""}
        </span>
      </Row>
      <details className={css.manual}>
        <summary>Enter a meter reading</summary>
        <p className="muted">Use this only if telemetry has no voltage. Measure the pack at rest, then enter the total.</p>
        <Row>
          <label htmlFor="meter-v" className="sr-only">
            Pack voltage
          </label>
          <input id="meter-v" type="number" step="0.01" min="1" placeholder={`${(cfg.battery.cells * 4.2).toFixed(1)}`} value={volts}
            onChange={(ev) => setVolts(ev.target.value)} style={{ width: 90 }} disabled={armed} />
          <span className="muted">V</span>
          <Button small variant="primary" disabled={armed || !Number(volts)}
            onClick={() => void attempt("fly", () => api.setManualVoltage(Number(volts)), `Using ${Number(volts).toFixed(2)} V for this pack.`)}>
            Use
          </Button>
          {b?.source === "manual" && (
            <Button small variant="ghost" onClick={() => void attempt("fly", () => api.setManualVoltage(null))}>
              Back to telemetry
            </Button>
          )}
        </Row>
      </details>
    </Section>
  );
}

/** Charge bar with the reserve and the minimum-to-start marked. */
function ChargeMeter({ pct, reserve, minStart }: { pct: number | null; reserve: number; minStart: number }) {
  const tone = pct == null ? "off" : pct < minStart ? "warn" : "ok";
  return (
    <div className={css.meter} data-tone={tone} role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct ?? undefined}
      aria-label="Pack charge">
      <div className={css.meterFill} style={{ width: `${pct ?? 0}%` }} />
      <div className={css.meterMark} style={{ left: `${reserve}%` }} title={`Reserve ${reserve} %`}>
        <span>reserve</span>
      </div>
      <div className={css.meterMark} style={{ left: `${minStart}%` }} title={`Minimum to start a sortie ${minStart} %`}>
        <span>start</span>
      </div>
    </div>
  );
}
