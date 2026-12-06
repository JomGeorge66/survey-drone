// Step 1: which survey, and the field boundary (draw, edit, import, clear).
import { useEffect, useRef, useState } from "react";
import { api, downloads } from "../../api/http";
import { Button, ConfirmBar, Notice, Readout, Readouts, Row, Section } from "../../components/ui";
import { ImportError, parseBoundary } from "../../lib/boundaryImport";
import { area, dateTime, metres } from "../../lib/format";
import { polygonAreaM2 } from "../../lib/geo";
import { attempt, saveBoundary, startDrawing } from "../../state/actions";
import { setNotice, setUi, useStore } from "../../state/store";
import css from "./field.module.css";

export function FieldPanel() {
  const job = useStore((s) => s.job);
  const notice = useStore((s) => s.ui.notices.field);
  const mode = useStore((s) => s.ui.mapMode);
  return (
    <>
      {notice && (
        <div className={css.notice}>
          <Notice level={notice.level} items={notice.items}>
            {notice.text}
          </Notice>
        </div>
      )}
      <SurveySection />
      {job && <BoundarySection mode={mode} />}
      <SavedSurveys />
    </>
  );
}

function SurveySection() {
  const job = useStore((s) => s.job);
  const [name, setName] = useState(job?.name ?? "");
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");
  const [copy, setCopy] = useState(true);
  useEffect(() => setName(job?.name ?? ""), [job?.name]);

  const create = async () => {
    const boundary = copy && job && job.boundary.length >= 3 ? job.boundary : undefined;
    const ok = await attempt("field", () => api.createJob(newName.trim(), boundary), "New survey created.");
    if (ok) {
      setCreating(false);
      setNewName("");
      if (!boundary) startDrawing();
    }
  };

  return (
    <Section title="Survey" id="sec-survey">
      {job ? (
        <div className={css.nameRow}>
          <label htmlFor="survey-name" className="sr-only">
            Survey name
          </label>
          <input
            id="survey-name"
            type="text"
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
            onBlur={() => name.trim() && name !== job.name && void attempt("field", () => api.rename(name))}
            onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
          />
          <span className="muted">Started {dateTime(job.created)}</span>
        </div>
      ) : (
        <p className="muted">No survey is open. Start one for the field you are standing in.</p>
      )}
      {creating ? (
        <div className={css.create}>
          <label htmlFor="new-name">Name</label>
          <input id="new-name" type="text" placeholder="e.g. North paddy, east block" value={newName} maxLength={80}
                 onChange={(e) => setNewName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void create()} autoFocus />
          {job && job.boundary.length >= 3 && (
            <label className={css.check}>
              <input type="checkbox" checked={copy} onChange={(e) => setCopy(e.target.checked)} />
              Use this survey's boundary (same field, new visit)
            </label>
          )}
          <Row>
            <Button variant="primary" icon="plus" onClick={() => void create()}>
              Create survey
            </Button>
            <Button variant="ghost" onClick={() => setCreating(false)}>
              Cancel
            </Button>
          </Row>
        </div>
      ) : (
        <Row>
          <Button icon="plus" onClick={() => setCreating(true)} variant={job ? "secondary" : "primary"}>
            New survey
          </Button>
        </Row>
      )}
    </Section>
  );
}

function BoundarySection({ mode }: { mode: string }) {
  const job = useStore((s) => s.job)!;
  const draft = useStore((s) => s.ui.draft);
  const [confirmClear, setConfirmClear] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const has = job.boundary.length >= 3;
  const locked = job.locked;

  const onFile = async (f: File | undefined) => {
    if (!f) return;
    try {
      const pts = parseBoundary(f.name, await f.text());
      if (await saveBoundary(pts)) setNotice("field", { level: "good", text: `Imported ${pts.length} corners from ${f.name}.` });
    } catch (e) {
      setNotice("field", { level: "critical", text: e instanceof ImportError ? e.message : `Could not read ${f.name}.` });
    } finally {
      if (file.current) file.current.value = "";
    }
  };

  const drawing = mode === "draw";
  const corners = drawing ? draft.length : job.boundary.length;
  const a = drawing ? polygonAreaM2(draft) : (job.plan?.area_m2 ?? polygonAreaM2(job.boundary));

  return (
    <Section
      title="Boundary"
      id="sec-boundary"
      actions={has && !drawing && <a className={css.link} href={downloads.poly}>Save .poly</a>}
    >
      <Readouts>
        <Readout label="Corners" value={corners || "–"} />
        <Readout label="Area" value={corners >= 3 ? (a / 1e4).toFixed(2) : "–"} unit="ha" title={corners >= 3 ? area(a) : undefined} />
        <Readout label="Acres" value={corners >= 3 ? (a / 4046.856).toFixed(1) : "–"} unit="ac" />
        <Readout label="Perimeter" value={job.plan && !drawing ? metres(job.plan.perimeter_m) : "–"} />
      </Readouts>
      {locked ? (
        <Notice>This survey has started, so its boundary is fixed. Start a new survey to change it.</Notice>
      ) : drawing ? (
        <p className="muted">Click the field's corners on the map in order. The bar at the bottom of the map finishes or cancels.</p>
      ) : (
        <>
          <Row>
            <Button variant={has ? "secondary" : "primary"} icon="draw" onClick={startDrawing}>
              {has ? "Redraw" : "Draw boundary"}
            </Button>
            {has && (
              <Button icon="move" aria-pressed={mode === "edit"} onClick={() => setUi({ mapMode: mode === "edit" ? "view" : "edit" })}>
                {mode === "edit" ? "Done editing" : "Edit corners"}
              </Button>
            )}
            <Button icon="file" onClick={() => file.current?.click()}>
              Import
            </Button>
            <input ref={file} type="file" accept=".kml,.geojson,.json,.poly,.txt" hidden onChange={(e) => void onFile(e.target.files?.[0])} />
            {has && (
              <Button variant="ghost" icon="trash" onClick={() => setConfirmClear(true)}>
                Clear
              </Button>
            )}
          </Row>
          {mode === "edit" && (
            <p className="muted">Drag a corner to move it. Click a round handle to add a corner there. Right-click a corner to remove it.</p>
          )}
          {!has && <p className="muted">Import accepts Google Earth .kml, .geojson and Mission Planner .poly files.</p>}
          {confirmClear && (
            <ConfirmBar
              question="Clear the boundary?"
              detail="The plan is removed too. You can draw or import it again."
              confirmLabel="Clear boundary"
              onCancel={() => setConfirmClear(false)}
              onConfirm={async () => {
                await saveBoundary([]);
                setConfirmClear(false);
              }}
            />
          )}
        </>
      )}
    </Section>
  );
}

function SavedSurveys() {
  const jobs = useStore((s) => s.jobs);
  const current = useStore((s) => s.job?.id);
  const armed = useStore((s) => s.live?.vehicle.armed ?? false);
  const others = jobs.filter((j) => j.id !== current);
  if (!others.length) return null;
  return (
    <Section title="Saved surveys" id="sec-saved">
      <ul className={css.jobs}>
        {others.slice(0, 20).map((j) => (
          <li key={j.id}>
            <div className={css.jobText}>
              <strong>{j.name}</strong>
              <span className="muted">
                {dateTime(j.updated)} · {j.area_m2 ? `${(j.area_m2 / 1e4).toFixed(2)} ha` : "no boundary"} · {j.passes_done}/{j.passes} passes
              </span>
            </div>
            <Button small disabled={armed} onClick={() => void attempt("field", () => api.activateJob(j.id))}>
              Open
            </Button>
          </li>
        ))}
      </ul>
    </Section>
  );
}
