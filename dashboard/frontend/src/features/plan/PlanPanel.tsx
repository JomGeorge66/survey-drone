// Step 2: survey parameters. The server plans; this panel edits the inputs and shows the result.
import { api } from "../../api/http";
import type { SurveyParams } from "../../api/types";
import { Notice, NumberField, Readout, Readouts, Section } from "../../components/ui";
import { metres, minutes } from "../../lib/format";
import { attempt } from "../../state/actions";
import { useStore } from "../../state/store";
import css from "./plan.module.css";

/** The server's yaw offset in words, e.g. "nose 90° left of the direction of travel". */
function headingText(offsetDeg: number): string {
  const a = Math.round(Math.abs(offsetDeg));
  if (a === 180) return "tail first";
  return `nose ${a}° ${offsetDeg < 0 ? "left" : "right"} of the direction of travel`;
}

export function PlanPanel() {
  const job = useStore((s) => s.job);
  const config = useStore((s) => s.config);
  const notice = useStore((s) => s.ui.notices.plan);
  const exposure = useStore((s) => s.live?.capture?.camera_settings?.exposure_time_us ?? null);
  if (!job || !config) return <Section title="Plan">{<p className="muted">Open a survey first.</p>}</Section>;

  const p = job.params;
  const plan = job.plan;
  const locked = job.locked;
  const b = (k: keyof SurveyParams, lo: number, hi: number) => ({
    min: config.param_bounds[k]?.min ?? lo,
    max: config.param_bounds[k]?.max ?? hi,
  });
  const commit = (patch: Partial<SurveyParams>) =>
    void attempt("plan", () => api.setParams({ ...p, ...patch }));

  const exp = exposure ?? config.camera.exposure_us;
  const blurPx = plan ? (p.speed_ms * exp * 1e-6) / (plan.gsd_cm / 100) : null;
  const forecast = job.forecast;
  const totalS = forecast.plan_sorties.reduce((s, x) => s + x.est_s, 0);

  return (
    <>
      {notice && (
        <div className={css.notice}>
          <Notice level={notice.level} items={notice.items}>
            {notice.text}
          </Notice>
        </div>
      )}
      {locked && (
        <div className={css.notice}>
          <Notice>This survey has started, so its plan is fixed. Start a new survey of the field to change it.</Notice>
        </div>
      )}
      <Section title="Flight" id="sec-flight">
        <NumberField id="alt" label="Altitude above home" unit="m" value={p.alt_m} step={1} slider disabled={locked}
          {...b("alt_m", 10, 120)} onCommit={(v) => commit({ alt_m: v })}
          hint={plan ? `${plan.gsd_cm.toFixed(2)} cm per pixel on the ground. 120 m is the legal ceiling.` : "120 m is the legal ceiling."} />
        <NumberField id="speed" label="Survey speed" unit="m/s" value={p.speed_ms} step={0.5} disabled={locked}
          {...b("speed_ms", 1, 10)} onCommit={(v) => commit({ speed_ms: v })}
          hint={blurPx != null ? `Motion blur at ${exp} µs exposure: ${blurPx.toFixed(2)} px (keep under 0.2).` : undefined} />
        <NumberField id="front" label="Front overlap" unit="%" value={p.front_overlap_pct} disabled={locked}
          {...b("front_overlap_pct", 50, 95)} onCommit={(v) => commit({ front_overlap_pct: v })} />
        <NumberField id="side" label="Side overlap" unit="%" value={p.side_overlap_pct} disabled={locked}
          {...b("side_overlap_pct", 40, 90)} onCommit={(v) => commit({ side_overlap_pct: v })} />
      </Section>

      <Section title="Lanes" id="sec-lanes">
        <fieldset className={css.heading} disabled={locked}>
          <legend>Lane direction</legend>
          <label>
            <input type="radio" name="heading" checked={p.heading_deg == null} onChange={() => commit({ heading_deg: null })} />
            Automatic, fewest turns{plan && plan.auto_heading ? ` (${plan.heading_deg.toFixed(0)}°)` : ""}
          </label>
          <label>
            <input type="radio" name="heading" checked={p.heading_deg != null}
              onChange={() => commit({ heading_deg: plan ? Math.round(plan.heading_deg) % 180 : 0 })} />
            Fixed bearing
          </label>
        </fieldset>
        {p.heading_deg != null && (
          <NumberField id="bearing" label="Lane bearing (0 = north, 90 = east)" unit="°" value={p.heading_deg} min={0} max={179}
            slider disabled={locked} onCommit={(v) => commit({ heading_deg: v })} />
        )}
        <NumberField id="leadin" label="Lead-in before the field" unit="m" value={p.lead_in_m} disabled={locked}
          {...b("lead_in_m", 0, 50)} onCommit={(v) => commit({ lead_in_m: v })}
          hint="Straight run so the drone is level and at speed when the camera starts." />
        <NumberField id="overshoot" label="Overshoot after the field" unit="m" value={p.overshoot_m} disabled={locked}
          {...b("overshoot_m", 0, 50)} onCommit={(v) => commit({ overshoot_m: v })} />
        <label className={css.check}>
          <input type="checkbox" checked={p.camera_top_forward} disabled={locked}
            onChange={(e) => commit({ camera_top_forward: e.target.checked })} />
          <span>
            Camera top facing the direction of travel
            <span className="muted"> (Mission Planner's “camera top facing forward”; the drone turns if the camera is turned on its mount)</span>
          </span>
        </label>
      </Section>

      <Section title="Result" id="sec-result">
        {job.plan_error && <Notice level="warning">{job.plan_error}</Notice>}
        {!plan && !job.plan_error && <p className="muted">Draw the boundary to see the plan.</p>}
        {plan && (
          <>
            <Readouts>
              <Readout label="Ground sample" value={plan.gsd_cm.toFixed(2)} unit="cm/px" />
              <Readout label="Footprint" value={`${plan.across_m.toFixed(1)} × ${plan.along_m.toFixed(1)}`} unit="m" />
              <Readout label="Lane spacing" value={plan.spacing_m.toFixed(2)} unit="m" />
              <Readout label="Trigger every" value={plan.trigger_m.toFixed(2)} unit="m" />
              <Readout label="Passes" value={plan.passes.length} />
              <Readout label="Survey line" value={metres(plan.survey_m)} />
              <Readout label="Photos" value={`≈ ${plan.images_est}`} />
              <Readout label="Sorties" value={forecast.plan_sorties.length || "–"} title={totalS ? `${minutes(totalS)} of flying in total` : undefined} />
            </Readouts>
            {plan.yaw_offset_deg !== 0 && (
              <Notice>
                The drone flies every pass turned: {headingText(plan.yaw_offset_deg)}. It turns while it
                crosses to the next lane.
              </Notice>
            )}
            <p className="muted">
              {config.camera.name}: {config.camera.focal_mm} mm, {config.camera.sensor_w_mm} × {config.camera.sensor_h_mm} mm sensor,{" "}
              {config.camera.image_w_px} × {config.camera.image_h_px} px
              {config.camera.mount_yaw_deg ? `, turned ${config.camera.mount_yaw_deg}° on its mount` : ""}. Same
              geometry as Mission Planner's Survey (Grid).
              {config.camera.blocked_px.length > 0 &&
                " Part of the image is the drone itself: it is masked in the photos, and the footprint above is the clear part used for the overlaps."}
            </p>
          </>
        )}
      </Section>
    </>
  );
}
