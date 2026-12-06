import { describe, expect, it } from "vitest";
import { ImportError, parseBoundary } from "./boundaryImport";

const square: [number, number][] = [
  [16.8021, 81.5241],
  [16.8021, 81.5262],
  [16.8037, 81.5262],
  [16.8037, 81.5241],
];

describe("parseBoundary", () => {
  it("reads Mission Planner .poly files", () => {
    const text = "#saved by Mission Planner 1.3.80\n" + [...square, square[0]].map(([a, b]) => `${a} ${b}`).join("\n");
    expect(parseBoundary("field.poly", text)).toEqual(square);
  });

  it("reads KML polygons as lon,lat,alt", () => {
    const coords = [...square, square[0]].map(([lat, lon]) => `${lon},${lat},0`).join(" ");
    const kml = `<kml><Document><Placemark><name>FLD-007</name><Polygon><outerBoundaryIs><LinearRing>
      <coordinates>\n ${coords}\n</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></Document></kml>`;
    expect(parseBoundary("Field.KML", kml)).toEqual(square);
  });

  it("reads GeoJSON feature collections", () => {
    const ring = [...square, square[0]].map(([lat, lon]) => [lon, lat]);
    const gj = { type: "FeatureCollection", features: [{ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [ring] } }] };
    expect(parseBoundary("f.geojson", JSON.stringify(gj))).toEqual(square);
  });

  it("explains what is wrong", () => {
    expect(() => parseBoundary("f.poly", "16.8 81.5\n16.9 81.6\n")).toThrow(ImportError);
    expect(() => parseBoundary("f.kml", "<kml></kml>")).toThrow(/No polygon/);
    expect(() => parseBoundary("f.json", "{")).toThrow(/not valid JSON/);
    expect(() => parseBoundary("f.shp", "")).toThrow(/\.kml/);
    expect(() => parseBoundary("f.poly", "95 81\n16.8 81.5\n16.9 81.6")).toThrow(/not a valid position/);
  });
});
