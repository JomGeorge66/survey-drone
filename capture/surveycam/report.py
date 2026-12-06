"""Human-facing outputs: SESSION.md, map.html, mission.waypoints, geo.txt, EXIF GPS tags."""
from __future__ import annotations

import csv
import json
import logging
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("report")

NOTE_FIELDS = [("field_name", "Field name"), ("village", "Village / location"), ("owner", "Farmer / owner"),
               ("variety", "Paddy variety"), ("crop_stage", "Crop stage / days after transplanting"),
               ("pilot", "Pilot"), ("crew", "Crew"), ("sky", "Sky (clear / partly / overcast)"),
               ("notes", "Notes")]


def write_waypoints(path: Path, items):
    """QGC WPL 110 - opens in Mission Planner / QGC."""
    lines = ["QGC WPL 110"]
    for it in items:
        is_int = it.get_type() == "MISSION_ITEM_INT"
        lat = it.x / 1e7 if is_int else it.x
        lon = it.y / 1e7 if is_int else it.y
        lines.append("\t".join(str(v) for v in [
            it.seq, 0, it.frame, it.command, it.param1, it.param2, it.param3, it.param4,
            f"{lat:.8f}", f"{lon:.8f}", f"{it.z:.3f}", it.autocontinue]))
    path.write_text("\n".join(lines) + "\n")


def mission_summary(items):
    """Survey footprint + camera settings found in a downloaded mission."""
    pts, alts, trig = [], [], []
    for it in items or []:
        is_int = it.get_type() == "MISSION_ITEM_INT"
        lat = it.x / 1e7 if is_int else it.x
        lon = it.y / 1e7 if is_int else it.y
        if it.command == 206:            # DO_SET_CAM_TRIGG_DIST
            trig.append(it.param1)
        if it.command == 16 and it.seq > 0 and abs(lat) > 0.0001:   # NAV_WAYPOINT
            pts.append((lat, lon))
            alts.append(it.z)
    return {"waypoints": len(pts), "points": pts,
            "alt_m": round(sorted(alts)[len(alts) // 2], 1) if alts else None,
            "trigger_dist_m": max(trig) if trig else None, "items": len(items or [])}


def write_geo_txt(flight_dir: Path, mount_yaw_deg: float = 0.0):
    """OpenDroneMap geo.txt (EPSG:4326: image lon lat alt yaw pitch roll). ODM reads yaw as where the
    image's top edge points (opendm/photo.py), so a camera turned on its mount adds its turn to the
    drone's yaw. Pitch and roll are the drone's."""
    rows = _read_csv(flight_dir / "images.csv")
    if not rows:
        return
    out = ["EPSG:4326"]
    for r in rows:
        if has_fix(r):
            yaw = r.get("yaw") or "0"
            if mount_yaw_deg:
                yaw = f"{(float(yaw) + mount_yaw_deg) % 360.0:.2f}"
            out.append(" ".join([Path(r["file"]).name, r["lon"], r["lat"], r["alt_msl"],
                                 yaw, r.get("pitch", "0") or "0", r.get("roll", "0") or "0"]))
    (flight_dir / "geo.txt").write_text("\n".join(out) + "\n")


def has_fix(r: dict) -> bool:
    """A CSV row with a real position. Without a GPS fix the row holds 0.0 / 0.0, which is
    a non-empty string, so a plain truth test would tag the image in the Gulf of Guinea."""
    try:
        return bool(r.get("lat")) and (abs(float(r["lat"])) > 1e-6 or abs(float(r["lon"])) > 1e-6)
    except (TypeError, ValueError, KeyError):
        return False


def exif_geotag(flight_dir: Path, cam_info: dict, cam_cfg: dict, rows=None):
    """Write EXIF GPS + focal length into TIFFs in one exiftool run: every image of a flight
    (from images.csv), or the given rows (a panel shot: base dir = session, file = calibration/...)."""
    if not shutil.which("exiftool"):
        log.warning("exiftool not installed; the CSVs / geo.txt still hold the geotags")
        return False
    if rows is None:
        rows = _read_csv(flight_dir / "images.csv")
    if not rows:
        return True
    px = cam_cfg.get("pixel_size_mm", 0.003)
    f_mm = cam_info.get("fx", 0) * px or cam_cfg.get("nominal_focal_mm", 4.0)
    w, h = cam_info.get("width", 1920), cam_info.get("height", 1200)
    diag = ((w * px) ** 2 + (h * px) ** 2) ** 0.5
    f35 = int(round(f_mm * 43.27 / diag)) if diag else 0
    args = []
    for r in rows:
        p = flight_dir / r["file"]
        if not has_fix(r) or not p.exists():
            continue
        lat, lon, alt = float(r["lat"]), float(r["lon"]), float(r["alt_msl"])
        args += [f"-GPSLatitude={abs(lat):.8f}", f"-GPSLatitudeRef={'N' if lat >= 0 else 'S'}",
                 f"-GPSLongitude={abs(lon):.8f}", f"-GPSLongitudeRef={'E' if lon >= 0 else 'W'}",
                 f"-GPSAltitude={abs(alt):.2f}", f"-GPSAltitudeRef={0 if alt >= 0 else 1}",
                 f"-DateTimeOriginal={r['time_local'][:19].replace('-', ':', 2).replace('T', ' ')}",
                 "-Make=Stereolabs", f"-Model={cam_cfg.get('model', 'ZED X')}",
                 f"-FocalLength={f_mm:.3f}", f"-FocalLengthIn35mmFormat={f35}",
                 "-overwrite_original", "-q", str(p), "-execute"]
    if not args:
        return True
    argfile = flight_dir / ".exif_args"
    argfile.write_text("\n".join(args) + "\n")
    try:
        subprocess.run(["exiftool", "-@", str(argfile)], check=False, timeout=600,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    finally:
        argfile.unlink(missing_ok=True)
    return True


def _read_csv(path: Path):
    try:
        with open(path, newline="") as f:
            return list(csv.DictReader(f))
    except FileNotFoundError:
        return []


def _yes(v):
    return "yes" if v else "**MISSING**"


def exposure_text(s: dict | None) -> str:
    """'0.64ms 3.2dB' for settings with exposure_time_us and analog_gain (mdB); '' if unknown."""
    if not s or s.get("exposure_time_us") is None or s.get("analog_gain") is None:
        return ""
    txt = f"{s['exposure_time_us'] / 1000:.2f}ms {s['analog_gain'] / 1000:.1f}dB"
    dg = s.get("digital_gain")
    return txt + (f" x{dg}" if dg not in (None, 1) else "")


def write_session_md(sdir: Path, data: dict, field: dict | None, cam_info: dict, cam_settings: dict):
    c = data.get("center")
    lines = [f"# Survey session {data['session']}", ""]
    lines += ["| | |", "|---|---|",
              f"| Field | {field['id'] if field else data['field_id']} {('- ' + field['name']) if field and field.get('name') else ''} |",
              f"| Date | {data['date']} |"]
    if data.get("survey_id"):
        lines.append(f"| Dashboard survey | {data.get('survey_name') or ''} ({data['survey_id']}) |")
    if c:
        lines.append(f"| Location | [{c[0]:.6f}, {c[1]:.6f}](https://www.google.com/maps?q={c[0]:.6f},{c[1]:.6f}) |")
    if field and field.get("area_ha"):
        lines.append(f"| Surveyed outline | ~{field['area_ha']} ha (from mission footprints) |")
    lines.append(f"| Flights | {len(data['flights'])} |")
    lines.append(f"| Images | {sum(f.get('images', 0) for f in data['flights'])} |")
    lines += ["", "Open `map.html` in a browser for the satellite view of every flight.", ""]

    notes = data.get("notes", {})
    lines += ["## Field notes (entered by the crew)", ""]
    for k, label in NOTE_FIELDS:
        lines.append(f"- **{label}:** {notes.get(k) or '_not entered_'}")
    lines.append("")

    lines += ["## Flights", "",
              "| Flight | Takeoff | Landing | Min | Images | Alt (m) | Trig (m) | Batt rest V (~%) | Land V | mAh | Pre panel | Post panel | Sun elev | Exposure |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for f in data["flights"]:
        lines.append("| F{n:02d} | {t0} | {t1} | {mins} | {img} | {alt} | {trig} | {rv} ({rp}%) | {lv} | {mah} | {pre} | {post} | {sun} | {exp} |".format(
            n=f["n"], t0=(f.get("takeoff") or "")[11:19], t1=(f.get("landing") or "")[11:19],
            mins=f.get("minutes", ""), img=f.get("images", 0), alt=f.get("mission_alt_m", ""),
            trig=f.get("trigger_dist_m", ""), rv=f.get("batt_rest_v", ""), rp=f.get("batt_rest_pct", ""),
            lv=f.get("batt_land_v", ""), mah=f.get("mah_used", ""), pre=_yes(f.get("pre_panel")),
            post=_yes(f.get("post_panel")), sun=f.get("sun_elev", ""),
            exp=exposure_text(f.get("exposure_lock")) or "see images.csv"))
    lines.append("")

    issues = []
    for f in data["flights"]:
        if not f.get("pre_panel") or not f.get("post_panel"):
            issues.append(f"F{f['n']:02d}: calibration panel missing ({'pre' if not f.get('pre_panel') else 'post'}).")
        if f.get("images", 0) == 0:
            issues.append(f"F{f['n']:02d}: no images captured (trigger problem?).")
        if f.get("geotag_gaps", 0):
            issues.append(f"F{f['n']:02d}: {f['geotag_gaps']} images with a pose gap > 250 ms.")
        if (f.get("sun_elev") or 90) < 35:
            issues.append(f"F{f['n']:02d}: low sun ({f['sun_elev']} deg) - long shadows, weaker indices.")
        if f.get("too_dark") is not None:
            issues.append(f"F{f['n']:02d}: photos too dark (first photos average {f['too_dark']} of 255).")
    lines += ["## Issues flagged automatically", ""] + ([f"- {i}" for i in issues] or ["- none"]) + [""]

    lines += ["## Calibration panel shots", "", "| File | Time | Sun elev |", "|---|---|---|"]
    for cimg in data.get("calibration", []):
        lines.append(f"| calibration/{cimg['file']} | {cimg['time'][11:19]} | {cimg.get('sun_elev', '')} |")
    lines.append("")

    lines += ["## Camera", "", f"- Model: {cam_info.get('model', '')} (serial {cam_info.get('serial', '')})",
              f"- Resolution: {cam_info.get('width', '')} x {cam_info.get('height', '')}, rectified left view, lossless TIFF",
              f"- fx/fy (px): {cam_info.get('fx', 0):.1f} / {cam_info.get('fy', 0):.1f}, cx/cy: {cam_info.get('cx', 0):.1f} / {cam_info.get('cy', 0):.1f}",
              f"- Settings at this report (read back from the camera): `{json.dumps(cam_settings)}`. "
              "Each flight's own exposure is in the Flights table and in `images.csv`.", ""]

    lines += ["## Files", "",
              "- `Fnn/images/` geotagged TIFFs (EXIF GPS), each with a `_mask.png` when part of the image is the "
              "drone itself (black = ignore). `Fnn/images.csv` per-image position, altitude, roll/pitch/yaw, exposure, brightness.",
              "- `Fnn/geo.txt` ready for OpenDroneMap. `Fnn/mission.waypoints` the mission as flown (opens in Mission Planner).",
              "- `Fnn/telemetry.csv` battery, GPS, mode, wind at 2 Hz. `Fnn/feedback.csv` the autopilot's own trigger log.",
              "- `calibration/` panel / grey-card shots, named `pre_Fnn` / `post_Fnn`.",
              "- See `../PROCESSING_GUIDE.md` for how to process.", ""]
    (sdir / "SESSION.md").write_text("\n".join(lines))


def write_map_html(sdir: Path, data: dict, field: dict | None):
    flights = []
    for f in data["flights"]:
        fd = sdir / f"F{f['n']:02d}"
        pts = [[float(r["lat"]), float(r["lon"])] for r in _read_csv(fd / "images.csv") if r.get("lat")]
        path = [[float(r["lat"]), float(r["lon"])] for r in _read_csv(fd / "telemetry.csv")[::2]
                if r.get("lat") and float(r["lat"]) != 0]
        flights.append({"name": f"F{f['n']:02d}", "images": pts, "track": path})
    payload = {"flights": flights, "field": field.get("polygon", []) if field else [],
               "center": data.get("center"), "title": data["session"]}
    html = """<!doctype html><html><head><meta charset="utf-8"><title>%TITLE%</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#m{height:100%;margin:0;font-family:sans-serif}#t{position:absolute;z-index:999;top:8px;left:50px;background:#fff;padding:4px 8px;border-radius:4px}</style>
</head><body><div id="t">%TITLE%</div><div id="m"></div><script>
const D = %DATA%;
const m = L.map('m');
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
  {maxZoom: 20, attribution: 'Esri World Imagery'}).addTo(m);
const colors = ['#ffeb3b','#00e5ff','#ff4081','#76ff03','#ff9100','#e040fb','#ffffff'];
const all = [];
if (D.field.length > 2) { const p = L.polygon(D.field, {color:'#fff', weight:2, fill:false, dashArray:'6 4'}).addTo(m).bindTooltip('field outline'); all.push(...D.field); }
D.flights.forEach((f, i) => {
  const c = colors[i % colors.length];
  if (f.track.length) { L.polyline(f.track, {color:c, weight:2, opacity:.8}).addTo(m).bindTooltip(f.name); all.push(...f.track); }
  f.images.forEach(p => { L.circleMarker(p, {radius:3, color:c, fillOpacity:1, weight:0}).addTo(m); all.push(p); });
});
if (all.length) m.fitBounds(all, {padding:[30,30]}); else if (D.center) m.setView(D.center, 17); else m.setView([16.8, 81.5], 13);
</script></body></html>"""
    html = html.replace("%TITLE%", data["session"]).replace("%DATA%", json.dumps(payload))
    (sdir / "map.html").write_text(html)


PROCESSING_GUIDE = """# Processing guide (read me before touching the data)

Every session folder is one survey of one field on one day: `YYYY-MM-DD_FLD-xxx` (a second survey
of the same field that day gets `_2`). The survey is the one active on the dashboard; its name and
id are in `SESSION.md` and `session.json`. Start with its `SESSION.md`:
it tells you where the field is (Google Maps link), what the crew noted, every flight, and any
problems found automatically (missing calibration panels, flights with no images, low sun).
`map.html` shows every flight track and image position on satellite imagery.

## What is in a flight folder (`Fnn/`)
- `images/*.tif` - lossless 8-bit RGB TIFF, rectified left camera. EXIF holds GPS position and focal length.
- `images/*_mask.png` - where part of every photo is the drone itself (a landing skid in view), an
  image mask per photo: black = ignore. Use the masks together with the photos; WebODM pairs
  `F01_0001_mask.png` with `F01_0001.tif` and leaves the black part out. Metashape needs them
  imported separately (see Orthomosaic).
- `images.csv` - one row per image: UTC + local time, lat/lon, altitude (MSL and above takeoff),
  roll/pitch/yaw (degrees), ground speed, camera exposure and gain, `brightness` (mean pixel value
  0-255 outside the mask). `pose_gap_ms` is the spacing of the telemetry samples used for
  interpolation; large values mean a less certain position.
- `geo.txt` - drop-in geolocation file for OpenDroneMap / WebODM.
- `mission.waypoints` - the mission flown, as downloaded from the Pixhawk (open in Mission Planner).
- `telemetry.csv` - 2 Hz log of battery voltage/current/mAh, GPS fix, flight mode, wind.
- `feedback.csv` - the autopilot's own record of every trigger (independent cross-check).

## Calibration
`calibration/pre_Fnn_*.tif` and `post_Fnn_*.tif` are panel shots taken on the ground before and
after flight nn. Use them to normalise each flight (empirical line / per-channel scaling). A flight
without both panels is flagged in SESSION.md - treat its absolute index values with caution.

ZED X phase (RGB only): images are gamma-encoded sRGB. Linearise before ratio indices
(VARI, NGRDI, GLI, ExG). White balance is fixed; exposure and gain were set by the camera's
auto-exposure when the drone reached survey altitude and then locked for the rest of that flight
(Exposure column in SESSION.md, and per image in `images.csv`), so values are comparable within a
flight. Panel shots are taken on auto-exposure (their settings are in `calibration.csv`); use them
to compare across flights and days.

## Orthomosaic
Multiple flights of the same session can be processed together. Geotags are plain GPS (about
1-3 m); use GCPs for multi-date alignment.

WebODM: create a task with the flight's `images/` including the `_mask.png` files (and optionally `geo.txt`).

Agisoft Metashape:
1. Add the flight's `.tif` photos (not the masks). Their positions load from the EXIF GPS.
2. File > Import Masks: Method From File, file name template `{filename}_mask.png`, apply to All
   cameras, then pick the flight's `images/` folder.
3. Open one photo and check that the skid is the masked (shaded) part. Agisoft's manual does not say
   which colour it treats as masked. If everything except the skid is shaded, the masks are the
   wrong way round for Metashape: stop and tell Jom.
4. Align Photos > Advanced: Apply masks to Key points. Without it the masks only count for the depth
   maps and the orthomosaic, and the skid, at the same spot in every photo, can give false tie points.
5. If photos show NC (not calibrated), or Tools > Camera Calibration is far off: pixel size 0.003 mm,
   focal length 2.175 mm. The EXIF has the focal length but no pixel size.

Older photos say `ZED X 4mm` in the EXIF and newer ones `ZED X 2.2mm` (the same camera); processed
together they become two calibration groups, which is fine. The photos are rectified (the ZED SDK has
already removed the lens distortion); Metashape's manual warns against warped photos, so if alignment
comes out poor, look at this first.
"""


def write_processing_guide(root: Path):
    p = root / "PROCESSING_GUIDE.md"
    if not p.exists() or p.read_text() != PROCESSING_GUIDE:
        p.write_text(PROCESSING_GUIDE)
