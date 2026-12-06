# jetson-survey: Pixhawk-triggered ZED X capture with automatic bookkeeping

The dashboard (`dashboard/`) plans the survey, or Mission Planner's Survey (Grid) as a fallback, and the
Pixhawk flies it in AUTO. It fires the camera every *d* metres over the survey (the mission's
DO_SET_CAM_TRIGG_DIST, AUTO only). The Jetson receives each trigger over TELEM2, grabs the next ZED X
frame, interpolates the drone's position/attitude to that frame's exposure time, and writes a
lossless, geotagged TIFF to the NVMe. Everything else (sessions, field IDs, calibration panels, battery
stats, README, map) is automatic.

Tested end to end against ArduCopter 4.7.2 SITL (`tests/sitl_test.py`): 51 triggers -> 51 images,
matching the autopilot's own trigger log; Mission Planner-style "Trigger Camera NOW" and an RC
trigger switch both reach the Jetson; the Jetson's STATUSTEXT reminders are forwarded to the GCS link.

## 1. Wiring (UART)

| Pixhawk V6X TELEM2 (JST-GH 6) | Jetson 40-pin header |
|---|---|
| pin 2 TX | pin 10 (UART1 RX) |
| pin 3 RX | pin 8 (UART1 TX) |
| pin 6 GND | pin 6 or 9 (GND) |
| pin 1 +5V | **not connected** |

Both sides are 3.3 V. On JetPack 6 this port is `/dev/ttyTHS1` (`serial@3100000`, checked on L4T 36.5.2;
it was `ttyTHS0` on JetPack 5).
Loopback test before wiring: short pins 8-10, then
`sudo stty -F /dev/ttyTHS1 115200 raw -echo; sudo cat /dev/ttyTHS1 & echo test | sudo tee /dev/ttyTHS1`.

## 2. ArduPilot parameters

**In SITL**, load `ardupilot/params/survey_capture.parm` (Mission Planner: Full Parameter List -> Load from
file, write, reboot; `docs/reference.md` R3). **Never load it onto the real drone**: apply the changes
listed in `docs/drone-params.md` one by one instead. The file sets SERIAL2 to MAVLink2 @ 921600,
CAM1_TYPE=5 (MAVLink), CAM_AUTO_ONLY=1, CAM_MAX_ROLL=10, CAM1_INTRVAL_MIN=0.5, and RCn_OPTION=9 on a
spare switch (camera trigger, used for panel shots and tests; RC12 on our drone, RC8 in SITL; set
`reminders.panel_rc_channel` to match).

## 3. Jetson software

Exact versions and the full procedure are in `docs/jetson-setup.md` (JetPack 6.2.3 / L4T 36.5.2).

1. `cat /etc/nv_tegra_release`. The ZED Link Duo driver must be built for **exactly** that L4T patch
   version; if Stereolabs has no build for it, move L4T to a version they do have *first*. Then the
   ZED SDK (say yes to the Python API).
2. Freeze the L4T packages and the driver so an `apt upgrade` can't break the GMSL driver:
   `sudo apt-mark hold $(dpkg -l 'nvidia-l4t-*' | awk '/^ii/{print $2}') stereolabs-zedlink-duo`
   (redo after installing anything that pulls in new `nvidia-l4t-*` packages, e.g. `nvidia-jetpack`).
3. Check the camera with the safe tests: `python3 tools/cam_test.py` then `python3 tools/cam_cycle.py`
   (one process each, never under `timeout`, never in a retry loop).
4. Mount the NVMe data area at `/data` (skip if the OS itself is on the NVMe).
5. Copy this folder to the Jetson (or `git pull` the clone) and run `sudo ./deploy/install.sh`.
   It (re)starts `surveycam` but does **not** enable it at boot.
6. Edit `/etc/surveycam.yaml` (battery cells, camera mask; `camera.type: fake` to test without the
   camera), then `sudo systemctl restart surveycam`. Logs: `journalctl -u surveycam -f`.
7. Once the camera has run stable under the service: `sudo systemctl enable surveycam`.

## 4. Bench test (props off)

The full bench test for the props-on drone is `docs/bench-test.md`. The short version:

- [ ] Mission Planner Messages shows `CAM READY FLD-xxx ...GB free` about a minute after power-up
- [ ] Flick the panel switch (RC12 on our drone): `CAM: pre_F01 panel saved`, and a TIFF appears in `calibration/`
- [ ] Field page `http://<jetson-ip>:8080` shows the preview, GPS and battery
- [ ] Take it outside for GPS, then check the session folder name has a field ID instead of `NOFIX`

## 5. Planning (ZED X 2.2 mm, the drone's camera)

Plan with the dashboard: its camera profile `zedx-2.2mm` has the lens and the part of the image the
drone covers. The camera is the wide ZED X (factory fx 735 px, rectified 725 px at 1920 x 1200, about
106 x 79 degrees), not the 4 mm one the early plans assumed. The left landing skid is in view
(x 150-470 px, full height): every photo gets a mask, and because passes alternate direction the
plans use only the clear middle 980 px across the lanes.

| Altitude | GSD | Whole footprint | Used across x along | Lane spacing (70 % side) | Trigger every (80 % front) |
|---|---|---|---|---|---|
| 30 m | 4.1 cm/px | 80 x 50 m | 41 x 50 m | 12.2 m | 10.0 m |
| 40 m | 5.5 cm/px | 106 x 66 m | 54 x 66 m | 16.3 m | 13.3 m |

Mission Planner's Survey (Grid) for comparison: focal 2.17 mm, sensor 5.76 x 3.6 mm, image 1920 x 1200,
"Camera top facing forward" ticked. It knows nothing of the skid, so its lanes come out twice as far apart.

Exposure: auto on the ground, capped at 1.5 ms (5 m/s x 1.5 ms = 7.5 mm, under 0.2 px at 30 m) and
metered away from the skid, then locked for the rest of the flight once the drone reaches survey
altitude (`CAM: Fnn exposure locked ...`). `CAM: LIGHT TOO LOW` means the auto-exposure is at its limits:
too dark to survey.

## 6. Field routine (crew card)

The printable version for the crew, with switches and what each message means: `docs/crew-card.md`.


1. Battery in -> wait for **CAM READY** in Mission Planner (~1 min). Read the `CAM: batt ... rest ~xx%` line.
2. Once per field: open the field page on a phone, check the preview, fill in the notes (field, owner, stage, crew, sky).
3. Hold the drone ~1 m over the panel/grey card (no shadow on it) -> flick the panel switch (RC12) -> **pre_Fnn panel saved**.
4. Upload the survey, arm, fly. `CAM: Fnn armed, recording`. A *NO pre-flight panel* warning means step 3 was missed.
5. After landing: `CAM: Fnn done N img. Do post panel` -> panel shot -> **safe to unplug**.
6. Swap battery, repeat from 1.

## Output layout

```
/data/surveys/
  fields.json  state.json  PROCESSING_GUIDE.md
  2026-11-03_FLD-007/                 one dashboard survey on one day (FLD = field)
  2026-11-03_FLD-007_2/               a second survey of the same field that day
    SESSION.md  session.json  map.html
    calibration/  pre_F01_01.tif  post_F01_01.tif  calibration.csv
    F01/ images/F01_0001.tif F01_0001_mask.png ...  images.csv  geo.txt  telemetry.csv  feedback.csv  mission.waypoints
```

The dashboard tells the service which survey is active (`POST /session/survey`), and that survey
names the session. A new boundary is a new field; a survey with the same boundary as an earlier one
("Use this survey's boundary") stays on that field. Without the dashboard, or more than
`session.survey_radius_m` (300 m) from the survey's boundary, the session is (today, the field within
`session.match_radius_m` of the GPS position), as before.

## Running the SITL test yourself

Build ArduCopter SITL, then `python3 tests/sitl_test.py /path/to/ardupilot` (uses the fake camera).
