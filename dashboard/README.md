# Survey dashboard

Draw the field, get battery-sized sorties, upload each one to the Pixhawk as an AUTO mission, and
resume across battery swaps until the whole field is photographed. Mission Planner stays connected
on the radio as the backup ground station the whole time.

```
dashboard/
  backend/      FastAPI + pymavlink (Python 3.10+): planning, splitting, mission upload, coverage
    surveydash/   the dashboard package (python -m surveydash)
    devsim/       stand-in vehicle for UI work without SITL (python -m devsim)
    tests/        unit tests, protocol tests, end-to-end drill against devsim
  frontend/     Vite + React + TypeScript + Leaflet (Node 20.19+ or 22.12+): the field UI
```

The original plan was to build this from the CSE juniors' `mission_planner`. That code was not
available when this was written, so it is a fresh build on the same stack (FastAPI, WebSocket,
Vite, Leaflet). If their code turns up, compare their UI ideas and tests against this and credit
them here.

## Safety model

The safety rules in the root `ground-rules.md` are enforced in code, not left to convention.

| Rule | Where it is enforced |
|---|---|
| Never arm, take off, change mode or fly in GUIDED | `safety.SafeSender` is the only path to the autopilot. It allows heartbeats, two read-only requests and the mission upload/download handshake, and refuses everything else with `SafetyViolation`. `tests/test_mission_safety.py` checks the allowlist and scans the source for any way around it. |
| Missions only change on the ground | `SafeSender` refuses `MISSION_COUNT` / `MISSION_ITEM_INT` while the vehicle reports armed. The upload endpoint also checks before it starts. |
| Upload only what the planner meant | `safety.validate_mission` re-checks every item before upload: only the six commands the planner uses, takeoff first, RTL last, one altitude (10–120 m), every waypoint near the field and within `limits.max_home_distance_m` of home, the camera off before RTL, and headings (`CONDITION_YAW`) only for a turned camera, each the planned one for its pass and present on every camera-on leg. |
| Know what is on the autopilot | Every upload is read back and compared item by item. The mission is read back again on reconnect and on arming, and `MISSION_CURRENT.total` is watched in case someone else changed it. |
| Our sysid is not 255 | `config.validate` refuses 255 (Mission Planner's). The default is 245/191. |
| AUTO starts at the takeoff | ArduCopter resets the mission on every disarm (4.7.2 SITL; the same code is in 4.6.3, which the drone runs), so after an interrupted sortie the next upload still starts at the takeoff without a reboot (checked in SITL, 9 Nov). As a safety net, if `MISSION_CURRENT` ever shows a stopped mission part-way through while disarmed, the dashboard says "Reboot the Pixhawk before arming". |
| Coverage is never over-claimed | A pass only counts as photographed while the drone flies it continuously in AUTO with fresh telemetry. Anything uncertain is flown again (`progress.py`). |

The pilot always arms in Loiter and switches to AUTO on the RC. The dashboard only tells them when.

## Running it

### On any laptop, with devsim (UI work, demos)

devsim is a small fake vehicle. It is not ArduPilot and proves nothing about the real autopilot.

```bash
cd dashboard/backend
python3 -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m devsim --auto-pilot                        # terminal 1: flies every sortie you upload
python -m surveydash -c config.devsim.yaml           # terminal 2
```

```bash
cd dashboard/frontend
npm install
npm run dev                                          # terminal 3: http://localhost:5173
```

`npm run build` writes `frontend/dist/`, which the backend serves itself at http://localhost:8000.
Use the Vite dev server while changing the UI; it reloads on save and proxies `/api` and `/ws` to
the backend.

devsim options: `--speedup 4` runs the flight 4x faster; `--interrupt-sortie 2` has the pilot RTL
part-way through the second flight, to exercise resume. Without `--auto-pilot`, type pilot
commands into its terminal: `arm`, `auto`, `loiter`, `rtl`, `land`, `reboot`, `panel`, `status`.

### Against ArduPilot SITL (proof before hardware)

See `docs/reference.md` R12. In short: start SITL wired like the Jetson (R10), the capture service
against it (R7), then `python -m surveydash -c config.sitl.yaml`, and fly with MAVProxy as the pilot.

### On the Jetson

The Jetson's config is `deploy/jetson/surveydash.yaml`, tracked in git (`/etc/surveydash.yaml` links to it;
`config.example.yaml` lists every option): mavlink-router feeds the
dashboard on UDP 14561, and the UI is served on port 8000 over the hotspot and Tailscale. The
systemd unit and mavlink-router config are in `deploy/jetson/` (`sudo ./deploy/jetson/setup-services.sh`,
see `docs/jetson-setup.md`).

## Using it in the field

The panel on the right reads top to bottom like the crew card. The box at the top always says the
one thing to do next.

1. **Field.** Draw the boundary on the map (click the corners; click the first corner or press
   Enter to finish), or import a Google Earth `.kml`, `.geojson` or Mission Planner `.poly`.
   "Corner at drone" adds the drone's GPS position as a corner, so you can walk the bunds with it.
2. **Plan.** Altitude, speed, overlaps and lane direction. The result shows GSD, footprint, lane
   spacing, trigger distance and the motion blur at the camera's exposure. The geometry matches
   Mission Planner's Survey (Grid) for a camera with nothing in view (the 4 mm profile: 13 m lanes
   and a 5.4 m trigger at 30 m). The drone's camera (profile `zedx-2.2mm`) sees its own left skid, so
   its plans use the clear middle of the image: 12.2 m lanes and a 10 m trigger at 30 m.
3. **Fly.** The checks list everything that blocks or warns. "Upload sortie N" asks once more, then
   writes the mission, reads it back and compares it. Arm in Loiter, switch to AUTO. During the
   flight the map turns each pass white as it is photographed. After landing: post panel, swap the
   battery (the Pixhawk reboots), and upload the next sortie. If a sortie was cut short, the next
   one starts two trigger distances before where the photos stop.

Coverage can be corrected by hand under Fly → Passes, while disarmed. Each change is logged.
Every sortie can be downloaded as a `.waypoints` file for Mission Planner (Plan → Load WP File)
in case the dashboard is down.

Once a sortie has flown, the plan is fixed. To fly the field again on another day, use
Field → New survey with "Use this survey's boundary".

### Camera profiles

`camera` in the config names one of the profiles in `cameras` (`config.py` has
`zedx-2.2mm`, the drone's camera, and `zedx-4mm`). A new camera, e.g. the MicaSense RedEdge-P, is one
more profile (name, focal length, sensor size, image size, longest exposure, `blocked_px`) and then
`camera: <its name>`; nothing else changes. `blocked_px` lists the parts of the image the drone
covers, as `[x0, y0, x1, y1]` pixels. The capture service masks the same area in every photo
(`camera.mask_px` there must match; a test checks the defaults). Across the lanes the plan keeps the
clear part symmetric about the image centre: passes alternate direction and the drone faces the way
it flies, so a skid on the left of the image is left of the track on one pass and right of it on the next.

### Camera turned 90°

**Not flown yet.** The software was built and tested in SITL on 16 Nov (`tests/sitl_turned_camera.py`,
Copter-4.6.3); the new camera mount is still being made.

Profile `zedx-2.2mm-turned`. `mount_yaw_deg` says where the image's top edge points, clockwise from the drone's nose (0 = forward, 90 = the drone's right). When it is not 0 the
plan carries a yaw offset and every sortie holds the drone turned on each lead-in, pass and overshoot
(`CONDITION_YAW` after every waypoint, see `mission.py`), so the image's top edge still leads and the
skid, now along the top or bottom edge, costs trigger distance instead of lane width: 23.9 m lanes and
a 9 m trigger at 30 m instead of 12.2 m and 10 m, about half the passes. The drone turns while it
crosses to the next lane. "Camera top facing the direction of travel" in the Plan tab still works: off,
the image's long side runs along the lanes and the drone turns to suit. To switch:
1. Turn the camera, take a test shot on the ground and measure the skid band in it. Put the band in
   the profile's `blocked_px` and the turn in `mount_yaw_deg` (90 if the skid shows along the bottom
   edge, -90 along the top).
2. `/etc/surveycam.yaml`: the same band as `camera.mask_px` and the same `camera.mount_yaw_deg`;
   restart surveycam. `deploy/jetson/surveydash.yaml`: `camera: zedx-2.2mm-turned`; restart surveydash.
   Until both agree the upload checks block ("Capture service is set up for another camera mount").
3. Start a new survey. A survey planned for the other camera is blocked until it is planned again.

Turning back is the same with `zedx-2.2mm` and its mask.

## How it works

```
 browser ── REST (commands) ──▶ api.py ──▶ controller.py ──▶ link.py ──SafeSender──▶ autopilot
    ▲                                         │   ▲              │ (thread)
    └──── WebSocket (state 4 Hz, job, events) ┘   └── events ────┘
                                              └── capture.py ──HTTP──▶ capture service /camera/status
                                                                          + POST /session/survey
```

The capture service files photos under the dashboard's active survey: the dashboard sends the
survey's id, name and boundary once it has a boundary, and again whenever they change. Each survey
gets its own session folder on the Jetson (one per day), even when two fields are flown from the
same spot. "New survey" is refused while armed. If the capture service has not taken the survey, or
GPS puts the drone more than 300 m from its boundary, the checks warn that photos will not go to
this survey's folder.

The controller runs on the asyncio loop and is the only code that changes the job, so there are
no locks around job state. The MAVLink thread only updates a telemetry snapshot and queues events
(arm/disarm, mode, waypoint reached, position samples, reboots, STATUSTEXT). The controller drains
them every 250 ms in order.

| Module | Job |
|---|---|
| `optics.py` | footprint, GSD, lane spacing, trigger distance from altitude, sensor and overlaps; leaves out the image parts the drone covers; the drone's heading offset for a camera turned on its mount |
| `planner.py` | clips lanes against the real polygon (concave fields give several passes per lane), picks the fewest-turns direction, orders passes boustrophedon from the corner nearest home |
| `mission.py` | one sortie as an AUTO mission (below), `.waypoints` export, read-back comparison |
| `splitter.py` | time per sortie (climb, transit, passes, turns, RTL, landing) and the split into sorties that fit the pack; ends sorties on pass boundaries and rebalances so the last one is not a stub |
| `energy.py` | resting voltage to charge (same curve as the capture service), endurance from `docs/flight-log.csv` |
| `progress.py` | coverage per pass and the resume point |
| `checks.py` | the pre-upload checks and the next-action prompt, as pure functions |
| `protocol.py` | mission upload / download state machines with retries; ignores replies meant for Mission Planner |
| `link.py` | the MAVLink thread: telemetry, events, resting voltage, reboot detection |
| `safety.py` | outbound allowlist, mission validation, sysid rule |
| `store.py` | one JSON file per survey under `data_dir/jobs/`, written atomically |

A sortie mission:

```
0 home · 1 TAKEOFF alt · 2 DO_CHANGE_SPEED speed
for each pass:  WAYPOINT lead-in · WAYPOINT entry · DO_SET_CAM_TRIGG_DIST d (shoot now)
                · WAYPOINT exit · DO_SET_CAM_TRIGG_DIST 0 · WAYPOINT overshoot
RETURN_TO_LAUNCH
```

The camera is off in every turn, so there are no banked shots. ArduCopter flies straight through
the collinear waypoints without stopping. With a turned camera a `CONDITION_YAW` (the pass heading)
follows the takeoff and every waypoint; `mission.py` explains the order.

Sortie times come from the drone's own flight parameters (config `vehicle`: climb, descent, RTL speed,
acceleration and jerk; defaults are our drone's values, mapped to their Mission Planner names in
`docs/drone-params.md`). Every straight leg is timed with ArduCopter's jerk-limited acceleration; in
SITL with the drone's motion parameters this was within 3 % of the real sortie times. The survey speed
is per survey (Plan → Survey speed), with `survey_defaults.speed_ms` as the default for new surveys.

Sortie 1 is sized for the pack on the drone now (resting charge minus `energy.reserve_pct`). Later
sorties are forecast for a full pack and re-split for real when that pack is measured. Until
`docs/flight-log.csv` has three measured flights, endurance comes from `energy.full_pack_minutes`,
and the UI flags it as a placeholder.

## API

Commands are REST calls. Refusals are HTTP 409 with `{"message", "checks": [{id, level, label, detail}]}`.

| | |
|---|---|
| `POST /api/jobs` `{name, boundary?}` | new survey (becomes active) |
| `POST /api/jobs/{id}/activate` | open a saved survey |
| `PUT /api/job/name` `{name}` | rename |
| `PUT /api/job/boundary` `{boundary: [[lat, lon], ...]}` | set the outline and replan (refused once flown) |
| `PUT /api/job/params` `SurveyParams` | set the parameters and replan (refused once flown) |
| `POST /api/job/passes/{id}` `{covered}` | correct coverage by hand (disarmed) |
| `PUT /api/battery/manual` `{rest_v}` | pack voltage from a meter, or `null` for telemetry |
| `POST /api/job/upload` `{expected_n?}` | upload, read back and verify the next sortie |
| `POST /api/job/verify` | read the autopilot's mission back and compare |
| `GET /api/job/sorties/{n}/mission.waypoints`, `/api/job/next/mission.waypoints` | Mission Planner files |
| `GET /api/job/export.geojson`, `/api/job/boundary.poly` | boundary and passes |
| `GET /api/state` | the same payload as the WebSocket `hello` |

The WebSocket `/ws` only pushes; the client never sends commands on it.

| `type` | When | Content |
|---|---|---|
| `hello` | on connect | `config`, `job`, `jobs`, `log`, `state` |
| `state` | every 250 ms | `vehicle`, `battery`, `capture`, `progress` (coverage), `fc` (mission on the autopilot), `prompt`, `checks` |
| `job` | when the job or forecast changes | `job` (with `forecast.plan_sorties`), `jobs` |
| `event` | each log line | `{t, level, text, source}` |

The TypeScript types are in `frontend/src/api/types.ts`; they mirror `backend/surveydash/models.py`
and the payloads built in `controller.py`.

## Changing the UI

```
frontend/src/
  api/          types.ts (server shapes), http.ts (every command), socket.ts (live updates)
  state/        store.ts (one store: server state + view settings), actions.ts, useStale.ts
  map/          MapView (Leaflet), BoundaryLayer, PlanLayer, VehicleLayer, MapToolbar
  features/     status/ prompt/ field/ plan/ fly/ log/ — one folder per part of the screen
  components/   Button, Pill, Section, Readout, NumberField, ConfirmBar, Notice, Icon
  lib/          format, sortieColors, boundaryImport (+ test), geo, theme
  styles/       tokens.css (every colour and size, light and dark), base.css
```

- Colours, fonts and sizes come from `styles/tokens.css`. Do not write hex values in components;
  add a token (in both the light and the dark blocks) if one is missing.
- Status colours (good / warning / critical) always come with an icon and a word.
- Sortie colours are in `lib/sortieColors.ts`: picked for satellite imagery, in a fixed order, each
  line drawn on a dark casing and labelled S1, S2… Validate any change with the dataviz palette checker.
- Read state with `useStore(selector)`. Return primitives or stored references from the selector,
  never a new array or object (`s => [a, b]`, `s => x ?? []`): React re-renders forever (error #185).
- The server plans. The browser only draws what the server sent and sends commands; do not
  re-implement planning or checks in TypeScript.
- Live values must not look current when they are not: use `useStale()`.
- New panel: add a folder under `features/`, compose it from `components/ui.tsx`, and register it
  in `App.tsx`.

## Tests

```bash
cd dashboard/backend && python -m unittest discover -s tests     # ~90 s, includes the devsim drill
cd ../frontend && npm test && npm run build                      # import parsers, types, bundle
```

`tests/sitl_turned_camera.py ~/ardupilot` (Linux, SITL built) plans one field for the turned and the
forward camera, uploads and reads back each sortie and flies it in a 4 m/s wind, then checks the
heading on every lead-in, pass and overshoot, and where each photo was taken.

`tests/test_drill.py` flies a whole field against devsim through the real link and API: four or
more sorties, battery swaps, a pilot RTL part-way through a sortie, a resume mid-pass, and the
reboot-before-arming warning (devsim keeps the mission index; real Copter resets it on disarm). The same drill passed against SITL on 9 Nov (docs/reference.md R12).

## Not done yet

- A real paddy field. The R12 drill passed in SITL on 9 Nov, the first multi-sortie survey on the
  real drone flew on 13 Nov, and four campus tests on 14–15 Nov (`docs/timeline.md`).
- A tile cache. The map loads Esri and OpenStreetMap tiles in the browser, so the laptop needs
  internet or tiles it has already loaded. Esri imagery is capped at zoom 18, because zoom 19 is
  missing over much of rural Andhra Pradesh.
- No login. Anyone on the Jetson hotspot or Tailscale can open the page. They cannot fly the
  drone, but they could upload a sortie while it is disarmed. Keep the hotspot password private.
