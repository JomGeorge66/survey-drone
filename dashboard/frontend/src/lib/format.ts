// Units as the crew uses them: metres, minutes, hectares and acres.

export const ACRE_M2 = 4046.856;

export function minutes(seconds: number | null | undefined, digits = 1): string {
  if (seconds == null || !Number.isFinite(seconds)) return "–";
  return `${(seconds / 60).toFixed(digits)} min`;
}

export function metres(m: number | null | undefined): string {
  if (m == null || !Number.isFinite(m)) return "–";
  return m >= 1000 ? `${(m / 1000).toFixed(2)} km` : `${Math.round(m)} m`;
}

export function area(m2: number | null | undefined): string {
  if (m2 == null) return "–";
  return `${(m2 / 1e4).toFixed(2)} ha · ${(m2 / ACRE_M2).toFixed(1)} acres`;
}

export function clock(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

export function dateTime(iso: string | null | undefined): string {
  if (!iso) return "–";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false });
}

export function fixed(v: number | null | undefined, digits = 1, unit = ""): string {
  if (v == null || !Number.isFinite(v)) return "–";
  return `${v.toFixed(digits)}${unit ? ` ${unit}` : ""}`;
}

export const GPS_FIX = ["no GPS", "no fix", "2D", "3D", "DGPS", "RTK float", "RTK fixed", "static", "PPP"];
