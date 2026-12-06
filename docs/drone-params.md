# Drone parameters for the survey system

Reviewed 11 Nov 2026 against the drone's own export, saved as
`ardupilot/params/snapshots/2026-11-11_before-survey-setup.param` (CUAV Pixhawk V6X, battery
parameters already written).

**Status (19 Nov 2026):** all 9 changes below are on the drone (steps 1–4 on 11–12 Nov, steps 5–6 on
12–13 Nov) and have flown since. Use this page to check the drone, or to set up a replacement Pixhawk.

**Firmware: the drone runs ArduCopter 4.6.x, not 4.7.2.** Its export has the old parameter names
(`WPNAV_SPEED` in cm/s); 4.7.0 renamed them (`WP_SPD` in m/s), and it has parameters that first
appeared in 4.6.0 (`ARMING_CRSDP_IGN`, `NET_ENABLE`). Mission Planner shows the exact version when
it connects. Our SITL is 4.7.2. Everything the dashboard and capture service rely on was checked in the
Copter-4.6.3 source and is the same as in 4.7.2: the mission resets at disarm, `MISSION_CURRENT.total`
is the item count without home, and `CAM1_TYPE=5` sends `DO_DIGICAM_CONTROL` to the Jetson. Every
parameter below uses the drone's (4.6) names.

The drone is already tuned and has flown ~44 h, so **only 7 parameters change**. Everything else stays
exactly as it is.

**Do not load `ardupilot/params/survey_capture.parm` onto this drone.** It was written for SITL and
would also change things this drone must keep (see "Left alone on purpose").

## Ports on this drone

| Port | Parameter | Used for | Change? |
|---|---|---|---|
| TELEM1 | SERIAL1 | ELRS receiver, MAVLink at 460800 | no |
| TELEM2 | SERIAL2 | **Jetson** (mavlink-router), MAVLink at 921600 | baud only |
| TELEM3 | SERIAL5 | Mission Planner radio, MAVLink at 57600 | no: already MAVLink2 at 57 |
| GPS1 / GPS2 | SERIAL3 / 4 | unused (the GPS is on CAN) | no |

## The changes, in order

Do this on the ground, **props off**, connected to Mission Planner over USB.

### Step 0: backup
Already done: the export you made on 11 Nov is the backup. To go back at any time:
Config → Full Parameter List → Load from file → that `.param` file → Write Params → reboot.

### Step 1: five parameters, then reboot
Config → Full Parameter List. For each row: type the name in the Search box, click the Value cell,
type the new value, press Enter (the row turns highlighted). Check the "Now" column first: if it does
not match, **stop and ask the project lead**.

| # | Parameter | Now | New | Why |
|---|---|---|---|---|
| 1 | `SERIAL2_BAUD` | 115 | **921** | TELEM2 → Jetson at 921600 (mavlink-router expects this) |
| 2 | `CAM1_TYPE` | 0 | **5** | camera type MAVLink: the Pixhawk sends each trigger to the Jetson |
| 3 | `CAM_AUTO_ONLY` | 0 | **1** | survey photos only in AUTO (the panel switch still works in any mode) |
| 4 | `CAM_MAX_ROLL` | 0 | **10** | hold a survey photo while the drone is tilted more than 10° |
| 5 | `BATT_FS_CRT_ACT` | 2 (RTL) | **1 (Land)** | critical battery (18.6 V or 1600 mAh left): land where it is. Low battery (19.8 V / 3200 mAh) still flies home |

Click **Write Params**. Then reboot the Pixhawk: disconnect in Mission Planner, unplug the battery
and USB, plug back in, reconnect. (`CAM1_TYPE` and `SERIAL2_BAUD` only take effect after a reboot.)

### Step 2: two parameters, one of which only appears after the reboot
Full Parameter List → **Refresh Params** (the `CAM1_...` group only shows once `CAM1_TYPE` is set).

| # | Parameter | Now | New | Why |
|---|---|---|---|---|
| 6 | `CAM1_INTRVAL_MIN` | 0 | **0.5** | at most 2 photos per second |
| 7 | `RC12_OPTION` | 0 | **9** | Camera Trigger: the RC12 toggle takes the grey-panel photos |

Write Params. No reboot needed for these two.

RC12 is the toggle you picked in Radio Calibration. It is calibrated (999–2000) and had no job, so
nothing else is lost. The other channels for reference: RC1–4 sticks, RC6/RC7 gimbal knobs, RC8 FFT
Tune (stays), **RC10 Arm/Disarm**, **RC11 flight modes**.

### Step 3: tell the capture service the panel switch is RC12 (on the Jetson)
The capture service checks that the panel switch is set up, and the dashboard tells the pilot which
switch to flick. Both default to RC8 (SITL), so the Jetson needs one line. In a real terminal:

```bash
ssh -t jetson 'grep -q panel_rc_channel /etc/surveycam.yaml || sudo sed -i "/^reminders:/a\  panel_rc_channel: 12" /etc/surveycam.yaml; grep -n -A3 "^reminders:" /etc/surveycam.yaml && sudo systemctl restart surveycam surveydash'
```
The output should show `panel_rc_channel: 12` under `reminders:`. Safe to run again (it only adds the line once).

### Step 4: check
1. Config → Full Parameter List → **Compare Params** → pick the backup `.param` file. Exactly these
   7 parameters should differ (Mission Planner may also list counters such as `STAT_BOOTCNT`,
   `STAT_RUNTIME`, `STAT_FLTTIME`, `BARO1_GND_PRESS`, `BARO2_GND_PRESS`: those change on their own).
2. Save to file (a new `.param`, e.g. `2026-11-11_after-survey-setup.param`) and commit it to
   `ardupilot/params/snapshots/`, so the next person can diff against it. (Not done yet: only the
   "before" export is there.)
3. Once the Jetson is wired: flip RC12 on the ground and Mission Planner's Messages show
   `CAM: pre_F01 panel saved`.

### Step 5 (added 12 Nov): Mission Planner's battery %
**Load it now, with the capture-service update of 12 Nov** (`git pull` on the Jetson and
`sudo systemctl restart surveycam`). The two go together: the capture service tells the Pixhawk the
real charge of a partly used pack after each swap, and on this DroneCAN power module ArduPilot only
accepts that with bit 0 set. Check: `docs/battery.md`, "Checking the swap fix".

| # | Parameter | Now | New | Why |
|---|---|---|---|---|
| 8 | `BATT_OPTIONS` | 0 | **1** | bit 0 "Ignore DroneCAN SoC". With 0, the % comes from the power module's own estimate, which read 0 % at ~21 V on the 12 Nov endurance flight (the pack still had ~45 % left). With 1, ArduPilot counts down from `BATT_CAPACITY` by mAh, from 100 % at every boot |

Write Params, reboot. The % in Mission Planner then counts down from mAh; with a partly used pack
the capture service sets it from the resting voltage a few seconds after boot. The failsafes use volts
and mAh, not this %. Details: `docs/battery.md`.

### Step 6 (added 12 Nov): Mission Planner says when the Jetson goes quiet
A Lua script on the Pixhawk (`ardupilot/scripts/jetson_watch.lua`) watches the Jetson's two
heartbeats (capture service: component 100; dashboard: 245/191) and sends text that Mission
Planner shows on the HUD and in Messages (and speaks, with speech on). It only listens and sends
text: no commands, no mode changes, no failsafe action.

| # | Parameter | Now | New | Why |
|---|---|---|---|---|
| 9 | `SCR_ENABLE` | 0 | **1** | turns on Lua scripting (the `SCR_*` group appears after the reboot; leave the rest at default) |

1. Write Params, reboot.
2. Copy `ardupilot/scripts/jetson_watch.lua` to **`APM/scripts/`** on the Pixhawk's SD card
   (Mission Planner → Config → MAVFtp, or take the card out). Create the `scripts` folder if missing.
3. Reboot. Messages show `Jetson watch running (sysid 1)`, then `Jetson connected` once the Jetson is up.

What you will see:

| Message | Severity | Means |
|---|---|---|
| `JETSON LOST: no heartbeat (power/cable?)` | **CRITICAL** (red, spoken) | nothing from the Jetson for 4 s: power lost (brownout, loose 12 V lead), Jetson hung, or the TELEM2 cable is loose. Repeats every 30 s as `JETSON LOST for N s`. **No photos are being taken** |
| `Jetson back after N s` | notice | it came back (a reboot takes ~30–60 s) |
| `Jetson: capture stopped` / `dashboard stopped` | warning | one service silent for 6 s while the other runs: that service crashed, the Jetson is fine |
| `Jetson: <service> back` / `not running` | info / warning | service recovered / did not come back with the Jetson |
| `Jetson not seen since boot` | warning | 2 min after the Pixhawk booted, still nothing from the Jetson: check its power before arming |

Each change is also in the `.BIN` log as `JETW` (`Up`, `Cap`, `Dash`, 1 = heard), so a brownout can be
dated after the flight (logged while armed, as `LOG_DISARMED` is 0). Tested in SITL:
`python3 ardupilot/tests/sitl_jetson_watch.py ~/ardupilot`.

## Already right (checked, no change)

| Parameter | Value | Meaning |
|---|---|---|
| `SERIAL2_PROTOCOL` | 2 | MAVLink2 on TELEM2 |
| `BRD_SER2_RTSCTS` | 0 | no flow control: right for the 3-wire TX/RX/GND cable to the Jetson |
| `SERIAL5_PROTOCOL` / `SERIAL5_BAUD` | 2 / 57 | TELEM3 ready for the radio at 57600 (set the radio itself to 57600 too) |
| `SR2_*` | all 0 | fine: the capture service and the dashboard ask for their own telemetry and ask again after every Pixhawk reboot |
| `SYSID_THISMAV` / `SYSID_MYGCS` | 1 / 255 | Mission Planner is 255; the dashboard is 245, the capture service uses the camera component (100) |
| `FLTMODE_CH`, `FLTMODE1`–`6` | 11; Stabilize, AltHold, **Loiter**, **Auto**, Land, RTL | Loiter and Auto are both on the mode switch. On the ground, check the switch reaches both (Mission Planner → Flight Modes shows the current one) |
| `AUTO_OPTIONS` | 2 | AUTO takes off without raising the throttle: arm in Loiter, switch to AUTO, it climbs on its own |
| `MIS_RESTART` | 0 | a mission resumes rather than restarting (the dashboard relies on Copter resetting it at disarm) |
| `LOG_BITMASK` / `LOG_DISARMED` | 180222 / 0 | includes camera (`CAM`) logging, needed to count photos in the `.BIN` |
| `BATT_*` (rest) | 16000 mAh, low 19.8 V / 3200 mAh → RTL, arm ≥ 22.2 V, sag-compensated voltage | matches `battery_liion_6s16ah.parm`. Low failsafe fired at exactly 12 800 mAh on the 12 Nov endurance flight (`docs/battery.md`) |
| `FS_THR_ENABLE` / `FS_OPTIONS` | 1 (RTL) / 16 | lost RC link → RTL, also in AUTO |
| `FS_GCS_ENABLE` | 0 | losing Mission Planner or the dashboard does not trigger a failsafe (the dashboard never flies the drone) |
| `MNT1_*`, `RC6/7_OPTION` | brushless gimbal on the knobs | not used by the survey: the ZED X is fixed pointing down |

## Left alone on purpose

| Parameter | Drone | Repo SITL file / docs | Why it stays |
|---|---|---|---|
| `WPNAV_SPEED` | 200 (2 m/s) | 500 | every dashboard sortie sets its own survey speed (`DO_CHANGE_SPEED`, see below). Raising the default would change every other AUTO mission on this drone |
| `FLTMODE_CH` | 11 | 5 (SITL only) | the real drone's mode switch is channel 11 |
| `RC8_OPTION` | 162 FFT Tune | 9 (SITL) | the panel switch is RC12 on this drone |
| Tuning (`ATC_*`, `INS_HNTCH_*`, `FFT_*`, `PSC_*`), compass, GPS (CAN, GPS yaw), EKF, `RC_OPTIONS`, ELRS on TELEM1 | | | flight-proven; nothing in the survey system needs them changed |
| Fence (`FENCE_ENABLE` = 0) | | | optional later. If you turn it on, `FENCE_RADIUS` must exceed the farthest field (it is 300 m now; the dashboard allows fields up to 1 km away) |

## Survey speed (the dashboard, not the drone)
Each survey has its own speed: dashboard → **Plan → Survey speed** (1–10 m/s, default 5). The
dashboard writes it into every sortie as `DO_CHANGE_SPEED`, so the drone flies the survey at that
speed whatever `WPNAV_SPEED` is. It can be changed until the survey's first sortie flies (after
that the plan is fixed; start a New survey of the field to fly at another speed). The default for
new surveys is `survey_defaults.speed_ms` in `/etc/surveydash.yaml`. Faster means shorter sorties but
more motion blur; the Plan tab shows the blur at the camera's exposure.

## Sortie times use this drone's parameters
The dashboard's sortie-time estimate uses the drone's own speeds and accelerations
(`vehicle` in `dashboard/backend/surveydash/config.py`; the defaults ARE this drone's values, so the
Jetson needs no change). If you ever change one of these on the drone, change it in
`/etc/surveydash.yaml` under `vehicle:` too (m/s, not cm/s):

| Drone (4.6, Mission Planner) | Value | Dashboard `vehicle:` | What it times |
|---|---|---|---|
| `WPNAV_SPEED_UP` | 150 cm/s | `climb_ms: 1.5` | AUTO takeoff climb |
| `LAND_SPEED_HIGH` / `WPNAV_SPEED_DN` | 0 / 100 cm/s | `descent_ms: 1.0` | RTL descent down to `LAND_ALT_LOW` |
| `LAND_SPEED` | 50 cm/s | `land_ms: 0.5` | final descent |
| `LAND_ALT_LOW` | 1000 cm | `land_alt_low_m: 10` | where the slow descent starts |
| `RTL_SPEED` | 450 cm/s | `rtl_speed_ms: 4.5` | flying home |
| `RTL_ALT` | 1000 cm | `rtl_alt_m: 10` | climb before going home (only for surveys below 10 m) |
| `RTL_LOIT_TIME` | 1000 ms | `rtl_loit_s: 1.0` | pause over home |
| `WPNAV_ACCEL` | 150 cm/s/s | `accel_ms2: 1.5` | speeding up and slowing down on every leg |
| `WPNAV_JERK` | 1 m/s³ | `jerk_ms3: 1.0` | how smoothly it does that |
| `ATC_SLEW_YAW` | 6000 cdeg/s | `yaw_rate_dps: 60` | turning to face home |
| `TKOFF_SLEW_TIME` + `MOT_SPOOL_TIME` | 2 + 0.5 s | `takeoff_s: 2.5` | throttle ramp before the climb |
| (pilot) | | `ground_s: 10` | armed on the ground: Loiter → AUTO, landing detection |

Checked in SITL with these values loaded (`ardupilot/params/sitl_drone_motion.parm`): three sorties
at 3/5/7 m/s, 20/30/40 m, 2–4 passes were within −0.3 % to +2.6 % of the estimate. The previous
model (climb 2.5, descent 1.5, RTL 5 m/s, flat 6 s per turn) was up to 12 % optimistic.
