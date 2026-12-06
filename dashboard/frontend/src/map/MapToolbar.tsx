// Buttons over the map: fit the field, follow the drone, footprints, basemap; and the drawing bar.
import L from "leaflet";
import { useEffect, useRef } from "react";
import { Icon } from "../components/Icon";
import { addVertex, cancelDrawing, finishDrawing, undoVertex } from "../state/actions";
import { getState, setUi, useStore } from "../state/store";
import { useMap } from "./MapView";
import css from "./map.module.css";

export function MapToolbar() {
  const map = useMap();
  const ui = useStore((s) => s.ui);
  const hasField = useStore((s) => (s.job?.boundary.length ?? 0) >= 3);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (ref.current) {
      L.DomEvent.disableClickPropagation(ref.current);
      L.DomEvent.disableScrollPropagation(ref.current);
    }
  }, []);

  const fit = () => {
    const b = getState().job?.boundary;
    if (b && b.length >= 3) map.fitBounds(L.latLngBounds(b), { padding: [40, 40], maxZoom: 19 });
  };

  return (
    <div ref={ref}>
      <div className={css.tools} role="toolbar" aria-label="Map tools">
        <button type="button" className={css.tool} onClick={fit} disabled={!hasField} title="Fit the field">
          <Icon name="fit" />
          <span>Field</span>
        </button>
        <button type="button" className={css.tool} aria-pressed={ui.follow} onClick={() => setUi({ follow: !ui.follow })} title="Keep the drone in view">
          <Icon name="target" />
          <span>Follow</span>
        </button>
        <button type="button" className={css.tool} aria-pressed={ui.showFootprints} onClick={() => setUi({ showFootprints: !ui.showFootprints })} title="Show the camera footprint of every pass">
          <Icon name="swath" />
          <span>Footprints</span>
        </button>
        <button type="button" className={css.tool} onClick={() => setUi({ basemap: ui.basemap === "satellite" ? "streets" : "satellite" })} title="Switch the background map">
          <Icon name="layers" />
          <span>{ui.basemap === "satellite" ? "Streets" : "Satellite"}</span>
        </button>
      </div>
      {ui.mapMode === "draw" && <DrawBar />}
    </div>
  );
}

function DrawBar() {
  const n = useStore((s) => s.ui.draft.length);
  // primitives only: a selector that builds a new array each call re-renders forever
  const fix = useStore((s) => (s.live?.vehicle.gps_fix ?? 0) >= 3);
  const lat = useStore((s) => s.live?.vehicle.lat ?? null);
  const lon = useStore((s) => s.live?.vehicle.lon ?? null);
  const pos: [number, number] | null = fix && lat != null && lon != null ? [lat, lon] : null;
  return (
    <div className={css.drawbar} role="region" aria-label="Drawing the boundary">
      <div>
        <strong>{n === 0 ? "Click the first corner of the field" : `${n} corner${n === 1 ? "" : "s"}`}</strong>
        <div className={css.drawHint}>Enter or click the first corner to finish · Backspace undoes · Esc cancels</div>
      </div>
      <div className={css.drawActions}>
        <button type="button" className={css.tool} disabled={!pos} onClick={() => pos && addVertex(pos)} title="Walk the boundary with the drone and add its position as a corner">
          <Icon name="pin" />
          <span>Corner at drone</span>
        </button>
        <button type="button" className={css.tool} disabled={n === 0} onClick={undoVertex}>
          Undo
        </button>
        <button type="button" className={css.tool} onClick={cancelDrawing}>
          Cancel
        </button>
        <button type="button" className={`${css.tool} ${css.toolPrimary}`} disabled={n < 3} onClick={() => void finishDrawing()}>
          <Icon name="check" />
          <span>Finish</span>
        </button>
      </div>
    </div>
  );
}
