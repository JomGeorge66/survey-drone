// The upload: every check the server makes, then a two-step "upload sortie N" that writes the
// mission, reads it back and compares. Nothing here can arm the drone or change its mode.
import { useState } from "react";
import { api } from "../../api/http";
import type { Check } from "../../api/types";
import { Icon, LEVEL_ICON } from "../../components/Icon";
import { Button, ConfirmBar, Notice, Row, Section } from "../../components/ui";
import { clock, minutes } from "../../lib/format";
import { attempt } from "../../state/actions";
import { useStore } from "../../state/store";
import css from "./fly.module.css";

const ORDER: Record<string, number> = { block: 0, warn: 1, ok: 2 };
const NO_CHECKS: Check[] = [];

export function UploadSection() {
  const job = useStore((s) => s.job)!;
  const checks = useStore((s) => s.live?.checks ?? NO_CHECKS);
  const fc = useStore((s) => s.live?.fc);
  const armed = useStore((s) => s.live?.vehicle.armed ?? false);
  const [asking, setAsking] = useState(false);
  const next = job.forecast.next;
  const pending = job.sorties.at(-1);
  const onBoard = pending && pending.status === "uploaded" && pending.verified && fc?.matches;
  const blocked = checks.some((c) => c.level === "block");
  const uploading = fc?.uploading ?? false;
  const sorted = [...checks].sort((a, b) => ORDER[a.level] - ORDER[b.level]);

  if (armed) {
    return (
      <Section title="Upload" id="sec-upload">
        <p className="muted">Uploads are refused while the drone is armed. Land and disarm to upload the next sortie.</p>
      </Section>
    );
  }

  const upload = async () => {
    if (!next) return;
    await attempt("fly", () => api.upload(next.n), `Sortie ${next.n} uploaded and read back: every item matches.`);
    setAsking(false);
  };

  return (
    <Section title={onBoard ? `Sortie ${pending!.n} is on the autopilot` : "Upload"} id="sec-upload">
      {onBoard && (
        <Notice level="good">
          Read back and verified at {clock(pending!.uploaded_at)}: mission {pending!.digest}, {pending!.mission_items} items.
          Arm in Loiter and switch to AUTO on the RC.
        </Notice>
      )}
      <ul className={css.checks} aria-label="Checks before upload">
        {sorted.map((c) => (
          <CheckRow key={c.id} c={c} />
        ))}
      </ul>
      {asking && next ? (
        <ConfirmBar
          question={`Upload sortie ${next.n} to the autopilot?`}
          detail={
            <>
              It replaces the mission on the Pixhawk: {next.passes} pass{next.passes === 1 ? "" : "es"}, about {minutes(next.est_s)} of
              flying. The dashboard reads it back and compares every item. Mission Planner stays connected as the backup.
            </>
          }
          confirmLabel={`Upload sortie ${next.n}`}
          busy={uploading}
          onCancel={() => setAsking(false)}
          onConfirm={() => void upload()}
        />
      ) : (
        <Row>
          <Button variant={onBoard ? "secondary" : "primary"} icon="upload" busy={uploading}
            disabled={!next || blocked || armed} onClick={() => setAsking(true)}>
            {uploading ? "Uploading…" : next ? `${onBoard ? "Upload again: sortie" : "Upload sortie"} ${next.n} of ${next.total}` : "Nothing to upload"}
          </Button>
          {pending && pending.status !== "landed" && (
            <Button variant="ghost" icon="refresh" disabled={fc?.busy} onClick={() => void attempt("fly", () => api.verify(), "Read back: the autopilot's mission was compared.")}>
              Read back
            </Button>
          )}
        </Row>
      )}
      {blocked && !asking && <p className="muted">Fix the stopped checks first. The server refuses the upload while any of them stands.</p>}
    </Section>
  );
}

function CheckRow({ c }: { c: Check }) {
  return (
    <li className={css.check} data-level={c.level}>
      <span className={css.checkIcon}>
        <Icon name={LEVEL_ICON[c.level]} size={15} title={c.level === "block" ? "Stops the upload" : c.level === "warn" ? "Warning" : "OK"} />
      </span>
      <span>
        {c.label}
        {c.detail && <span className={css.checkDetail}>{c.detail}</span>}
      </span>
    </li>
  );
}
