// Files for Mission Planner (the backup GCS) and for processing.
import { downloads } from "../../api/http";
import { Section } from "../../components/ui";
import { useStore } from "../../state/store";
import css from "./fly.module.css";

export function BackupSection() {
  const job = useStore((s) => s.job)!;
  const next = job.forecast.next;
  return (
    <Section title="Mission Planner backup" id="sec-backup">
      <p className="muted">
        If the dashboard is down, load a sortie in Mission Planner: Plan tab, Load WP File, Write WPs, Read WPs to check.
      </p>
      <ul className={css.files}>
        {next && (
          <li>
            <a href={downloads.nextSortie} download>
              Sortie {next.n} (next, not uploaded) .waypoints
            </a>
          </li>
        )}
        {[...job.sorties].reverse().map((s) => (
          <li key={s.n}>
            <a href={downloads.sortie(s.n)} download>
              Sortie {s.n} as uploaded .waypoints
            </a>
          </li>
        ))}
        <li>
          <a href={downloads.geojson} download>
            Boundary and passes .geojson
          </a>
        </li>
      </ul>
    </Section>
  );
}
