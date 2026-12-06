# Timeline: what was built, when, and what's left

All dates are 2026. They come from the git history, `findings.md` and the test records. Where a date
was not written down at the time, this file says so.

**The goal:** survey a whole paddy field in one visit, with the dashboard's battery-sized sorties and
swaps. The result is one session folder that someone can turn into an orthomosaic without asking the
crew anything.

**Where it stands (19 Nov):** everything up to the field survey works on the real drone, including
four large multi-sortie tests on campus. Still open: a real paddy field, an orthomosaic, and flight time
learned from real sorties ([What's left](#whats-left)).

## How it went

### 4 Nov: design decisions
- The dashboard uploads AUTO missions and never flies in GUIDED: with `CAM_AUTO_ONLY` there would be no
  photos, and the mission would live off the autopilot.
- The dashboard needs its own MAVLink system id (pymavlink and Mission Planner both default to 255).
- Battery charge comes from the pack's resting voltage on a Li-ion curve, not ArduPilot's %, which reads
  100 % after every boot.

### 7 Nov: SITL and the capture service
- ArduCopter 4.7.2 SITL and Mission Planner on the dev VM (`ros-vm`). An AUTO survey flown from the RC
  switch took 49 photos, one every 5.4 m.
- The capture service (`capture/`, surveycam) imported into this repo. Its automated SITL test passes:
  51 triggers, 51 images, matching the autopilot's log.
- Fixes: `sitl_test.py` fails clearly on busy ports; `WPNAV_SPEED 500` in the SITL parameters (photos
  had been taken at 25–28° pitch at 9 m/s); Li-ion resting-voltage curve.

### 8 Nov: the Jetson on JetPack 7 fails; the dashboard is built
- The Jetson came with JetPack 7.2.1 / L4T 39.2.1. The ZED X opened once per boot, then the camera
  processor panicked (Stereolabs had no driver for that exact L4T). `install.sh` moved to a venv.
- Survey dashboard built (`dashboard/`, committed early 9 Nov): camera-based grid, sortie splitter,
  verified AUTO upload, resume after swaps, pilot prompts, and a safety layer that refuses GUIDED, arm
  and mode commands. 68 tests against devsim. The CSE juniors' `mission_planner` was not available, so
  it was built fresh on the same stack.

### 9 Nov: Jetson reflashed, camera fixed, SITL drill passed
- Jetson reflashed to JetPack 6 on the NVMe from a VMware VM (`jetson-reflash.md`), upgraded to
  **JetPack 6.2.3 / L4T 36.5.2**, with the exact-match ZED Link Duo driver 1.4.4 and ZED SDK 5.5.1.
  Stability test: a 180 s grab, 10 open/close cycles in one process plus 3 separate runs, a 15-minute
  soak and 6 service restarts, with no camera-processor errors (`jetson-setup.md`).
- Capture service: closes the camera cleanly on stop, uses the factory calibration, and counts a
  Pixhawk reboot while disarmed as a battery swap.
- **SITL drill (`reference.md` R12) passed:** a ~10-acre field in 4 sorties with 3 reboots as swaps,
  one sortie cut short by a pilot RTL and resumed. 14/14 passes covered, one session folder, 636 TIFFs
  = 636 survey CAM lines in the logs, and every uploaded sortie matched a scripted read-back on
  Mission Planner's port.
- Found: ArduCopter resets the mission at every disarm, so the next sortie starts at the takeoff
  without a reboot.

### 10 Nov: no silent photo-less flights
- A SITL run took 0 photos in 4 sorties: SITL had been started from the wrong folder and came up with
  `CAM1_TYPE 0`. Now the capture service warns, the dashboard blocks uploads while `CAM1_TYPE` is not 5,
  and pops up "no photos" in flight and at landing.
- Arming and disarming on the ground (for a forgotten panel shot) no longer counts as a flown sortie.
- Persistent journal on the Jetson, so logs survive a power pull.

### 11 Nov: the real drone's parameters; Jetson services
- The drone turned out to run **ArduCopter 4.6.x**, not 4.7.2. Its parameters were reviewed against an
  export (`ardupilot/params/snapshots/`): 7 changes, panel switch on RC12, critical battery → Land
  (`drone-params.md`). 6S 16 Ah battery failsafes in `battery_liion_6s16ah.parm`.
- Sortie times now use the drone's own speeds, accelerations and jerk: within −0.3 % to +2.6 % in SITL.
- Each dashboard survey gets its own capture session folder.
- Dashboard installed on the Jetson; mavlink-router v4 built; `setup-services.sh` written.

### 12 Nov: link works both ways; endurance measured
- **Endurance:** one pack hovered with the full payload until the low-battery RTL at 27:49. A full
  pack is about 34 min, so 24 min per sortie at a 30 % reserve. The current sensor agreed with the
  charger within 1.6 %. All-up weight 4.8 kg (`battery.md`). The Jetson's 12 V lead had a loose contact.
- **UART:** the first 16 bytes of every frame arrived as zeros. Fixed by running the Jetson's UART in
  PIO both ways (`deploy/jetson/uart-rx-pio.sh`). Pixhawk ↔ Jetson works through mavlink-router;
  mavlink-router, surveycam and surveydash all start at boot.
- **Swap fix:** after a swap the capture service tells the Pixhawk the real charge of a partly used
  pack (needs `BATT_OPTIONS 1`).
- **Jetson-lost alert:** a Lua script on the Pixhawk (`ardupilot/scripts/jetson_watch.lua`) warns in
  Mission Planner when the Jetson goes quiet; passing in SITL.
- Crew card drafted; the Jetson's dashboard config moved into git.
- Bench test written for the props-on drone (`bench-test.md`).

### 13 Nov: first multi-sortie survey on the real drone
- Bench Part A passed (A1–A4 and A8 just after midnight, A6–A7 an hour later). A5, outdoors, found
  that panel shots had no EXIF GPS: fixed the same day.
- **Survey "test 2"** (`field-test-multisortie.md`): 10 passes at 30 m in 4 sorties; the pilot RTL'd
  sortie 2 mid-pass and sortie 3 resumed it, 10/10 covered. 278 images = the survey CAM lines in the
  logs. Every upload read back and matched; when Mission Planner's Write WPs replaced a sortie on
  purpose, the dashboard caught it and uploaded again. EXIF GPS within 30 cm of the autopilot's trigger
  positions. The swap fix set the charge of three partly used packs correctly. The Jetson-lost script
  ran on the drone.
- **The photos were unusable: far too dark.** Flown near sunset with a locked exposure that had never
  been tuned outdoors. Fixed: auto-exposure on the ground, locked per flight at survey altitude, and
  `LIGHT TOO LOW` / `PHOTOS TOO DARK` warnings.
- **The camera is the wide 2.2 mm ZED X**, and the left landing skid is in every frame. Camera profiles
  added (`zedx-2.2mm`), every photo gets a skid mask, and plans use the clear middle of the image:
  12.2 m lanes and a 10 m trigger at 30 m.
- Fixes: swap-fix confirmations lost to a message-timing bug; the capture service and dashboard
  overriding each other's telemetry rates.

### By 15 Nov: bench and first-flight checks finished (exact dates not recorded)
- Bench run on the PM03D 12 V (Part B): drone power, current draw, upload on drone power, swap fix,
  power pull.
- Jetson-lost alert checked on the drone by pulling the Jetson's 12 V.
- Exposure lock and skid masks deployed and flown in daylight.
- Crew card printed and handed to the crew.

### 14 Nov
- Metashape steps for the skid masks added to the processing guide that every session folder gets
  (`PROCESSING_GUIDE.md`, written by `capture/surveycam/report.py`).

### 14–15 Nov: four campus tests
- Four multi-sortie surveys over a large open area on campus, flown as if it were a paddy field:
  dashboard sorties, battery swaps, resume, and every survey's photos in one session folder (on the
  Jetson under `~/Desktop/surveys`).
- Flown with a deliberately small placeholder pack time, so each survey split into several short
  sorties (the trick in `field-test-multisortie.md`). So none of these sorties went into
  `flight-log.csv`, and the Li-ion curve was not refitted.
- No orthomosaic made from them yet.

### 16 Nov: camera turned 90° (software only)
- If the camera is turned 90° on its mount and the drone flies each pass turned 90° as well, the skid
  costs trigger distance instead of lane width: 23.9 m lanes instead of 12.2 m at 30 m, about half the
  passes (`findings.md`, 16 Nov).
- Dashboard profile `zedx-2.2mm-turned`, a held heading on every pass, and the matching capture-service
  settings, tested on Copter-4.6.3 SITL in a 4 m/s gusty wind (`dashboard/backend/tests/sitl_turned_camera.py`).
- **Not flown:** the new mount is still being made. How to switch: `dashboard/README.md`, "Camera turned 90°".

### 15–19 Nov: the 10-inch drone
- A separate airframe: build, AutoTune, a thrust loss at 21 min traced to the BLHeli_32 ESCs' *Low RPM
  Power Protect*, then a 29-min hover. All in `drone-10inch/`. The survey drone has plain PWM ESCs,
  which don't have that setting.

### 20 Nov: a tuning guide for any ArduCopter drone
- `docs/arducopter-tuning-guide.md`: setup to AutoTune and stick feel, step by step, with the 10-inch
  drone as the worked example. Written from the 15 Nov tuning runbook and checked against the
  ArduPilot docs.
- The 10-inch write-up corrected from its logs: the 16 Nov tune was QuikTune, raw gyro logs existed,
  and the before/after attitude figure now uses a clean default-gains window (`findings.md`, 20 Nov).

### Also done (dates not recorded)
- Jetson Wi-Fi hotspot for the field page and dashboard.
- 4G module on the Jetson. With Tailscale on both ends, the dashboard and SSH are reachable from any
  laptop on the tailnet, anywhere. The dashboard still can't arm or fly the drone from there.
- Map tiles cached for offline use. The dashboard itself has no tile cache (it loads Esri and OSM tiles
  in the browser); how the tiles were cached isn't written down yet: add it here.

## What's left

In order. The first two make the finish line.

1. **Survey a real paddy field** in one visit, several sorties with swaps, as on campus. Use the real
   pack time (`full_pack_minutes: 34`, not the small test value) and log every sortie (item 3).
2. **Make an orthomosaic.** Start with a campus session in WebODM: the flight's `images/` with the
   `_mask.png` files, optionally `geo.txt`; steps in the session folder's `PROCESSING_GUIDE.md`. Check
   that WebODM accepts the masks. For Metashape, first check which mask colour it treats as masked
   (`findings.md`, 14 Nov).
3. **Learn the flight time from real sorties.** Log each sortie in `flight-log.csv` (`battery.md`,
   "Logging flights"). After 3 rows the dashboard's yellow "placeholder" pill turns green. Then refit the
   Li-ion resting curve from the same rows (`battery.md`, "Refitting the charge curve").
4. **Camera turned 90°:** finish the mount, take a ground test shot, measure the skid band, then fly
   one sortie (`dashboard/README.md`, "Camera turned 90°").
5. Small checks:
   - On the Jetson, `git status` in `~/ms-survey-drone` must show `deploy/jetson/surveydash.yaml`
     unchanged (`full_pack_minutes: 34`). The test trick edits it there and must be undone.
   - Export the drone's current parameters into `ardupilot/params/snapshots/`. Only the 11 Nov
     "before" export is there.
   - `BATT_ARM_VOLT`: a 23.3 V pack was refused although the files say 22.2 (`findings.md`, 13 Nov).
     Read the drone's value before relying on partly used packs.
   - The swap fix has never been checked in SITL (`battery.md`, "Checking the swap fix"); it works on
     the drone.

### After the finish line
- **Power through swaps:** diodes and a small backup pack so the Jetson stays up while the flight pack
  is changed (the Pixhawk still reboots, which is intended). Parts: a dual common-cathode Schottky
  (MBR2045CT, MBR20100CT or STPS20L45, from dead ATX supplies) or 2 × SB560/SR560, a pigtail, a
  backup pack (4S preferred). Check on the bench that the ZED Link Duo runs at ~11.6 V after the diode
  drop, and that the Jetson's UART TX doesn't back-power an unpowered Pixhawk (add ~1 kΩ in series if
  it does). Then a bench and a field swap drill, and the crew card updated, including a clean shutdown
  at the end of the day.
- **MicaSense RedEdge-P:** Ethernet and a switch, the MicaSense panel workflow, and one more camera
  profile in the dashboard. If the weight changes by more than ~200 g, measure the hover current again.
- **Dashboard login.** Anyone on the hotspot or the tailnet can open the dashboard and upload a sortie
  while the drone is disarmed (it can't fly it).
- Dashboard usable on a phone.
- Pitch and roll per photo in `images.csv`.

## Old names

Older findings, commit messages and code comments use the plan's earlier names. This is what they meant.

| Name | What it covered | Done |
|---|---|---|
| Phase 0 | SITL on the laptop | 7 Nov |
| Phase 1 | capture service in SITL | 7–9 Nov |
| Phase 2, Stage 2 | Jetson, camera, Pixhawk link, bench | 9 Nov to 15 Nov |
| Phase 3, Stage 3 | first real flights, endurance, crew card | 12 Nov to 15 Nov |
| Phase 4, Stage 1 | dashboard proven in SITL (R12 drill) | 9 Nov |
| Phase 5, Stage 4 | dashboard on the drone, a whole field in one visit | campus 14–15 Nov; paddy field and orthomosaic open |
| Phase 6 | power through swaps | not started |

The old phase checklists are in the git history (`docs/phases/old/`, removed 19 Nov).
