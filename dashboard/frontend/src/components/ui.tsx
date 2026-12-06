// Generic building blocks. Feature components compose these; styling lives in ui.module.css.
import { useEffect, useState, type ReactNode } from "react";
import { Icon, LEVEL_ICON, type IconName } from "./Icon";
import s from "./ui.module.css";

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  children,
  variant = "secondary",
  small,
  wide,
  icon,
  busy,
  ...rest
}: {
  children?: ReactNode;
  variant?: Variant;
  small?: boolean;
  wide?: boolean;
  icon?: IconName;
  busy?: boolean;
} & React.ButtonHTMLAttributes<HTMLButtonElement>) {
  const cls = [s.btn, s[variant], small && s.small, wide && s.wide].filter(Boolean).join(" ");
  return (
    <button type="button" className={cls} {...rest} disabled={rest.disabled || busy} aria-busy={busy || undefined}>
      {icon && <Icon name={busy ? "refresh" : icon} size={small ? 14 : 16} />}
      {children}
    </button>
  );
}

export function Pill({ level, icon, children, title }: { level?: string; icon?: IconName | false; children: ReactNode; title?: string }) {
  const name = icon === false ? null : (icon ?? (level ? LEVEL_ICON[level] : undefined));
  return (
    <span className={s.pill} data-level={level} title={title}>
      {name && <Icon name={name} size={13} />}
      {children}
    </span>
  );
}

export function Section({ title, actions, children, id }: { title: string; actions?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section className={s.section} aria-labelledby={id}>
      <div className={s.sectionHead}>
        <h3 className={s.sectionTitle} id={id}>
          {title}
        </h3>
        {actions && <div className={s.row}>{actions}</div>}
      </div>
      {children}
    </section>
  );
}

export function Readouts({ children }: { children: ReactNode }) {
  return <div className={s.readouts}>{children}</div>;
}

export function Readout({ label, value, unit, title }: { label: string; value: ReactNode; unit?: string; title?: string }) {
  return (
    <div className={s.readout} title={title}>
      <div className={s.readoutLabel}>{label}</div>
      <div className={s.readoutValue}>
        {value}
        {unit && <span className={s.readoutUnit}>{unit}</span>}
      </div>
    </div>
  );
}

export function Notice({ level = "info", children, items }: { level?: string; children: ReactNode; items?: string[] }) {
  return (
    <div className={s.notice} data-level={level} role={level === "critical" ? "alert" : "status"}>
      <Icon name={LEVEL_ICON[level] ?? "info"} />
      <div>
        {children}
        {items && items.length > 0 && (
          <ul>
            {items.map((t) => (
              <li key={t}>{t}</li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

/**
 * A number input that edits locally and reports on blur/Enter (or after a short pause when
 * dragging the slider), clamped to the server's limits.
 */
export function NumberField({
  id,
  label,
  value,
  unit,
  min,
  max,
  step = 1,
  slider,
  hint,
  disabled,
  onCommit,
}: {
  id: string;
  label: string;
  value: number;
  unit?: string;
  min: number;
  max: number;
  step?: number;
  slider?: boolean;
  hint?: ReactNode;
  disabled?: boolean;
  onCommit: (v: number) => void;
}) {
  const [text, setText] = useState(String(value));
  useEffect(() => setText(String(value)), [value]);
  const commit = (raw: string) => {
    const v = Number(raw);
    if (!Number.isFinite(v) || raw.trim() === "") return setText(String(value));
    const clamped = Math.min(max, Math.max(min, v));
    setText(String(clamped));
    if (clamped !== value) onCommit(clamped);
  };
  return (
    <div className={s.field}>
      <label htmlFor={id}>{label}</label>
      <div className={s.fieldInput}>
        <input
          id={id}
          type="number"
          inputMode="decimal"
          value={text}
          min={min}
          max={max}
          step={step}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onBlur={(e) => commit(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && commit((e.target as HTMLInputElement).value)}
        />
        <span className={s.unit}>{unit}</span>
      </div>
      {slider && (
        <input
          type="range"
          aria-label={label}
          min={min}
          max={max}
          step={step}
          value={Number(text) || value}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onPointerUp={(e) => commit((e.target as HTMLInputElement).value)}
          onKeyUp={(e) => commit((e.target as HTMLInputElement).value)}
        />
      )}
      {hint && <div className={s.hint}>{hint}</div>}
    </div>
  );
}

/** Two-step action: the first click asks, the second does it. No modal dialogs in the field. */
export function ConfirmBar({
  question,
  detail,
  confirmLabel,
  onConfirm,
  onCancel,
  busy,
}: {
  question: string;
  detail?: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  onCancel: () => void;
  busy?: boolean;
}) {
  return (
    <div className={s.confirm} role="group" aria-label={question}>
      <strong>{question}</strong>
      {detail && <div className="muted">{detail}</div>}
      <div className={s.confirmActions}>
        <Button variant="primary" icon="check" onClick={onConfirm} busy={busy} autoFocus>
          {confirmLabel}
        </Button>
        <Button variant="ghost" onClick={onCancel} disabled={busy}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

export function Row({ children }: { children: ReactNode }) {
  return <div className={s.row}>{children}</div>;
}
