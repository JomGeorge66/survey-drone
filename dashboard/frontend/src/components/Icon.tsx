// A small stroke icon set (24 px grid, drawn for this app). Icons always sit next to a word.

// filled parts, drawn under the stroke
const FILLS: Record<string, string> = {
  auto: "M12 3a9 9 0 010 18z",
};

const PATHS: Record<string, string> = {
  check: "M5 12.5l4.5 4.5L19 7.5",
  warn: "M12 3.5L2.8 19.5h18.4L12 3.5zM12 10v4.5M12 17.2v.3",
  stop: "M8.2 3h7.6L21 8.2v7.6L15.8 21H8.2L3 15.8V8.2L8.2 3zM12 7.5v6M12 16.5v.3",
  info: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 11v6M12 7.7v.3",
  next: "M5 12h13M13 6l6 6-6 6",
  upload: "M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3",
  download: "M12 4v12M7 11l5 5 5-5M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3",
  draw: "M4 20l1-4L16 5l3 3L8 19l-4 1zM13.5 7.5l3 3",
  move: "M12 3v18M3 12h18M12 3l-3 3M12 3l3 3M12 21l-3-3M12 21l3-3M3 12l3-3M3 12l3 3M21 12l-3-3M21 12l-3 3",
  trash: "M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13",
  file: "M14 3H6v18h12V7l-4-4zM14 3v4h4",
  target: "M12 21a9 9 0 100-18 9 9 0 000 18zM12 15a3 3 0 100-6 3 3 0 000 6zM12 1v4M12 19v4M1 12h4M19 12h4",
  layers: "M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5",
  fit: "M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5",
  refresh: "M20 11a8 8 0 10-2.3 5.7M20 4v7h-7",
  sun: "M12 17a5 5 0 100-10 5 5 0 000 10zM12 1.5v2M12 20.5v2M1.5 12h2M20.5 12h2M4.6 4.6L6 6M18 18l1.4 1.4M4.6 19.4L6 18M18 6l1.4-1.4",
  moon: "M20 14.5A8.5 8.5 0 019.5 4 8.5 8.5 0 1020 14.5z",
  auto: "M12 21a9 9 0 100-18 9 9 0 000 18z",
  plus: "M12 5v14M5 12h14",
  chevron: "M9 6l6 6-6 6",
  swath: "M4 6h16v4H4zM4 14h16v4H4z",
  pin: "M12 21s-6.5-6-6.5-11a6.5 6.5 0 0113 0c0 5-6.5 11-6.5 11zM12 12.5a2.5 2.5 0 100-5 2.5 2.5 0 000 5z",
};

export type IconName = keyof typeof PATHS;

export function Icon({ name, size = 16, title }: { name: IconName; size?: number; title?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.9}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden={title ? undefined : true}
      role={title ? "img" : undefined}
      style={{ flex: "none" }}
    >
      {title && <title>{title}</title>}
      {FILLS[name] && <path d={FILLS[name]} fill="currentColor" stroke="none" />}
      <path d={PATHS[name]} />
    </svg>
  );
}

export const LEVEL_ICON: Record<string, IconName> = {
  ok: "check",
  good: "check",
  warn: "warn",
  warning: "warn",
  block: "stop",
  critical: "stop",
  info: "info",
  action: "next",
};
