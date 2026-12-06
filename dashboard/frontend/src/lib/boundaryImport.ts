// Read a field boundary from the files crews already have:
//   .kml / .kmz-extracted KML (Google Earth, My Maps), .geojson / .json, and Mission Planner's .poly
// Returns [lat, lon] corners without the closing duplicate. Throws with a message for the operator.
import type { LatLon } from "../api/types";

export class ImportError extends Error {}

export function parseBoundary(fileName: string, text: string): LatLon[] {
  const name = fileName.toLowerCase();
  let pts: LatLon[];
  if (name.endsWith(".kml")) pts = parseKml(text);
  else if (name.endsWith(".geojson") || name.endsWith(".json")) pts = parseGeoJson(text);
  else if (name.endsWith(".poly") || name.endsWith(".txt")) pts = parsePoly(text);
  else throw new ImportError("Use a .kml, .geojson or Mission Planner .poly file.");
  return tidy(pts);
}

function tidy(pts: LatLon[]): LatLon[] {
  const out = pts.filter(([lat, lon]) => Number.isFinite(lat) && Number.isFinite(lon));
  if (out.length > 1) {
    const [a, b] = [out[0], out[out.length - 1]];
    if (Math.abs(a[0] - b[0]) < 1e-9 && Math.abs(a[1] - b[1]) < 1e-9) out.pop();
  }
  if (out.length < 3) throw new ImportError("The file does not contain a polygon with at least 3 corners.");
  for (const [lat, lon] of out) {
    if (Math.abs(lat) > 90 || Math.abs(lon) > 180) throw new ImportError(`(${lat}, ${lon}) is not a valid position.`);
  }
  return out;
}

export function parsePoly(text: string): LatLon[] {
  const pts: LatLon[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const [lat, lon] = line.split(/[\s,]+/).map(Number);
    if (Number.isFinite(lat) && Number.isFinite(lon)) pts.push([lat, lon]);
  }
  return pts;
}

export function parseKml(text: string): LatLon[] {
  // The first Polygon's outer ring, else the first LineString. Coordinates are "lon,lat[,alt]".
  const ring =
    /<outerBoundaryIs>[\s\S]*?<coordinates>([\s\S]*?)<\/coordinates>/i.exec(text) ??
    /<Polygon>[\s\S]*?<coordinates>([\s\S]*?)<\/coordinates>/i.exec(text) ??
    /<LineString>[\s\S]*?<coordinates>([\s\S]*?)<\/coordinates>/i.exec(text);
  if (!ring) throw new ImportError("No polygon found in the KML file.");
  return ring[1]
    .trim()
    .split(/\s+/)
    .map((t) => t.split(",").map(Number))
    .map(([lon, lat]) => [lat, lon] as LatLon);
}

export function parseGeoJson(text: string): LatLon[] {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new ImportError("The file is not valid JSON.");
  }
  const ring = findRing(data);
  if (!ring) throw new ImportError("No Polygon found in the GeoJSON file.");
  return ring.map(([lon, lat]) => [lat, lon] as LatLon);
}

type Geo = { type?: string; coordinates?: unknown; geometry?: Geo; features?: Geo[]; geometries?: Geo[] };

function findRing(node: unknown): number[][] | null {
  const g = node as Geo;
  if (!g || typeof g !== "object") return null;
  if (g.type === "Polygon") return (g.coordinates as number[][][])[0];
  if (g.type === "MultiPolygon") return (g.coordinates as number[][][][])[0][0];
  if (g.type === "Feature") return findRing(g.geometry);
  for (const child of [...(g.features ?? []), ...(g.geometries ?? [])]) {
    const r = findRing(child);
    if (r) return r;
  }
  return null;
}
