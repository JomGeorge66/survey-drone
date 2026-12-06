// Passes coloured by the sortie that will fly them (labelled S1, S2... at the first pass), and on
// top a coverage layer: stretches already photographed, drawn in white and updated in place as
// the drone flies, so a pass visibly turns white behind it.
import L from "leaflet";
import { useEffect, useRef } from "react";
import type { PlanSortie, SurveyPass } from "../api/types";
import { alongPass, passSwath } from "../lib/geo";
import { CASING, COVERED, sortieColor, sortieDash } from "../lib/sortieColors";
import { getState, useStore } from "../state/store";
import { useMap } from "./MapView";

export function PlanLayer() {
  const map = useMap();
  const plan = useStore((s) => s.job?.plan);
  const sorties = useStore((s) => s.job?.forecast.plan_sorties);
  const highlight = useStore((s) => s.ui.highlightSortie);
  const footprints = useStore((s) => s.ui.showFootprints);
  // a string key, so the coverage layer only updates when coverage really changes
  const coverKey = useStore((s) => JSON.stringify(s.live?.progress.done_to ?? s.job?.done_to ?? {}));

  // sorties
  useEffect(() => {
    if (!plan) return;
    const g = L.layerGroup().addTo(map);
    const passes = new Map(plan.passes.map((p) => [p.id, p]));
    const assigned = new Set<number>();
    const dim = (n: number) => (highlight != null && highlight !== n ? 0.3 : 1);
    if (footprints) {
      for (const s of sorties ?? []) {
        for (const w of s.work) {
          const p = passes.get(w.pass_id);
          if (p) g.addLayer(L.polygon(passSwath(p, plan.across_m), {
            pane: "sorties", stroke: false, fillColor: sortieColor(s.n), fillOpacity: 0.14 * dim(s.n), interactive: false,
          }));
        }
      }
    }
    for (const s of sorties ?? []) drawSortie(g, s, passes, assigned, dim(s.n));
    const done = getState().job?.done_to ?? {};
    for (const p of plan.passes) {
      if (!assigned.has(p.id) && (done[String(p.id)] ?? 0) < p.length_m - 1) {
        line(g, [p.a, p.b], "#d8dccf", 1.5, 0.8, "3 5", `Pass ${p.id + 1}: not in any sortie`);
      }
    }
    return () => {
      g.remove();
    };
  }, [map, plan, sorties, highlight, footprints]);

  // coverage
  const cover = useRef(new Map<number, [L.Polyline, L.Polyline]>());
  const pane = useRef<L.LayerGroup | null>(null);
  useEffect(() => {
    pane.current = L.layerGroup().addTo(map);
    const lines = cover.current;
    return () => {
      pane.current?.remove();
      pane.current = null;
      lines.clear();
    };
  }, [map, plan]);

  useEffect(() => {
    if (!plan || !pane.current) return;
    const done = JSON.parse(coverKey) as Record<string, number>;
    for (const p of plan.passes) {
      const d = Math.min(done[String(p.id)] ?? 0, p.length_m);
      const existing = cover.current.get(p.id);
      if (d <= 0.5) {
        if (existing) {
          existing.forEach((l) => l.remove());
          cover.current.delete(p.id);
        }
        continue;
      }
      const pts: L.LatLngExpression[] = [p.a, alongPass(p, d)];
      const tip = `Pass ${p.id + 1}: ${Math.round(d)} of ${Math.round(p.length_m)} m photographed`;
      if (existing) {
        existing.forEach((l) => l.setLatLngs(pts));
        existing[1].setTooltipContent(tip);
      } else {
        const casing = L.polyline(pts, { pane: "coverage", color: CASING, weight: 6, interactive: false }).addTo(pane.current);
        const white = L.polyline(pts, { pane: "coverage", color: COVERED, weight: 3, lineCap: "butt" }).addTo(pane.current);
        white.bindTooltip(tip, { sticky: true, className: "map-tip" });
        cover.current.set(p.id, [casing, white]);
      }
    }
  }, [plan, coverKey]);

  return null;
}

function drawSortie(g: L.LayerGroup, s: PlanSortie, passes: Map<number, SurveyPass>, assigned: Set<number>, opacity: number) {
  const color = sortieColor(s.n);
  const dash = sortieDash(s.n);
  const weight = s.status === "forecast" ? 3 : 4;
  s.work.forEach((w, i) => {
    const p = passes.get(w.pass_id);
    if (!p) return;
    assigned.add(p.id);
    const tip = `Sortie ${s.n} · pass ${p.id + 1} · ${Math.round(w.to_m - w.from_m)} m`;
    line(g, [alongPass(p, w.from_m), alongPass(p, w.to_m)], color, weight, opacity, dash, tip);
    if (i === 0) {
      g.addLayer(L.marker(alongPass(p, w.from_m), {
        icon: L.divIcon({ className: "sortie-label", html: `<span style="--c:${color};opacity:${opacity}">S${s.n}</span>`, iconSize: [0, 0] }),
        interactive: false,
        keyboard: false,
      }));
    }
  });
}

function line(g: L.LayerGroup, pts: L.LatLngExpression[], color: string, weight: number, opacity: number,
              dash: string | undefined, tip: string) {
  g.addLayer(L.polyline(pts, { pane: "sorties", color: CASING, weight: weight + 3, opacity: opacity * 0.9, interactive: false }));
  const l = L.polyline(pts, { pane: "sorties", color, weight, opacity, dashArray: dash, lineCap: "butt" });
  l.bindTooltip(tip, { sticky: true, className: "map-tip" });
  g.addLayer(l);
}
