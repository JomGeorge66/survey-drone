// The field outline: shown as a dashed line, drawn corner by corner, or edited by dragging.
//   draw: click adds a corner; click the first corner, double-click or press Enter to finish;
//         Backspace removes the last corner; Esc cancels.
//   edit: drag a corner to move it, click a midpoint handle to add one, right-click a corner to delete it.
import L from "leaflet";
import { useEffect } from "react";
import type { LatLon } from "../api/types";
import { addVertex, cancelDrawing, finishDrawing, saveBoundary, undoVertex } from "../state/actions";
import { getState, useStore } from "../state/store";
import { CASING } from "../lib/sortieColors";
import { useMap } from "./MapView";

const OUTLINE = "#ffffff";

function handle(cls: string) {
  return L.divIcon({ className: cls, iconSize: [14, 14], iconAnchor: [7, 7] });
}

export function BoundaryLayer() {
  const map = useMap();
  const boundary = useStore((s) => s.job?.boundary);
  const mode = useStore((s) => s.ui.mapMode);
  const draft = useStore((s) => s.ui.draft);

  // outline (view and edit)
  useEffect(() => {
    if (mode === "draw" || !boundary || boundary.length < 3) return;
    const g = L.layerGroup([
      L.polygon(boundary, { pane: "outline", color: CASING, weight: 5, fill: false, interactive: false }),
      L.polygon(boundary, { pane: "outline", color: OUTLINE, weight: 2, dashArray: "7 5", fill: false, interactive: false }),
    ]).addTo(map);
    return () => {
      g.remove();
    };
  }, [map, boundary, mode]);

  // corner editing
  useEffect(() => {
    if (mode !== "edit" || !boundary || boundary.length < 3) return;
    const g = L.layerGroup().addTo(map);
    const pts = boundary.map((p) => [...p] as LatLon);
    pts.forEach((p, i) => {
      const m = L.marker(p, { icon: handle("bd-vertex"), draggable: true, keyboard: false, title: `Corner ${i + 1}` });
      m.on("dragend", () => {
        const ll = m.getLatLng();
        pts[i] = [ll.lat, ll.lng];
        void saveBoundary(pts);
      });
      m.on("contextmenu", () => {
        if (pts.length > 3) void saveBoundary(pts.filter((_, j) => j !== i));
      });
      g.addLayer(m);
      const q = pts[(i + 1) % pts.length];
      const mid: LatLon = [(p[0] + q[0]) / 2, (p[1] + q[1]) / 2];
      const h = L.marker(mid, { icon: handle("bd-mid"), keyboard: false, title: "Add a corner here" });
      h.on("click", () => void saveBoundary([...pts.slice(0, i + 1), mid, ...pts.slice(i + 1)]));
      g.addLayer(h);
    });
    return () => {
      g.remove();
    };
  }, [map, boundary, mode]);

  // drawing
  useEffect(() => {
    if (mode !== "draw") return;
    const container = map.getContainer();
    container.classList.add("drawing");
    map.doubleClickZoom.disable();
    const g = L.layerGroup().addTo(map);
    const pts = draft;
    if (pts.length > 1) {
      g.addLayer(L.polyline(pts, { pane: "outline", color: CASING, weight: 5, interactive: false }));
      g.addLayer(L.polyline(pts, { pane: "outline", color: OUTLINE, weight: 2, interactive: false }));
    }
    if (pts.length >= 3) {   // where the outline will close
      g.addLayer(L.polyline([pts[pts.length - 1], pts[0]], { pane: "outline", color: OUTLINE, weight: 1.5, dashArray: "2 6", interactive: false }));
    }
    const rubber = L.polyline([], { pane: "outline", color: OUTLINE, weight: 1.5, dashArray: "4 4", interactive: false }).addTo(g);
    pts.forEach((p, i) => {
      const first = i === 0 && pts.length >= 3;
      const m = L.marker(p, { icon: handle(first ? "bd-vertex bd-first" : "bd-vertex"), keyboard: false });
      if (first) m.on("click", (e) => {
        L.DomEvent.stop(e);
        void finishDrawing();
      });
      g.addLayer(m);
    });
    const onClick = (e: L.LeafletMouseEvent) => addVertex([e.latlng.lat, e.latlng.lng]);
    const onMove = (e: L.LeafletMouseEvent) => {
      const last = pts[pts.length - 1];
      rubber.setLatLngs(last ? [last, e.latlng] : []);
    };
    const onDbl = (e: L.LeafletMouseEvent) => {
      L.DomEvent.stop(e);
      void finishDrawing();
    };
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === "Enter") void finishDrawing();
      else if (e.key === "Escape") cancelDrawing();
      else if (e.key === "Backspace") {
        e.preventDefault();
        undoVertex();
      }
    };
    map.on("click", onClick);
    map.on("mousemove", onMove);
    map.on("dblclick", onDbl);
    window.addEventListener("keydown", onKey);
    return () => {
      map.off("click", onClick);
      map.off("mousemove", onMove);
      map.off("dblclick", onDbl);
      window.removeEventListener("keydown", onKey);
      container.classList.remove("drawing");
      if (getState().ui.mapMode !== "draw") map.doubleClickZoom.enable();
      g.remove();
    };
  }, [map, mode, draft]);

  return null;
}
