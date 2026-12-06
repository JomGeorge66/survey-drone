// The drone (heading arrow, red ring when armed), its track while armed, and home.
import L from "leaflet";
import { useEffect, useRef } from "react";
import { useStore } from "../state/store";
import { useStale } from "../state/useStale";
import { useMap } from "./MapView";

const TRAIL_MAX = 2000;

function droneIcon(heading: number, armed: boolean, stale: boolean) {
  return L.divIcon({
    className: "drone-marker",
    iconSize: [34, 34],
    iconAnchor: [17, 17],
    html: `<div class="drone${armed ? " armed" : ""}${stale ? " stale" : ""}" style="transform:rotate(${heading}deg)">
      <svg viewBox="0 0 34 34" width="34" height="34" aria-hidden="true">
        <path d="M17 4 L26 27 L17 22 L8 27 Z" fill="#fafbf7" stroke="#15170f" stroke-width="2" stroke-linejoin="round"/>
      </svg></div>`,
  });
}

export function VehicleLayer() {
  const map = useMap();
  const lat = useStore((s) => s.live?.vehicle.lat);
  const lon = useStore((s) => s.live?.vehicle.lon);
  const heading = useStore((s) => Math.round(s.live?.vehicle.heading ?? 0));
  const armed = useStore((s) => s.live?.vehicle.armed ?? false);
  const home = useStore((s) => s.live?.vehicle.home);
  const stale = useStale() !== null;
  const follow = useStore((s) => s.ui.follow);

  const marker = useRef<L.Marker | null>(null);
  const trail = useRef<L.Polyline | null>(null);
  const homeMarker = useRef<L.Marker | null>(null);

  useEffect(() => {
    trail.current = L.polyline([], { color: "#fafbf7", weight: 2, opacity: 0.7, interactive: false }).addTo(map);
    return () => {
      trail.current?.remove();
      marker.current?.remove();
      homeMarker.current?.remove();
      marker.current = homeMarker.current = trail.current = null;
    };
  }, [map]);

  useEffect(() => {
    if (lat == null || lon == null) return;
    const icon = droneIcon(heading, armed, stale);
    if (!marker.current) {
      marker.current = L.marker([lat, lon], { icon, keyboard: false, zIndexOffset: 1000 }).addTo(map);
      marker.current.bindTooltip(() => "Drone", { className: "map-tip" });
    } else {
      marker.current.setLatLng([lat, lon]);
      marker.current.setIcon(icon);
    }
    const t = trail.current;
    if (t && armed) {
      const pts = t.getLatLngs() as L.LatLng[];
      pts.push(L.latLng(lat, lon));
      if (pts.length > TRAIL_MAX) pts.splice(0, pts.length - TRAIL_MAX);
      t.setLatLngs(pts);
    }
    if (follow) map.panTo([lat, lon], { animate: false });
  }, [map, lat, lon, heading, armed, stale, follow]);

  useEffect(() => {
    if (armed) trail.current?.setLatLngs([]);   // new flight, new track
  }, [armed]);

  useEffect(() => {
    if (!home) {
      homeMarker.current?.remove();
      homeMarker.current = null;
      return;
    }
    const icon = L.divIcon({ className: "home-marker", html: "<span>H</span>", iconSize: [22, 22], iconAnchor: [11, 11] });
    if (!homeMarker.current) {
      homeMarker.current = L.marker([home[0], home[1]], { icon, keyboard: false, title: "Home (takeoff point)" }).addTo(map);
    } else homeMarker.current.setLatLng([home[0], home[1]]);
  }, [map, home]);

  return null;
}
