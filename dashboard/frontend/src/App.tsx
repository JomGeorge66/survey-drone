// Layout: header, then the map beside a rail that reads like the crew card:
// next action, the three steps (Field -> Plan -> Fly), and the log.
import { useEffect } from "react";
import { connectSocket } from "./api/socket";
import { FieldPanel } from "./features/field/FieldPanel";
import { FlyPanel } from "./features/fly/FlyPanel";
import { EventLog } from "./features/log/EventLog";
import { PlanPanel } from "./features/plan/PlanPanel";
import { AlertDialog } from "./features/prompt/AlertDialog";
import { NextAction } from "./features/prompt/NextAction";
import { StatusBar } from "./features/status/StatusBar";
import { MapView } from "./map/MapView";
import { applyServerMessage, setState, setUi, useStore, type Tab } from "./state/store";
import css from "./app.module.css";

const TABS: { id: Tab; label: string }[] = [
  { id: "field", label: "Field" },
  { id: "plan", label: "Plan" },
  { id: "fly", label: "Fly" },
];

export function App() {
  useEffect(() => connectSocket(applyServerMessage, (socket) => setState({ socket })), []);
  const tab = useStore((s) => s.ui.tab);
  const hasPlan = useStore((s) => !!s.job?.plan);

  return (
    <div className={css.app}>
      <StatusBar />
      <main className={css.main}>
        <div className={css.mapWrap}>
          <MapView />
        </div>
        <aside className={css.rail} aria-label="Survey steps">
          <div className={css.prompt}>
            <NextAction />
          </div>
          <nav className={css.tabs} role="tablist" aria-label="Steps">
            {TABS.map((t, i) => (
              <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id}
                aria-controls="rail-panel" className={css.tab} onClick={() => setUi({ tab: t.id })}>
                <span className={css.step}>{i + 1}</span>
                {t.label}
                {t.id === "fly" && !hasPlan && <span className="sr-only"> (needs a plan)</span>}
              </button>
            ))}
          </nav>
          <div className={css.panel} id="rail-panel" role="tabpanel" aria-labelledby={`tab-${tab}`}>
            {tab === "field" && <FieldPanel />}
            {tab === "plan" && <PlanPanel />}
            {tab === "fly" && <FlyPanel />}
          </div>
          <EventLog />
        </aside>
      </main>
      <AlertDialog />
    </div>
  );
}
