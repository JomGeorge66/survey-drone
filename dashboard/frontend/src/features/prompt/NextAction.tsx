// The one thing the crew should do now, computed by the backend (checks.next_action).
import { Icon, LEVEL_ICON } from "../../components/Icon";
import { setUi, useStore } from "../../state/store";
import { useStale } from "../../state/useStale";
import css from "./prompt.module.css";

const LEVEL_WORD: Record<string, string> = {
  action: "Next",
  info: "Status",
  good: "Done",
  warning: "Attention",
  critical: "Stop",
};

const TAB_NAME = { field: "Field", plan: "Plan", fly: "Fly" } as const;

export function NextAction() {
  const prompt = useStore((s) => s.live?.prompt);
  const tab = useStore((s) => s.ui.tab);
  const stale = useStale();
  if (stale === "server" || !prompt) {
    return (
      <div className={css.card} data-level="critical" role="status">
        <div className={css.eyebrow}>
          <Icon name="stop" size={14} /> Stop
        </div>
        <div className={css.title}>Waiting for the dashboard server</div>
        <p className={css.detail}>Nothing on this screen is live until it reconnects.</p>
      </div>
    );
  }
  return (
    <div className={css.card} data-level={prompt.level} role={prompt.level === "critical" ? "alert" : "status"} aria-live="polite">
      <div className={css.eyebrow}>
        <Icon name={LEVEL_ICON[prompt.level] ?? "info"} size={14} />
        {LEVEL_WORD[prompt.level] ?? prompt.level}
      </div>
      <div className={css.title}>{prompt.title}</div>
      {prompt.detail && <p className={css.detail}>{prompt.detail}</p>}
      {prompt.step !== tab && (
        <button type="button" className={css.go} onClick={() => setUi({ tab: prompt.step })}>
          Open {TAB_NAME[prompt.step]} <Icon name="chevron" size={14} />
        </button>
      )}
    </div>
  );
}
