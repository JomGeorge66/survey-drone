# Reference: commands and settings

Cards R1–R13. Code, tests and the other docs refer to them by number, so keep the numbers.
They run on the dev VM (`ros-vm`: Ubuntu, ArduPilot SITL Copter-4.7.2 in `~/ardupilot`, Mission Planner
under mono) unless a card says otherwise. The real drone runs 4.6.x: see R13 and `drone-params.md`.

## Commands

### R1. Start SITL at the field
```bash
pkill -f arducopter; pkill -f mavproxy           # clear leftovers first
cd ~/ardupilot/ArduCopter
sim_vehicle.py -v ArduCopter -L NIT_AP --console --map
```
`PADDY=lat,lon,alt,heading` lives in `~/.config/ardupilot/locations.txt`. On ros-vm that file only has `NIT_AP=16.836859,81.536824,10,0` (the drone sits on the ground there), so use `-L NIT_AP` wherever these cards say PADDY. Start it **from `~/ardupilot/ArduCopter`** every time: SITL keeps its parameters in `eeprom.bin` in the folder you start from, so starting elsewhere (e.g. `~/Desktop`) gives a fresh copter with `CAM1_TYPE=0` and no photos. Use `-w` only to reset **all** parameters. Logs go to `logs/` in the folder you start from.

### R2. Connect Mission Planner
`mono MissionPlanner.exe` → UDP → Connect → port 14550. Never use Mission Planner's own Simulation tab.

### R3. Survey parameters in SITL
Mission Planner → Config → Full Parameter List → Load from file → `ardupilot/params/survey_capture.parm` → Write Params. Then the same for `ardupilot/params/sitl_drone_motion.parm`: the real drone's speeds, accelerations, RTL and landing, so SITL flies sorties as the drone does (SITL is 4.7.2: these use the 4.7 names in m/s; the drone shows the old ones in cm/s). Then in MAVProxy:
```
param set FLTMODE_CH 5
param set FLTMODE1 5
param set FLTMODE6 3
reboot
```
Check with `param show CAM*` and `param show RC8_OPTION`.

### R4. Survey (Grid) with the ZED X
Mission Planner's own grid, used in SITL on 7 Nov and kept as the cross-check for the dashboard's
geometry (`optics.py` and `test_planner.py` cite these 4 mm numbers). Real surveys are planned in the
dashboard. The drone's camera is the **2.2 mm** ZED X (focal 2.17 mm, same sensor and image size), and
Mission Planner's grid knows nothing of the skid in its view: "ZED X 2.2 mm" in Settings below.

1. Plan tab → right-click → Draw Polygon → Add Polygon Point → click the corners.
2. Right-click inside → Auto WP → Survey (Grid) → tick **Advanced options**.
3. Camera Config (first time): `ZED X 4mm`, focal 4.0 mm, image 1920 × 1200, sensor 5.76 × 3.6 mm → Save.
4. Simple: altitude 30 m, speed 5 m/s, Camera top facing forward ✔, Use RTL ✔.
5. Grid Options: overlap 80 %, sidelap 70 %, overshoot and lead-in ~10 m, trigger = CAM_TRIGG_DIST.
6. Check: GSD ~2.3 cm/px, lanes ~13 m, trigger ~5.4 m → Accept. The list must contain `DO_SET_CAM_TRIGG_DIST`. Write WPs → Read WPs.

### R5. Fly AUTO from the RC switch, then count triggers
```
rc 5 1000      # Loiter
rc 3 1000      # throttle low
arm throttle
rc 5 2000      # AUTO switch
rc 3 1500      # throttle up starts the takeoff
```
After it lands and disarms:
```bash
cd ~/ms-survey-drone/capture && . .venv/bin/activate
LOG=$(ls -t ~/ardupilot/ArduCopter/logs/*.BIN | head -1)
mavlogdump.py --types CAM $LOG | head -3      # see real lines first
mavlogdump.py --types CAM $LOG | wc -l
```

### R6. Capture service venv + automated test
```bash
sudo apt install -y python3-venv libimage-exiftool-perl
cd ~/ms-survey-drone/capture            # before the repo exists: ~/jetson-survey
python3 -m venv .venv && . .venv/bin/activate
pip install pymavlink numpy pyyaml opencv-python-headless
python3 tests/sitl_test.py ~/ardupilot           # kill any running SITL first (R9)
```
In every new terminal, `cd` there and run `. .venv/bin/activate`. The pip warning about `generate-parameter-library-py` comes from ROS and is harmless.

### R7. Capture service against your own SITL (fake camera)
Create the config once:
```bash
cat > ~/surveys-sim.yaml <<EOF
data_root: $HOME/surveys-sim
mavlink:
  connection: tcp:127.0.0.1:5763
camera:
  type: fake
battery:
  cells: 3
clock:
  set_from_gps: false
reminders:
  no_trigger_warn_s: 30
http:
  port: 8080
EOF
```
With SITL (R1) running, in a second terminal:
```bash
cd ~/ms-survey-drone/capture && . .venv/bin/activate
python3 -m surveycam -c ~/surveys-sim.yaml
```
Field page: http://localhost:8080. SITL SERIAL2 (tcp 5763) stands in for TELEM2; the SITL battery is 3S.

### R8. Panel shot in SITL
While disarmed: `rc 8 1900`, wait 1 s, then `rc 8 1100`. Needs `RC8_OPTION=9`.

### R9. Kill leftover simulators (fixes `sysid 0` / "mission upload stalled")
```bash
pkill -f sim_vehicle; pkill -f mavproxy; pkill -f arducopter
sleep 2; pgrep -a arducopter     # must print nothing
```

### R10. SITL wired like the Jetson (for the dashboard)
```bash
cd ~/ardupilot/ArduCopter            # its eeprom.bin has the survey parameters (R1, R3)
sim_vehicle.py -v ArduCopter -L NIT_AP --console --map --out=udp:127.0.0.1:14561
```
Mission Planner on 14550 (stands in for the radio), the dashboard on 14561, the capture service on tcp 5763.
`sim_vehicle.py` already sends to 14550, so don't add `--out=udp:127.0.0.1:14550` as well: every packet would reach Mission Planner twice.

### R11. Set up the repo on a new machine
```bash
git clone https://github.com/JomGeorge66/survey-drone.git ~/ms-survey-drone
```
Then the capture service venv (R6) and
the dashboard (R12, "First time"). The Jetson has its own clone with a read-only deploy key
(`jetson-setup.md`, "Remote access"). The repo was created on 7 Nov 2026 from the capture service and
the first docs.

### R12. Dashboard against SITL + the field drill
First time (Python 3.10+, Node 20.19+ or 22.12+ for Vite 7; on ros-vm Node 22 comes from nvm, so open a new terminal or run `. ~/.nvm/nvm.sh` if `node -v` is not found):
```bash
cd ~/ms-survey-drone/dashboard/backend && python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
cd ../frontend && npm install && npm run build       # the backend serves dist/ on :8000
```
Four terminals, in this order (kill leftovers first, R9; also anything on ports 8000/8080):
1. SITL wired like the Jetson (R10), from `~/ardupilot/ArduCopter`. Its MAVProxy console is where you play the pilot.
2. The capture service against it (R7). Wait for `CAM READY` and `CAM: batt ...` in the MAVProxy console.
3. The dashboard: `cd ~/ms-survey-drone/dashboard/backend && . .venv/bin/activate && python -m surveydash -c config.sitl.yaml`, then open http://localhost:8000.
4. Mission Planner on UDP 14550 (R2), optional but it is the "Read WPs" check.

`config.sitl.yaml` has `full_pack_minutes: 12`, which splits the drill field into 3 sorties (5/5/4 passes). With 11 it is 4, with 20 it is 2 (sortie times use the drone's speeds and accelerations since 11 Nov).

Drill (a ~10-acre field, 230 x 176 m, starting 20 m east and 40 m north of home; draw it on the map, 14 passes at 30 m):
1. Fly → **Upload sortie N** → the prompt says "Sortie N/T uploaded". Mission Planner: Read WPs shows the same items.
2. Pre panel (R8), then fly it like R5: `rc 5 1000`, `rc 3 1000`, `arm throttle`, `rc 5 2000`, `rc 3 1500`.
3. After it lands: `rc 3 1000`, post panel (R8), then `reboot` in MAVProxy (= battery swap). The capture service says `CAM READY` and `CAM: batt` again, and the next panel is `pre_F(n+1)`. Repeat from 1.
4. Interrupted sortie: in sortie 2, `rc 5 1000` (Loiter) part-way along a pass, then `mode RTL`. After it lands, **don't** reboot: post panel, upload sortie 3. The field re-splits (3 → 4 sorties) and sortie 3 starts 2 trigger distances (~11 m) before where the photos stopped.
   Before arming type `mode loiter`: the RC switch is still at Loiter, and ArduPilot only changes mode when the switch moves, so the copter is still in RTL and refuses to arm ("RTL mode not armable"). Then arm and AUTO as in step 2: the console shows `Mission: 1 Takeoff` (Copter resets the mission on disarm, no reboot needed).

5. Second survey (optional): Field → New survey, draw another field (it may overlap the first in SITL), and fly one sortie. The MAVProxy console shows `CAM: photos now go to <date>_FLD-00x` and its photos go to a new folder with flights from F01. The switch waits until the last flight's post panel is taken.

Pass: the dashboard says "Field complete", one session folder per survey in `~/surveys-sim` (hover the Camera cell in the dashboard's top bar to see which), images = CAM count in the `.BIN` logs (R5; count survey CAM lines only, panel shots also log CAM), and Mission Planner's Read WPs matched every sortie.
UI work without SITL: `python -m devsim --auto-pilot` + `config.devsim.yaml` (dashboard/README.md).

### R13. SITL on the drone's firmware (Copter-4.6.3)
The drone runs 4.6.x; `~/ardupilot` is 4.7.2. Everything our software relies on is the same in both
(`drone-params.md`), but for an exact match build 4.6.3 next to it (Ubuntu 22.04):
```bash
git clone https://github.com/ArduPilot/ardupilot.git ~/ardupilot-4.6.3 && cd ~/ardupilot-4.6.3
git checkout Copter-4.6.3 && git submodule update --init --recursive
Tools/environment_install/install-prereqs-ubuntu.sh -y && . ~/.profile     # first time only
./waf configure --board sitl && ./waf copter
```
Then pass `~/ardupilot-4.6.3` instead of `~/ardupilot` to the SITL tests. 4.6.3 uses the old parameter
names (cm/s), so `sitl_drone_motion.parm` (4.7 names) doesn't apply there: set the drone's values from
`drone-params.md`, "Sortie times use this drone's parameters". Used on 16 Nov, in a Docker container
with Python 3.10 like the Jetson, for `dashboard/backend/tests/sitl_turned_camera.py`.

## Settings

SITL values. **For the real drone use `docs/drone-params.md`** (its mode switch is channel 11, it keeps `WPNAV_SPEED` 200, and the panel switch channel is chosen on its transmitter).

| ArduPilot param | Value | Why |
|---|---|---|
| SERIAL2_PROTOCOL / BAUD | 2 / 921 | MAVLink2 on TELEM2 → Jetson at 921600 |
| CAM1_TYPE | 5 | MAVLink camera (needs reboot) |
| CAM_AUTO_ONLY | 1 | trigger only in AUTO |
| CAM_MAX_ROLL | 10 | no shots when tilted more than 10° |
| CAM1_INTRVAL_MIN | 0.5 | at most 2 shots/s |
| RC8_OPTION | 9 | camera trigger switch (panel shots) |
| WPNAV_SPEED | 500 | 5 m/s survey speed |
| FLTMODE_CH / 1 / 6 | 5 / 5 (Loiter) / 3 (Auto) | the pilot switches to AUTO |

**ZED X 4 mm** (the R4 cross-check; not the drone's camera): focal 4.0 mm · sensor 5.76 × 3.6 mm · 1920 × 1200 px.

| Altitude | GSD | Footprint | Lanes (70 %) | Trigger (80 %) |
|---|---|---|---|---|
| 30 m | 2.3 cm/px | 43 × 27 m | 13 m | 5.4 m |
| 40 m | 3.0 cm/px | 58 × 36 m | 17 m | 7.2 m |

**ZED X 2.2 mm** (the drone's camera, dashboard profile `zedx-2.2mm`): factory fx 735 px (rectified 725)
at 1920 × 1200, about 106° × 79°. The left skid covers x 150–470 px, so plans use the clear middle
980 px across the lanes (`capture/README.md`, "Planning"):

| Altitude | GSD | Whole footprint | Lanes (70 %) | Trigger (80 %) |
|---|---|---|---|---|
| 30 m | 4.1 cm/px | 80 × 50 m | 12.2 m | 10.0 m |
| 40 m | 5.5 cm/px | 106 × 66 m | 16.3 m | 13.3 m |

**Battery:** GenX Pro+ 6S 16 Ah solid-state Li-ion (~350 Wh): 4.20 V/cell full, 2.80 V/cell cut-off.
With the payload: about 34 min of hover from full to empty, 24 min per sortie at a 30 % reserve (`battery.md`).
SITL's battery is 3S.

**Ports (SITL):** 5760 MAVProxy · 5763 capture service · UDP 14550 Mission Planner · 14561 dashboard MAVLink · 8000 dashboard UI · 8080 field page.

**Ports (Jetson):** mavlink-router from `/dev/ttyTHS1` → UDP 14560 capture service, 14561 dashboard · 8000 dashboard UI · 8080 field page.
