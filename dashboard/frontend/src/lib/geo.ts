// Small geometry helpers for drawing. Planning itself happens on the server.
import type { LatLon, SurveyPass } from "../api/types";

const R = 6371000;

/** Point `d` metres from the pass entry along the pass (negative = before the entry). */
export function alongPass(p: SurveyPass, d: number): LatLon {
  const f = p.length_m > 0 ? d / p.length_m : 0;
  return [p.a[0] + (p.b[0] - p.a[0]) * f, p.a[1] + (p.b[1] - p.a[1]) * f];
}

/** Ground footprint of a pass: a rectangle `width` metres wide around the pass line. */
export function passSwath(p: SurveyPass, width: number): LatLon[] {
  const k = Math.cos((p.a[0] * Math.PI) / 180);
  const toXY = ([lat, lon]: LatLon) => [((lon - p.a[1]) * Math.PI * R * k) / 180, ((lat - p.a[0]) * Math.PI * R) / 180];
  const toLL = ([x, y]: number[]): LatLon => [p.a[0] + (y * 180) / (Math.PI * R), p.a[1] + (x * 180) / (Math.PI * R * k)];
  const [ax, ay] = toXY(p.a);
  const [bx, by] = toXY(p.b);
  const L = Math.hypot(bx - ax, by - ay) || 1;
  const nx = (-(by - ay) / L) * (width / 2);
  const ny = ((bx - ax) / L) * (width / 2);
  return [toLL([ax + nx, ay + ny]), toLL([bx + nx, by + ny]), toLL([bx - nx, by - ny]), toLL([ax - nx, ay - ny])];
}

export function polygonAreaM2(pts: LatLon[]): number {
  if (pts.length < 3) return 0;
  const lat0 = pts.reduce((s, p) => s + p[0], 0) / pts.length;
  const k = Math.cos((lat0 * Math.PI) / 180);
  const xy = pts.map(([lat, lon]) => [((lon * Math.PI) / 180) * R * k, ((lat * Math.PI) / 180) * R]);
  let s = 0;
  xy.forEach(([x1, y1], i) => {
    const [x2, y2] = xy[(i + 1) % xy.length];
    s += x1 * y2 - x2 * y1;
  });
  return Math.abs(s) / 2;
}
