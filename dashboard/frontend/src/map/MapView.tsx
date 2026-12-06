// The map. Creates one Leaflet map and hands it to the layer components through context; each
// layer owns its Leaflet objects and redraws from the store.
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { createContext, useContext, useEffect, useRef, useState } from "react";
import { getState, useStore } from "../state/store";
import { BoundaryLayer } from "./BoundaryLayer";
import { MapToolbar } from "./MapToolbar";
import { PlanLayer } from "./PlanLayer";
import { VehicleLayer } from "./VehicleLayer";
import css from "./map.module.css";

const MapCtx = createContext<L.Map | null>(null);

export function useMap(): L.Map {
  const m = useContext(MapCtx);
  if (!m) throw new Error("useMap outside MapView");
  return m;
}

const BASEMAPS = {
  satellite: () =>
    // Esri has no z19 imagery over much of rural Andhra Pradesh ("Map data not yet available"),
    // so stop at 18 and let Leaflet enlarge those tiles when zooming further.
    L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}", {
      maxZoom: 21,
      maxNativeZoom: 18,
      attribution: "Imagery © Esri",
    }),
  streets: () =>
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 21,
      maxNativeZoom: 19,
      attribution: "© OpenStreetMap contributors",
    }),
};

const FALLBACK_VIEW: [number, number] = [16.802, 81.524];

export function MapView() {
  const el = useRef<HTMLDivElement>(null);
  const [map, setMap] = useState<L.Map | null>(null);
  const basemap = useStore((s) => s.ui.basemap);

  useEffect(() => {
    const m = L.map(el.current!, { zoomControl: true, attributionControl: true, zoomSnap: 0.5 });
    L.control.scale({ metric: true, imperial: false, position: "bottomleft" }).addTo(m);
    // drawing order above the tiles: sortie lines, then coverage, then the field outline
    for (const [name, z] of [["sorties", 410], ["coverage", 420], ["outline", 430]] as const) {
      m.createPane(name).style.zIndex = String(z);
    }
    m.setView(FALLBACK_VIEW, 16);
    setMap(m);
    const ro = new ResizeObserver(() => m.invalidateSize());
    ro.observe(el.current!);
    return () => {
      ro.disconnect();
      m.remove();
    };
  }, []);

  useEffect(() => {
    if (!map) return;
    const layer = BASEMAPS[basemap]().addTo(map);
    layer.bringToBack();
    return () => {
      layer.remove();
    };
  }, [map, basemap]);

  useInitialView(map);

  return (
    <div className={css.map} ref={el} aria-label="Field map">
      {map && (
        <MapCtx.Provider value={map}>
          <PlanLayer />
          <BoundaryLayer />
          <VehicleLayer />
          <MapToolbar />
        </MapCtx.Provider>
      )}
    </div>
  );
}

/** Fit the field (and the drone, if it is nearby) once a survey loads; otherwise centre on the drone. */
function useInitialView(map: L.Map | null) {
  const jobId = useStore((s) => s.job?.id);
  const hasFix = useStore((s) => (s.live?.vehicle.gps_fix ?? 0) >= 3);
  const centred = useRef<string | null>(null);
  useEffect(() => {
    if (!map) return;
    const { job, live } = getState();
    const key = jobId ?? "none";
    if (centred.current === key) return;
    if (job && job.boundary.length >= 3) {
      const bounds = L.latLngBounds(job.boundary);
      const v = live?.vehicle;
      if (v && v.gps_fix >= 3 && v.lat != null && v.lon != null && bounds.getCenter().distanceTo([v.lat, v.lon]) < 2000) {
        bounds.extend([v.lat, v.lon]);
      }
      map.fitBounds(bounds, { padding: [40, 40], maxZoom: 19 });
      centred.current = key;
    } else if (hasFix && live?.vehicle.lat != null && live.vehicle.lon != null) {
      map.setView([live.vehicle.lat, live.vehicle.lon], 17);
      centred.current = key;
    }
  }, [map, jobId, hasFix]);
}
