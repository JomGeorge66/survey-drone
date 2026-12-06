// Step 3: the pack, the sorties, the checks, the upload, live progress and the backups.
import { Notice } from "../../components/ui";
import { useStore } from "../../state/store";
import { BackupSection } from "./BackupSection";
import { FlightProgress } from "./FlightProgress";
import { PackSection } from "./PackSection";
import { PassTable } from "./PassTable";
import { SortieList } from "./SortieList";
import { UploadSection } from "./UploadSection";
import css from "./fly.module.css";

export function FlyPanel() {
  const job = useStore((s) => s.job);
  const notice = useStore((s) => s.ui.notices.fly);
  const flying = useStore((s) => s.live?.progress.sortie != null);
  if (!job) return <p className={css.empty}>Open a survey and draw its boundary first.</p>;
  if (!job.plan) return <p className={css.empty}>{job.plan_error ?? "Draw the field boundary to plan the sorties."}</p>;
  return (
    <>
      {notice && (
        <div className={css.notice}>
          <Notice level={notice.level} items={notice.items}>
            {notice.text}
          </Notice>
        </div>
      )}
      {flying && <FlightProgress />}
      <UploadSection />
      <SortieList />
      <PackSection />
      <BackupSection />
      <PassTable />
    </>
  );
}
