# Tuning: defaults → QuikTune → AutoTune

All numbers are read from the logs listed in the [README timeline](../README.md#timeline).
Full parameter sets for each stage are in `../params/`. The general method, for any ArduCopter
drone, is in [`docs/arducopter-tuning-guide.md`](../../docs/arducopter-tuning-guide.md).

## 1. Gains at each stage

| Stage | Where it comes from | Log |
|---|---|---|
| Defaults | ArduPilot's initial-parameters values for a 10-inch prop | 8 and 15 Nov |
| QuikTune | the QuikTune Lua script in Loiter, saved at 7:53 into the 16 Nov flight (`ATC_RAT_*`, `*_SMAX` 50, yaw at QuikTune's caps P 0.5, D 0.01) | 16 Nov |
| AutoTune | four AutoTune sessions on 17 Nov: roll, pitch, yaw, yaw D (`AUTOTUNE_AGGR` 0.075) | 17 Nov 00:11 |

*Corrected 20 Nov:* the middle stage was first written up as "Manual: rate gains raised by hand".
The 16 Nov log shows QuikTune: "Tuning: starting tune" at 68.5 s and "Tuning: saved" at 473.6 s
(7:53), and the saved gains are exactly QuikTune's results ([section 5](#5-log-reviews-816-nov)).

![Rate P and D for each axis at each stage](../figures/fig01_gain_history.png)

AutoTune results, as reported by the flight controller and saved after each axis:

| Axis | Rate P | Rate I | Rate D | Angle P | Max accel (cdeg/s²) | Time to tune |
|---|---|---|---|---|---|---|
| Roll | 0.143 | 0.143 | 0.0054 | 12.44 | 88,359 | 3 min 41 s |
| Pitch | 0.205 | 0.205 | 0.0077 | 11.85 | 104,259 | 1 min 50 s |
| Yaw (E) | 0.917 | 0.092 | 0 | 6.93 | 21,106 | 2 min 18 s |
| Yaw (D) | **1.515** | 0.151 | **0.0328** | 7.22 | 33,608 | 1 min 43 s |

The final yaw entry is the yaw-D pass (`AUTOTUNE_AXES 8`), which replaced the plain yaw result.
Yaw P 1.5 looks high next to typical values, but it is what AutoTune measured on this airframe and
the yaw hold below shows it working. Watch for yaw twitching or hot motors on long flights (see the
README open items) before trusting it completely.

Other changes made with the tune: `ATC_INPUT_TC` 0.15 → 0.20 (softer stick feel), `FLTMODE4`
Auto → AutoTune (switch position 4; still set that way), `INS_HNTCH_REF` 0 → 0.37 (notch now
follows throttle, below), `SERVO_DSHOT_ESC` 3 → 1, `SCR_ENABLE` 0 → 1.

## 2. Did it help? Attitude hold in hover

![RMS attitude error per axis before and after AutoTune](../figures/fig02_attitude_error_by_stage.png)

Error = actual angle minus the angle the controller wanted, from the `ATT` log at 10 Hz, during steady
hover (not during the AutoTune twitches). Roll and pitch errors are about 40 % lower; **yaw error
fell from 1.65° to 0.09° RMS, about 18× better.** QuikTune alone had already brought yaw down to
0.37°. On default gains (yaw P 0.18, no D) the nose wandered up to ±2.4° in hover; after AutoTune it
holds within ±0.4°:

![Yaw error over 60 s of hover, before and after](../figures/fig03_yaw_hold_before_after.png)

*Corrected 20 Nov:* the default-gain bars and the yaw trace first came from the 16 Nov flight
(40–250 s and 150–210 s). Both windows overlap QuikTune's first run (68.5–220 s), when it was
pushing the gains up to oscillation. They now come from the 15 Nov flight, on default gains
throughout (129–221 s, and 150–210 s for the trace). The first version said 0.30°, 0.16°, 1.48° RMS,
about 15×, and ±3.5°; the conclusion didn't change.

## 3. Notch filter

The gyro notch filter removes motor-frequency noise before it reaches the controller. On this drone
the motors hover at about 5,300 RPM, which is 88–90 Hz, so the notch is centred there
(`INS_HNTCH_FREQ 88`, bandwidth 44 Hz, attenuation 40 dB, harmonics 1–3).

![Notch centre vs motor rotation frequency](../figures/fig04_notch_tracking.png)

- **15 Nov:** `INS_HNTCH_REF` was 0, so the notch stayed fixed at 88 Hz. Fine for a hover, but it
  can't follow the motors when they speed up or slow down.
- **17 Nov:** `INS_HNTCH_MODE 1`, `REF 0.37`: the notch now moves with throttle. It sits 2–6 Hz
  below the real motor frequency and creeps up as hover throttle rises with battery sag. That is
  well inside its ±22 Hz width, so it is working, but it is an estimate.
- **Recommended next:** use the RPM the ESCs already report. `INS_HNTCH_MODE 3`, `INS_HNTCH_REF 1`,
  `INS_HNTCH_FREQ 70` (lowest it may go). The notch then follows each change in motor speed exactly.

**Noise spectrum:** measured from raw IMU logs of the 8, 15 and 16 Nov flights; the results are in
[section 5](#5-log-reviews-816-nov). *Corrected 20 Nov:* this paragraph said the spectrum couldn't be
shown because the high-rate gyro log had been off on every flight (`INS_LOG_BAT_MASK 0`). The batch
sampler was off, but raw IMU logging (`INS_RAW_LOG_OPT 9`, before and after the filters) was on for
those three flights. It has been off since 17 Nov.

## 4. Vibration

![Mean vibration per flight](../figures/fig05_vibration.png)

2.5–4.7 m/s² on every flight, zero accelerometer clipping. ArduPilot's guideline is below 30, so the
mechanical side is very clean and didn't change with the tune or the ESC fix.

## 5. Log reviews, 8–16 Nov

The notch and QuikTune log reviews as done at the time (15–16 Nov), moved here on 20 Nov from the
tuning runbook they were first written in.

**Setup then:** quad X on 4S, Pixhawk 6X on ArduCopter 4.6.3, motors on outputs 9–12 with DShot300,
ESC serial telemetry on TELEM2 (`SERIAL2_PROTOCOL 16`), radio on CRSF.

### 8 Nov flight (`2026-11-08 02-58-08.bin`), reviewed 15 Nov

About 3 min in Loiter on default gains, raw IMU logging on (`INS_RAW_LOG_OPT 9`). The steady hover
from 63 to 73 s was analysed. The log is in `Downloads` on the ground-station laptop, not in Mission
Planner's log folder; its boot banner shows the same flight controller as every later log
(`Pixhawk6X 00400035 30335101 33383936`).

| What we checked | Found | Meaning |
|---|---|---|
| Gyro noise peaks (pre-filter) | 88 Hz (motor, 1×), 175 Hz (2×), 262 Hz (3×) | A clean motor harmonic series; hover frequency 88 Hz |
| ESC telemetry RPM in hover | About 4,530 RPM = 75.5 Hz on all four ESCs | 88 / 75.5 = 1.167 = 14 / 12: `SERVO_BLH_POLES` was 14, but the motors have 12 magnet poles |
| ESC telemetry rate | About 9.5 samples/s per ESC (`SERVO_BLH_TRATE 10`, serial telemetry only) | Too slow for a notch to follow throttle changes |
| ESC voltage and current | About 11.3 V (battery 15.2–16.2 V); current 0 | Not reliable; not used for anything, so left alone |
| Notch as flown | `INS_HNTCH_MODE 1`, `FREQ 80`, `BW 40`, `HMNCS 3`, `REF 0` | `REF 0` turns throttle tracking off, so it was a fixed 80 Hz notch. It still cut the 88 Hz peak by about 24 dB, off-centre |
| Post-filter noise | Peaks 24–37 dB below pre-filter | The filters were already doing most of the work |
| Vibration (`VIBE`) | Max about 7 (IMU 3 Z briefly 13), no clipping | Very low |
| Hover throttle | Learned `MOT_THST_HOVER` 0.34 | The altitude gains were still set for 0.44 |
| Logging | Raw IMU on, and batch (`INS_LOG_BAT_MASK 1`) on too | Batch is ignored while raw is on, so it only used memory |

The gyro samples arrive with uneven timing, so an FFT must use the true average rate (about
2,000 Hz). Using the median gap between samples gave 1,912 Hz and put the peak at 84 Hz instead of 88 Hz.

**Changes made on 15 Nov:**

| Parameter | Before | After | Why |
|---|---|---|---|
| `SERVO_BLH_POLES` | 14 | 12 | Fix the 14 % low RPM |
| `SERVO_BLH_BDMASK` | 0 | 3840 (outputs 9–12) | Bidirectional DShot, for fast RPM data |
| `INS_HNTCH_MODE` | 1 | 1 (throttle) | Kept until the ESC RPM is proven |
| `INS_HNTCH_FREQ` | 80 | 88 | Hover peak from the log |
| `INS_HNTCH_REF` | 0 | 0.35 | Hover thrust; turns throttle tracking on. Not saved in time: the 15 Nov log still shows 0, the 16 Nov log 0.35 |
| `INS_HNTCH_BW` | 40 | 44 | `FREQ` / 2 |
| `INS_HNTCH_HMNCS` | 3 | 7 | Adds a notch at the 3rd harmonic (262 Hz) |
| `PSC_ACCZ_P` | 0.4387 | 0.34 | 1 × hover (4.6 naming) |
| `PSC_ACCZ_I` | 0.8774 | 0.68 | 2 × hover |
| `INS_LOG_BAT_MASK` | 1 | 0 | Raw logging is the one in use |

### 15 Nov flight (`2026-11-15 23-29-07.bin`)

About 105 s in Loiter on default gains, raw IMU logging on. Analysed 140–200 s (steady hover) in the
Filter Review tool and in a script.

| What we checked | Found | Meaning |
|---|---|---|
| ESC RPM vs gyro peak | ESC about 88–90 Hz; gyro peak 88–93 Hz through the flight | The pole fix worked: telemetry now matches the real motor speed |
| ESC log rate | Still about 9.5 per second per ESC; error rate 0 % | The log can't show whether bidirectional DShot is faster; check the ESC RPM update rate live in Mission Planner |
| Motor noise peaks (pre-filter) | 88, 176, 265 Hz, plus smaller 355, 440, 530 Hz | The same harmonic series as before |
| Cut at the motor peak | About 30–42 dB (was 24 dB with the 80 Hz notch) | Centring the notch on 88 Hz worked |
| Cut at the 2nd and 3rd harmonics | About 44–64 dB | `HMNCS 7` covers them well |
| 4th and 5th harmonics (355, 440 Hz) | About −85 to −90 dB after filtering | Far below everything else; not worth more notches |
| `INS_HNTCH_REF` | 0 in the log | Throttle tracking still off. In the tool, `REF 0.35` tracks the 88/176/265 Hz bands correctly |
| Vibration (`VIBE`) | Max about 10, no clipping | Still very low |
| Rate PIDs | `ATC_RAT_RLL/PIT_P` 0.135, `I` 0.135, `D` 0.0036 (defaults) | Still untuned; next step QuikTune |

In-flight FFT (`INS_HNTCH_MODE 4`, possible on the H7 V6X) isn't needed: the noise is one clean motor
series that throttle or ESC tracking already follows.

### 16 Nov QuikTune flight (`2026-11-16 01-13-26.bin`)

Two QuikTune runs in Loiter, notch at `REF 0.35`, `SERVO_DSHOT_ESC 1`. The first ran 68.5–220 s and
finished, but the drone landed before the switch went high, and the log shows "Tuning: reverted" at
244.7 s. The second ran 302–458 s and was saved at 473.6 s.

| What we checked | Found | Meaning |
|---|---|---|
| Throttle notch tracking | Notch centre within about 1 Hz of the 89–91 Hz motor peak all flight; cuts 36–42 dB (1×), 49–60 dB (2×), 58–66 dB (3×) | The throttle-based notch works |
| Firmware | Boot banner "Pixhawk6X"; no `EDT2` messages | The standard build. Whether bidirectional DShot returns RPM on it is unconfirmed; the logged RPM may still come from serial telemetry |
| QuikTune roll | `RLL_D` 0.0042, `RLL_P/I` 0.165 (from 0.0036 / 0.135) | Roll hit its oscillation limit early (D about 0.008–0.010) and was backed off 60 % |
| QuikTune pitch | `PIT_D` 0.0122, `PIT_P/I` 0.268 | About 3× roll's D: roll is the weak axis |
| QuikTune yaw | `YAW_P` 0.5, `I` 0.05, `D` 0.01 | Stopped at QuikTune's caps (`QUIK_YAW_P_MAX`, `QUIK_YAW_D_MAX`) without finding a limit: unverified until AutoTune |
| Yaw balance | Anticlockwise motors 1604 µs vs clockwise 1602 µs; yaw output about 0 | Not imbalanced |
| Hands-off hover after the save | Roll gyro about 0.65 deg/s (0.51 before tuning) | Stable; no oscillation |
| The scare at 483.5 s | A 0.1 s roll flick to 1960 µs. Commanded 8° peak; the drone went to 14°, swung to −12° and settled in about 1.5 s. Roll rate 104 deg/s against 41 commanded | Roll under-damped against an aggressive command (`ATC_ACCEL_R_MAX` 116,700, `ATC_INPUT_TC` 0.15). Not saturation or ESC desync: motors stayed at 1000–1919 µs and ESC RPM followed the commands |
| Roll-only gyro peak | About 16.6 Hz on roll, before and after tuning; not on pitch | Possibly a roll-axis frame or mount resonance; may be why roll D tripped early |
| Hover thrust | `MOT_THST_HOVER` relearned to 0.371 | `INS_HNTCH_REF` should follow: 0.37 |

### Follow-ups, status on 20 Nov

| From 15–16 Nov | Status | How we know |
|---|---|---|
| `INS_HNTCH_REF` 0.37 | Done | `../params/2026-11-17_before-autotune.param` |
| `ATC_INPUT_TC` 0.2, gentle sticks until AutoTune | Done | the same file |
| AutoTune from the QuikTune gains: roll, pitch, yaw, yaw D | Done 17 Nov | [section 1](#1-gains-at-each-stage) |
| Raw IMU logging off once the notch is confirmed | Done (`INS_RAW_LOG_OPT 0` from 17 Nov) | the same file |
| Check roll-axis mechanics (arm clamps, FC mount and dampers, battery strap) for the 16.6 Hz peak | Not recorded | [README open items](../README.md#open-items) |
| Flash `Pixhawk6X-bdshot`, then repeat the RPM test with `SERIAL2_PROTOCOL -1` | Not done: the 17 Nov logs still boot the standard `Pixhawk6X` build | boot banner in `2026-11-17 00-11-13.bin` |

## Lessons

- AutoTune made a measurable difference, mostly on yaw. Run it once per airframe (and again after a
  big weight or prop change), on a calm day, with a full pack.
- Use the same flight-mode switch position for AutoTune every time (position 4 here) and remove it
  before handing the drone to anyone else.
