// Pop-up for warnings the crew must not miss (backend controller.alert): armed without the
// pre-flight panel shot, flying a pass with no photos, a sortie that landed with no photos.
// Each alert is shown once per browser tab until acknowledged; a short beep draws the eye.
import { useEffect, useRef } from "react";
import type { Alert } from "../../api/types";
import { Icon, LEVEL_ICON } from "../../components/Icon";
import { Button } from "../../components/ui";
import { getState, setUi, useStore } from "../../state/store";
import css from "./alert.module.css";

const NONE: Alert[] = [];

function beep(level: string): void {
  try {
    const ctx = new AudioContext();
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.frequency.value = level === "critical" ? 880 : 660;
    gain.gain.value = 0.15;
    osc.connect(gain).connect(ctx.destination);
    osc.start();
    osc.stop(ctx.currentTime + 0.35);
    osc.onended = () => void ctx.close();
  } catch {
    /* no audio (autoplay policy or no device): the dialog is enough */
  }
}

export function AlertDialog() {
  const alerts = useStore((s) => s.live?.alerts ?? NONE);
  const dismissed = useStore((s) => s.ui.dismissedAlerts);
  const alert = alerts.find((a) => !dismissed.includes(a.id));
  const ref = useRef<HTMLDialogElement>(null);
  const shown = useRef<string | null>(null);

  useEffect(() => {
    const dlg = ref.current;
    if (!dlg) return;
    if (alert && !dlg.open) dlg.showModal();
    if (!alert && dlg.open) dlg.close();
    if (alert && shown.current !== alert.id) {
      shown.current = alert.id;
      beep(alert.level);
    }
  }, [alert]);

  const ack = () => {
    if (alert) setUi({ dismissedAlerts: [...getState().ui.dismissedAlerts, alert.id] });
  };

  return (
    <dialog ref={ref} className={css.dialog} data-level={alert?.level} aria-labelledby="alert-title"
      onCancel={(e) => { e.preventDefault(); ack(); }}>
      {alert && (
        <div className={css.body} role="alert">
          <div className={css.eyebrow}>
            <Icon name={LEVEL_ICON[alert.level] ?? "info"} size={16} />
            {alert.level === "critical" ? "Stop" : "Attention"}
          </div>
          <h2 id="alert-title" className={css.title}>{alert.title}</h2>
          <p className={css.detail}>{alert.detail}</p>
          <div className={css.actions}>
            <Button variant="primary" onClick={ack} autoFocus>OK, got it</Button>
          </div>
        </div>
      )}
    </dialog>
  );
}
