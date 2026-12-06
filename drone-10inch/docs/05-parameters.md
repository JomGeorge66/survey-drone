# Parameters that matter on this drone

Values as flown on 17 Nov 03:09 (the 29-min flight), from
`../params/2026-11-17_after-esc-fix_29min-flight.param`. Full snapshots of every stage are in `../params/`:

| File | When |
|---|---|
| `2026-11-15_first-flight_default-gains.param` | 15 Nov flight, default gains, static notch (not the first flight: an 8 Nov log is earlier) |
| `2026-11-17_before-autotune.param` | QuikTune gains, throttle-based notch (*corrected 20 Nov:* first written as manual gains) |
| `2026-11-17_after-autotune.param` | after AutoTune (start of the 22-min flight, before the in-flight battery edits) |
| `2026-11-17_after-esc-fix_29min-flight.param` | the 29-min flight, battery failsafes as tested |
| `battery_liion_4s13500_10in.parm` | recommended battery settings (only the battery lines) |

Restore any snapshot in Mission Planner: *Config → Full Parameter List → Load from file → Write
Params*, then reboot. The snapshots include sensor calibrations, so only load one back onto this
same flight controller.

## Frame and motor outputs

| Param | Value | Why |
|---|---|---|
| `FRAME_CLASS` / `FRAME_TYPE` | 1 / 1 | quad, X |
| `SERVO9…12_FUNCTION` | 35, 34, 33, 36 | outputs 9–12 drive motors 3, 2, 1, 4 (outputs 1–8 unused) |
| `MOT_PWM_TYPE` | 5 | DShot300 |
| `SERVO_BLH_BDMASK` | 3840 | bidirectional DShot on outputs 9–12: per-motor RPM in the log. Unconfirmed on the standard `Pixhawk6X` build ([tuning](01-tuning.md#follow-ups-status-on-20-nov)) |
| `SERVO_BLH_POLES` | 12 | motor magnet poles (MN2212 is 9N12P), so the logged RPM is mechanical RPM |
| `SERVO_BLH_RVMASK` | 2048 | output 12 (motor 4) spin direction reversed by DShot command |
| `SERVO_DSHOT_ESC` | 1 | BLHeli_32 / AM32 type ESCs |
| `SERIAL2_PROTOCOL` | 16 | ESC serial telemetry on TELEM2 (temperatures) |
| `MOT_SPIN_ARM` / `MIN` / `MAX` | 0.04 / 0.07 / 0.95 | |
| `MOT_THST_EXPO` | 0.6 | |
| `MOT_THST_HOVER` | 0.33–0.35 (learned) | `MOT_HOVER_LEARN 2` keeps learning it |
| `MOT_BAT_VOLT_MAX` / `MIN` | 16.8 / 12.0 | 4.2 / 3.0 V per cell: voltage compensation of the motor output |

## ESC settings (BLHeliSuite32, all four ESCs)

T-Motor V45A 6S 4-in-1, BLHeli_32 rev 32.8 (layout `Tmotor_32Bit`). Not stored in ArduPilot: re-check after reflashing or replacing an ESC.

| Setting | Value | Note |
|---|---|---|
| **Low RPM Power Protect** | **Off** | was On; caused the [thrust loss](02-thrust-loss-incident.md) |
| Demag Compensation | **High** | was Low; raised with the fix to reduce the desync risk of having Low RPM Power Protect off |
| Low Voltage Protection | Off | ArduPilot handles the battery |
| Temperature Protection | 140 °C | |
| Rampup Power | 50 % | |
| Motor Timing | Auto | |
| Maximum Acceleration | Maximum | |
| PWM Frequency | 24 kHz | |
| Stall Protection | Normal | |
| Min / Max / Center Throttle, Throttle Cal | 1040 / 1960 / 1500, On | not used with DShot |

## Tuning and filters

See [01-tuning.md](01-tuning.md) for how these were reached.

| Param | Value |
|---|---|
| `ATC_RAT_RLL_P / I / D` | 0.143 / 0.143 / 0.0054 |
| `ATC_RAT_PIT_P / I / D` | 0.205 / 0.205 / 0.0077 |
| `ATC_RAT_YAW_P / I / D` | 1.515 / 0.151 / 0.0328 |
| `ATC_ANG_RLL_P / PIT_P / YAW_P` | 12.44 / 11.85 / 7.22 |
| `ATC_ACCEL_R_MAX / P_MAX / Y_MAX` | 88,359 / 104,259 / 33,608 |
| `ATC_RAT_*_SMAX` | 50 |
| `ATC_RAT_RLL/PIT_FLTD`, `FLTT` | 21 Hz |
| `ATC_INPUT_TC` | 0.20 |
| `INS_GYRO_FILTER` / `INS_ACCEL_FILTER` | 42 Hz / 10 Hz |
| `INS_HNTCH_ENABLE / MODE / REF` | 1 / 1 (throttle) / 0.37 → **recommended 3 (ESC RPM) / 1** |
| `INS_HNTCH_FREQ / BW / ATT / HMNCS` | 88 Hz / 44 Hz / 40 dB / 7 (1st–3rd harmonics) → **recommended FREQ 70** |
| `AUTOTUNE_AGGR` | 0.075 |

## GPS and EKF

Details in [04-gps-dual-antenna.md](04-gps-dual-antenna.md).

| Param | Value |
|---|---|
| `GPS1_TYPE`, `GPS1_CAN_NODEID` | 9 (DroneCAN), 125 |
| `GPS1_POS_X/Y/Z` | 0 / 0.2219 / −0.065 m |
| `GPS1_MB_TYPE`, `GPS1_MB_OFS_X/Y/Z` | 1, 0 / 0.4238 / 0 m |
| `EK3_SRC1_POSXY / VELXY / POSZ / VELZ / YAW` | GPS / GPS / baro / GPS / GPS with compass fallback (3, 3, 1, 3, 3) |
| `CAN_P1_DRIVER`, `CAN_D1_PROTOCOL` | 1, 1 (DroneCAN on CAN1 at 1 Mbit/s) |

## Battery

Monitor `BATT_MONITOR 8` (DroneCAN). Failsafe values flown and recommended are compared in
[03-battery-and-endurance.md](03-battery-and-endurance.md#failsafes).

## Radio, modes and other failsafes

| Param | Value | Meaning |
|---|---|---|
| `SERIAL5_PROTOCOL`, `RC_PROTOCOLS` | 23, 1 | RC receiver (CRSF) on SERIAL5, all protocols allowed |
| `FLTMODE_CH` | 11 | mode switch on channel 11 |
| `FLTMODE1…6` | Stabilize, AltHold, Loiter, **AutoTune**, RTL, Land | position 4 still AutoTune |
| `RC10_OPTION` | 153 | arm/disarm switch on channel 10 |
| `SERIAL1_PROTOCOL`, `SERIAL1_BAUD` | 2, 57 | telemetry radio on TELEM1, MAVLink2 at 57,600 |
| `FS_THR_ENABLE`, `FS_THR_VALUE` | 1, 975 | RC loss → RTL |
| `FS_EKF_ACTION` | 1 | EKF failure → Land |
| `FS_CRASH_CHECK` | 1 | disarm if it detects a crash |
| `FS_VIBE_ENABLE` | 1 | switches to vibration-resistant altitude hold if vibration gets extreme |
| `FS_GCS_ENABLE` | 0 | no failsafe on losing the ground station |
| `DISARM_DELAY` | 10 s | auto-disarm after landing |
| `RTL_ALT` | 300 (3 m) | lowered for the test; see the battery doc |
| `LAND_SPEED` | 38 cm/s | final descent |
| `PILOT_SPEED_UP` / `PILOT_SPEED_DN` | 250 / 0 cm/s | `DN 0` means descents use the up speed: 2.5 m/s. Consider 150 |
| `LOIT_SPEED`, `WPNAV_SPEED` | 1250, 1000 cm/s | |
| `LOG_BITMASK`, `LOG_DISARMED` | 180222, 0 | logging starts at arming |
| `INS_LOG_BAT_MASK`, `INS_RAW_LOG_OPT` | 0, 0 | gyro noise logging off. Raw IMU logging (`INS_RAW_LOG_OPT 9`) was on 8–16 Nov for the notch work ([tuning](01-tuning.md#5-log-reviews-816-nov)) |
| `SCR_ENABLE` | 1 | Lua scripting on. **(fill in: which script, if any)** |

## Changes still recommended

| Param | Now | To | Doc |
|---|---|---|---|
| `INS_HNTCH_MODE` / `REF` / `FREQ` | 1 / 0.37 / 88 | 3 / 1 / 70 | [tuning](01-tuning.md#3-notch-filter) |
| `INS_RAW_LOG_OPT` | 0 | 9 for one flight after switching the notch to mode 3, then back to 0 (*corrected 20 Nov:* was `INS_LOG_BAT_MASK` 1; the spectrum is already measured) | [tuning](01-tuning.md#3-notch-filter) |
| `BATT_LOW_VOLT` | 12.82 | 13.2 | [battery](03-battery-and-endurance.md#failsafes) |
| `BATT_ARM_VOLT` | 13.5 | 14.8 | [battery](03-battery-and-endurance.md#failsafes) |
| `BATT_CAPACITY`, `_LOW_MAH`, `_CRT_MAH` | 13500, 2700, 1350 | after the charger test | [battery](03-battery-and-endurance.md#what-to-check-next) |
| `GPS1_MB_OFS_Y`, `GPS1_POS_Y` | 0.4238, 0.2219 | re-measured values | [GPS](04-gps-dual-antenna.md#configured-vs-measured) |
| `PILOT_SPEED_DN` | 0 (= 2.5 m/s) | 150 | above |
