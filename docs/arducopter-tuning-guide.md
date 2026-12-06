# ArduCopter tuning guide

How to tune any ArduCopter multirotor, from a new build to a finished tune: setup and first hover, the
gyro notch filter, QuikTune, AutoTune, stick feel and the final checks. Work through the steps in
order and don't start the next one until the current step's **Done when** is met.

The boxes marked **10-inch example** show what each step looked like on our 10-inch quad
(15–17 Nov 2026). Its full record is in [`drone-10inch/docs/01-tuning.md`](../drone-10inch/docs/01-tuning.md).

Written 20 Nov 2026 from our 15 Nov tuning runbook and the 10-inch tuning. Parameter advice comes from
the ArduPilot Copter docs listed under [Sources](#sources), re-checked 20 Nov 2026. Rules of thumb
that are ours and not from the docs are marked *(ours)*.

## Contents

- [Before you start](#before-you-start)
- [The order at a glance](#the-order-at-a-glance)
- [Step 0: setup, first hover, hover learn](#step-0-setup-first-hover-hover-learn)
- [Step 1: log the gyro noise](#step-1-log-the-gyro-noise)
- [Step 2: harmonic notch filter](#step-2-harmonic-notch-filter)
- [Step 3: QuikTune](#step-3-quiktune)
- [Step 4: AutoTune](#step-4-autotune)
- [Step 5: input shaping (stick feel)](#step-5-input-shaping-stick-feel)
- [Step 6: final checks](#step-6-final-checks)
- [Reading the logs](#reading-the-logs)
- [When to re-tune](#when-to-re-tune)
- [Troubleshooting](#troubleshooting)
- [Worked example: the 10-inch quad](#worked-example-the-10-inch-quad)
- [Tuning log template](#tuning-log-template)

## Before you start

**Firmware version and parameter names.** ArduCopter 4.7 renamed some tuning parameters and changed
their units. This guide gives the 4.7 name first and the 4.6 name after it where they differ. Your
ground station shows each parameter's units; trust that over this table.

| 4.7 | 4.6 | Conversion |
|---|---|---|
| `ATC_ACC_R_MAX`, `ATC_ACC_P_MAX`, `ATC_ACC_Y_MAX` (deg/s²) | `ATC_ACCEL_R_MAX`, `ATC_ACCEL_P_MAX`, `ATC_ACCEL_Y_MAX` (centideg/s²) | 4.6 value = 4.7 value × 100 |
| `PSC_D_ACC_P`, `PSC_D_ACC_I` | `PSC_ACCZ_P`, `PSC_ACCZ_I` | 4.6 value = 4.7 value × 10 |
| `PSC_D_VEL_P` | `PSC_VELZ_P` | |
| `PSC_D_POS_P` | `PSC_POSZ_P` | |
| `ATC_ANGLE_MAX` | `ANGLE_MAX` (centidegrees) | |

Loading a 4.6 `.param` file onto 4.7 skips the renamed parameters without a warning (seen in our 4.7
SITL, see [`ground-rules.md`](../ground-rules.md)). Set those by hand.

**Tune the drone as it really flies.** The docs say to tune in the drone's *most agile configuration*:
its lightest real take-off weight, on a full battery. A payload the drone never flies without (a
survey camera and companion computer, say) is part of that weight. Fit it before you start.

**Safety for every tuning flight**

- [ ] Failsafes set and tested before the first flight: RC loss, battery, EKF
- [ ] A disarm method (switch or emergency motor stop) that the pilot has rehearsed
- [ ] A mode switch position the pilot trusts to take over (Stabilize, AltHold or Land)
- [ ] Calm wind, a large open area, a spotter, and the ground station's *Messages* tab visible
- [ ] Spare props, and a full pack for each flight (AutoTune needs one per axis)

**Keep a record.** Export the full parameter list before each step and save a dated `.param` file after
it. Write one line per flight in a tuning log (template at the end): date, firmware, log file, what
changed and why. The next person to tune this drone, or the next airframe, starts from it.

**What you need:** Mission Planner (or another ground station), a microSD card for logs, the
[Filter Review web tool](https://firmware.ardupilot.org/Tools/WebTools/FilterReview/) in Chrome, and
the ESC configurator for your ESC firmware.

## The order at a glance

| # | Step | Flight mode | Done when |
|---|---|---|---|
| 0 | Setup, first hover, hover learn | Stabilize, then AltHold | Hovers with no oscillation; `MOT_THST_HOVER` learned; AltHold holds height without bouncing |
| 1 | Log the gyro noise | Loiter or AltHold | One log with 30 s or more of hands-off hover plus some normal flying |
| 2 | Harmonic notch filter (Filter Review tool) | none, on the laptop | The estimated post-filter spectrum has the motor peaks removed and low noise below 40 Hz |
| 2b | Notch check flight | Loiter or AltHold | The real post-filter trace matches the estimate; extra logging switched off |
| 3 | QuikTune | Loiter at about 3 m | "Tuning done" message, and gains kept by switching high before landing |
| 4 | AutoTune: roll, pitch, yaw, yaw D, one per flight | AltHold | "Saved gains" for every axis; roll and pitch D above `AUTOTUNE_MIN_D` |
| 5 | Input shaping | Stabilize or AltHold | The stick feel is right; accel limits at or below AutoTune's values |
| 6 | Final checks | AltHold, Loiter, Auto | Stick-release test clean; vibration low; parameters backed up; extra logging off |

The ArduPilot docs require a stable tune (manual or QuikTune) before AutoTune.

## Step 0: setup, first hover, hover learn

Goal: a drone that hovers without oscillating and knows its own hover throttle.

### 0.1 Hardware checks (props off)

- [ ] Frame class and type set. Motor order and spin direction checked with *Motor Test*
- [ ] ESC protocol set. DShot needs no calibration. For PWM set `MOT_PWM_MIN` and `MOT_PWM_MAX` from the
      ESC manual (else 1000 and 2000 µs) and calibrate the ESCs
- [ ] `MOT_SPIN_ARM`: the lowest value that starts every motor cleanly (use *Motor Test*)
- [ ] `MOT_SPIN_MIN`: a little above `MOT_SPIN_ARM`, where the motors just start making thrust
- [ ] `MOT_SPIN_MAX` = 0.95
- [ ] Radio calibrated; flight modes, arm/disarm and emergency stop on switches and tested
- [ ] **ESC firmware settings read with the ESC configurator** (BLHeliSuite32, AM32 configurator and so
      on). Protections that cut power at low voltage or low RPM can take thrust away mid-flight;
      ArduPilot does the battery protection, so the ESC doesn't need to *(ours)*
- [ ] If the ESCs send RPM (serial telemetry or bidirectional DShot): `SERVO_BLH_POLES` = the motor's
      magnet count, the number before the P in its spec (12N**14**P = 14). Bidirectional DShot also
      needs `SERVO_BLH_BDMASK` for the motor outputs and firmware that supports it on those outputs;
      check the board's page, some boards need a separate `-bdshot` build

> **10-inch example:** *Low RPM Power Protect* was left On in BLHeli_32. On a sagging pack the ESCs
> capped their power, and at 21 min the drone sank in AltHold with 97 % throttle asked for and landed
> hard ([incident report](../drone-10inch/docs/02-thrust-loss-incident.md)). With it Off, the next
> flight lasted 29 min.

### 0.2 Initial parameters

Mission Planner's **SETUP > Mandatory Hardware > Initial Parameter Setup** calculates most of these
from prop size, cell count and battery chemistry. Use it, then check its results against the tables.

Values that depend on prop size:

| Parameter | 5" | 10" | 20" | 30" | 10-inch as flown |
|---|---|---|---|---|---|
| `MOT_THST_EXPO` | 0.55 | 0.65 | 0.75 | 0.75 | 0.6 |
| `INS_GYRO_FILTER` (Hz) | 80 | 40 | 20 | 20 | 42 |
| `ATC_ACC_R_MAX`, `ATC_ACC_P_MAX` (deg/s²) | (helper) | 1100 | 500 | 200 | 1167 (4.6: 116,700) |
| `ATC_ACC_Y_MAX` (deg/s²) | (helper) | 200 | 100 | 90 | 270 (4.6: 27,000) |
| `ATC_RAT_RLL_FLTD`, `_FLTT`, `ATC_RAT_PIT_FLTD`, `_FLTT`, `ATC_RAT_YAW_FLTT` | 40 | 20 | 10 | 10 | 21 |

The last row is always `INS_GYRO_FILTER` / 2. Don't set `MOT_THST_EXPO` above 0.75 without thrust-stand
data. For sizes in between, use the helper's numbers; a 15" sits between the 10" and 20" columns (for
example `INS_GYRO_FILTER` near 30 Hz, an interpolation *(ours)*). With props of 13" or more, AutoTune
wants the roll and pitch filters at 10 Hz (Step 4).

Values for every size:

| Parameter | Value | Notes |
|---|---|---|
| `MOT_BAT_VOLT_MAX` | 4.2 V × cells (LiPo) | Li-ion: the pack's full voltage. Turns on battery-voltage scaling of the motor output |
| `MOT_BAT_VOLT_MIN` | 3.3 V × cells (LiPo) | Li-ion: the pack's empty voltage |
| `MOT_THST_HOVER` | 0.25 | Or anything below the expected hover; lower is safe. Hover learn corrects it |
| `MOT_HOVER_LEARN` | 2 | Learn the hover throttle in flight and save it |
| `INS_ACCEL_FILTER` | 10 Hz | |
| `ATC_RAT_YAW_FLTE` | 2 Hz | |
| `ATC_THR_MIX_MAN` | 0.1 | For the first flights |

The default PID gains are usually safe for a first hover.

> **10-inch example:** 4S solid-state Li-ion, so `MOT_BAT_VOLT_MAX` / `MIN` = 16.8 / 12.0 V (4.2 and
> 3.0 V per cell, the pack's own limits rather than the LiPo 3.3 V).

### 0.3 First hover (Stabilize)

1. Arm, then disarm straight away to prove the disarm works.
2. Arm, raise the throttle slowly, and set it down the moment it lifts.
3. Take off to about 1 m and give small roll and pitch inputs (about 5°).
4. If it oscillates at any point, land. Cut `ATC_RAT_RLL_P`, `_I`, `_D` and `ATC_RAT_PIT_P`, `_I`, `_D`
   by 50% and try again. Repeat until the hover has no oscillation you can see or hear.

Drones with long or flexible landing gear can rock on the ground until they lift off; that isn't an
oscillation of the tune.

### 0.4 Hover learn and AltHold

1. With `MOT_HOVER_LEARN` = 2, take off in Stabilize to about 5 m, switch to AltHold and hover for at
   least 30 s. Land and disarm.
2. Read the learned `MOT_THST_HOVER` and, on the ground, set the vertical acceleration gains from it:

   | | 4.7 | 4.6 |
   |---|---|---|
   | P | `PSC_D_ACC_P` = 0.1 × `MOT_THST_HOVER` | `PSC_ACCZ_P` = 1 × `MOT_THST_HOVER` |
   | I | `PSC_D_ACC_I` = 0.2 × `MOT_THST_HOVER` | `PSC_ACCZ_I` = 2 × `MOT_THST_HOVER` |

3. If AltHold bounces up and down, halve `PSC_D_POS_P` and `PSC_D_VEL_P` (4.6: `PSC_POSZ_P`, `PSC_VELZ_P`).

> **10-inch example:** hover learned at 0.34, but `PSC_ACCZ_P` / `I` were still 0.4387 / 0.8774 (set for
> 0.44). Changed to 0.34 / 0.68. The hover throttle later crept to 0.37 as the tune and battery
> changed; recheck these after big changes.

## Step 1: log the gyro noise

Goal: one log that shows the gyro noise before the filters, so the Filter Review tool can design the
notch on the laptop instead of by trial flights. Use one of the two methods, never both at once:
batch logging is ignored while raw logging is on, and only takes up memory.

**Before the flight:** set up whatever will drive the notch (Step 2.3). With ESC RPM telemetry, check
the RPM shows up in the ground station. For the throttle-based notch, make sure `MOT_BAT_VOLT_MAX` /
`MIN`, `MOT_THST_EXPO` and `MOT_SPIN_MIN` are right.

| | A. Raw IMU logging (preferred) | B. Batch sampler |
|---|---|---|
| Use when | H7 flight controller on firmware 4.5 or later | F4/F7 boards, or raw logs too big for the tool |
| Set | `INS_RAW_LOG_OPT` = 9 (primary gyro, before and after the filters); `INS_LOG_BAT_MASK` = 0 | `INS_LOG_BAT_MASK` = 1 (first IMU); `INS_LOG_BAT_OPT` = 4 (before and after the filters); `INS_RAW_LOG_OPT` = 0 |
| Fly | At least 30 s of normal flying, not only a gentle hover | At least 1 min |
| Log size | Very large | Manageable |
| Afterwards | `INS_RAW_LOG_OPT` = 0 | `INS_LOG_BAT_MASK` = 0 (frees memory for compass calibration and MAVFtp) |

**How to fly it**

1. Calm wind. Take off in Loiter or AltHold and climb clear of ground effect (a few metres).
2. Hold a steady hover with no stick input for 10–30 s. This is the stretch you'll select in the tool.
3. Then fly normally for a while: forward, back, sideways and a few climbs, so the noise is seen
   across the throttle range.
4. Land, disarm and download the `.BIN` (Mission Planner: *DataFlash Logs*, or straight off the SD card).

An existing log that already has a steady hover and some normal flying, with raw or batch logging on,
is enough. The Filter Review tool shows which logging it has.

## Step 2: harmonic notch filter

Goal: remove the motor noise peaks so the rate controller sees clean gyro data. The Filter Review tool
shows the noise in your log and estimates what it would look like with any filter settings you type
in. It doesn't suggest values: you try settings and compare.

### 2.1 Load and select

1. Open the [Filter Review tool](https://firmware.ardupilot.org/Tools/WebTools/FilterReview/) in Chrome.
   Large logs are slow and can use several GB of memory.
2. Load the `.BIN`. The header line shows the logging type (raw or batch), the IMU and the sample rate.
3. On the time plot, select the steady hands-off hover. Tick the pre-filter X, Y and Z boxes.
4. Press **Calculate**.

### 2.2 Read the spectrum

The plot has up to three traces per axis: **pre-filter** (the raw noise), **post-filter** (what the
controller got with the settings flown) and **estimated post-filter** (what your new settings would give).

- The first big peak in hover is the **motor fundamental**. Write down its frequency: `hover_freq`.
- Peaks at 2×, 3×, 4× that frequency are its **harmonics**.
- Open the **spectrogram**. Motor peaks rise and fall with throttle. A line that stays at one frequency
  whatever the throttle is a frame or mount resonance, not the motors.
- Write down the learned `MOT_THST_HOVER` from the log's parameters: `hover_thrust`.
- With ESC RPM telemetry, check ESC RPM ÷ 60 against `hover_freq`. They should match. A fixed ratio
  between them (14/12, say) means `SERVO_BLH_POLES` is wrong.

> **10-inch example:** pre-filter peaks at 88, 175 and 262 Hz, a clean motor series, so
> `hover_freq` = 88 Hz. The ESCs reported 4,530 RPM = 75.5 Hz. 88 / 75.5 = 1.167 = 14 / 12:
> `SERVO_BLH_POLES` was 14 and the motors have 12 magnets. After the fix, ESC and gyro both read 88–90 Hz.

### 2.3 Pick the notch source

| `INS_HNTCH_MODE` | Source | Use when |
|---|---|---|
| 3 | ESC telemetry | ESCs report RPM (serial telemetry or bidirectional DShot). Follows each motor's real speed. Best choice when available |
| 1 | Throttle (default) | No RPM. No lag, but `INS_HNTCH_REF` has to be redone whenever the payload or battery changes |
| 4 | In-flight FFT | F7/H7 boards. Only one notch may use it; often added as the second notch on top of mode 1 or 3 |
| 2 / 5 | RPM sensor 1 / 2 | A separate RPM sensor is fitted |
| 0 | Fixed frequency | A frame resonance that doesn't change with throttle (as a second notch) |

### 2.4 Starting values to type into the tool

| Parameter | Throttle notch (mode 1) | ESC telemetry notch (mode 3) |
|---|---|---|
| `INS_HNTCH_ENABLE` | 1, then reboot so the rest appear | 1 |
| `INS_HNTCH_FREQ` | `hover_freq` | The lowest motor frequency to track: below `hover_freq` and above `INS_GYRO_FILTER` |
| `INS_HNTCH_REF` | `hover_thrust`. **0 turns tracking off**: the notch stays fixed at `FREQ` | 1 (no scaling) |
| `INS_HNTCH_BW` | `FREQ` / 2 | `FREQ` / 2 |
| `INS_HNTCH_HMNCS` | 3 (1st and 2nd harmonics); 7 if a 3rd-harmonic peak remains | 3, then 7 if needed |
| `INS_HNTCH_FM_RAT` | 1.0: the notch never goes below `FREQ`. 0.7 lets it follow 30% lower, for descents (adds lag) | not used |
| `INS_HNTCH_OPTS` | 0. Value 2 = a notch per motor; then start `BW` at `FREQ` / 4 | 0. Value 2 = a notch per motor; then `BW` about `FREQ` / number of motors |
| `INS_HNTCH_ATT` | Default (40 dB) | Default |

`INS_HNTCH_HMNCS` is a bitmask: 1 = 1st, 2 = 2nd, 4 = 3rd, 8 = 4th harmonic, so 3 = 1st and 2nd,
7 = 1st to 3rd. Two or three harmonics is usually enough; each one costs CPU and adds phase lag.

Other `INS_HNTCH_OPTS` bits: 16 = triple overlapping notch (use only one of the values 1, 2 and 16),
4 = update at the loop rate (H7 boards with bidirectional DShot only), 8 = notch on every IMU (heavy on
CPU, not for F4 boards).

### 2.5 Iterate in the tool

1. Enter the values, press **Calculate**, and compare the estimated post-filter trace with the pre-filter one.
2. Aim for flattened motor peaks and the lowest noise you can get below about 40 Hz.
3. In the spectrogram, the notch lines should sit on the motor bands across the whole flight.
4. Check the **Bode plot** for phase lag. Wider or more notches remove more noise but add lag, and lag
   hurts the tune. Use the narrowest settings that do the job.
5. A fixed-frequency peak left over (a resonance from 2.2): add the second notch `INS_HNTC2_*` for it
   in mode 0, or better, fix the mounting.
6. Once the estimate is clean you can try a higher `INS_GYRO_FILTER` in the tool. If it stays clean,
   keep the `ATC_RAT_*_FLTD` / `FLTT` filters at half of it.

### 2.6 Apply and verify (Step 2b)

1. Save the parameters from the tool or type them into the ground station. **Write, then read them back**
   (refresh the parameter list) to be sure they stuck. Reboot.
2. Fly the Step 1 flight again with the extra logging still on.
3. In the new log the real post-filter trace should match the estimate. Check vibration too (Step 6).
4. Switch the extra logging off: `INS_RAW_LOG_OPT` = 0 or `INS_LOG_BAT_MASK` = 0.

> **10-inch example:** the notch had been flown as `MODE` 1, `FREQ` 80, `REF` 0, so it was a fixed
> 80 Hz notch, off-centre on the 88 Hz peak, cutting it by about 24 dB. Changed to `FREQ` 88,
> `BW` 44, `HMNCS` 7, `REF` 0.35. The next log still showed `REF` 0: the change hadn't been written.
> Once it was (0.37 after a new hover learn), the notch stayed within about 1 Hz of the motor peak all
> flight and cut 36–42 dB at the fundamental and 49–66 dB at the 2nd and 3rd harmonics. The 4th and
> 5th harmonics were left at about −85 to −90 dB after filtering, far below everything else and not
> worth more notches.

## Step 3: QuikTune

Goal: a safe, good rate-PID tune from a steady hover, before AutoTune. A Lua script raises each gain
slowly until it sees a small oscillation, then cuts it by `QUIK_GAIN_MARGIN` (60% by default) and moves
on. The drone doesn't twitch, so it's safer than AutoTune. It can't find the maximum accelerations
(`ATC_ACC_*_MAX`); AutoTune does that. Do the notch first for the best result.

### 3.1 Install (once)

- [ ] `SCR_ENABLE` = 1, reboot
- [ ] Copy `VTOL-quicktune.lua` (from the ArduPilot repository, `libraries/AP_Scripting/applets/`) into
      `APM/scripts` on the SD card (Mission Planner: *Config > MAVFtp*). Check Windows didn't save it
      as `.lua.txt`
- [ ] Reboot, refresh parameters, set `QUIK_ENABLE` = 1
- [ ] A 3-position switch on a spare channel: `RCx_OPTION` = 300 (*Scripting1*)
- [ ] Only a 2-position switch? `QUIK_OPTIONS` = 1 and `QUIK_AUTO_SAVE` = 10 (keeps the gains 10 s after
      the tune finishes)

Worth knowing: `QUIK_AUTO_FILTER` (on by default) sets the `ATC_RAT_*_FLTD` / `FLTT` filters to half of
`INS_GYRO_FILTER`. `QUIK_YAW_P_MAX` and `QUIK_YAW_D_MAX` cap the yaw gains (the docs suggest 0.5 and
0.01).

### 3.2 Fly it

1. Calm day, open area, good GPS, *Messages* tab visible.
2. QuikTune switch **low** before arming.
3. Take off in **Loiter** and climb to about 3 m.
4. Switch to **mid** to start. It tunes roll D, roll P and I, pitch D, pitch P and I, yaw D, yaw P and I.
5. Moving the sticks pauses the tune and puts the old gains back. It carries on a few seconds after
   you centre them.
6. If it starts oscillating hard, switch **low** at once: that cancels and restores the original gains.
7. When *Messages* says tuning is done, switch **high** to keep the new gains, *then* land.

If the drone can't hover steadily enough to start, tune roll and pitch by hand first (ArduPilot's
manual tuning page), then come back.

> **10-inch example:** the first run finished but was lost: the drone landed before the switch went
> high. The second was kept. Roll P/I 0.135 → 0.165, D 0.0036 → 0.0042; pitch P/I 0.268, D 0.0122.
> Roll hit its oscillation limit early and ended with a third of pitch's D: the weak axis. Yaw stopped
> at the caps (P 0.5, D 0.01) without finding a limit, so yaw was untested until AutoTune.

## Step 4: AutoTune

Goal: the final rate and angle gains and the real maximum accelerations. The drone twitches up to about
20° on each axis for a few minutes, and needs a run of good results before it accepts a gain.

### 4.1 Before you start

- [ ] Notch done (Step 2) and a stable tune (Step 3, or manual)
- [ ] Anything that can wobble removed or tied down: gimbal, loose payload, antennas
- [ ] No trim on the transmitter (AutoTune must see centred sticks)
- [ ] `MOT_BAT_VOLT_MAX` / `MIN` set, so the gains scale with battery voltage
- [ ] Props of 13" or more: `ATC_RAT_RLL_FLTT`, `ATC_RAT_RLL_FLTD`, `ATC_RAT_PIT_FLTT`, `ATC_RAT_PIT_FLTD` = 10 Hz
      (after QuikTune, which resets them)
- [ ] AutoTune on a switch: `RCx_OPTION` = 17, flown from AltHold. Or *AutoTune* as a flight mode on the
      mode switch
- [ ] Calm day, big open area, a full pack for each axis

### 4.2 Parameters

| Parameter | Set to | Why |
|---|---|---|
| `AUTOTUNE_AXES` | 1, then 2, then 4, then 8 (one per flight) | 1 roll, 2 pitch, 4 yaw, 8 yaw D (4.4 and later). 15 does all four but rarely finishes on one pack |
| `AUTOTUNE_AGGR` | 0.1 (default) | Range 0.05–0.1; 0.075 is "medium". Twitchy result: lower it. Sloppy result: raise it |
| `AUTOTUNE_GMBK` | 25% (default) | How much a gain is backed off once instability is found (not in our 4.6.3 parameter list) |

### 4.3 Fly one axis

1. AutoTune switch **low**. Take off and hold **AltHold** at a comfortable height.
2. Point the drone so the twitches are across the wind (for roll, nose into the wind).
3. Switch **high**. It starts twitching. Steer it back with the sticks if it drifts; letting go resumes the tune.
4. Wait for the success message in *Messages*.
5. Test the new gains: switch low then high again (high flies the new gains). Fly a little and judge the feel.
6. **To keep them:** land and disarm with the switch still **high**. Look for "Saved gains for Roll" (or
   the axis). **To throw them away:** switch low before you disarm.
7. Set `AUTOTUNE_AXES` to the next axis and repeat on a fresh pack.

AltHold gives the best tune. Loiter and PosHold work but lean up to 10° to hold position, which can
give a rougher tune. With `RCx_OPTION` = 180 (*AutoTune test gains*) you can compare old and new gains
in any mode after the tune; the switch position at disarm decides which are saved.

### 4.4 Check the result

- `ATC_ANG_RLL_P` and `ATC_ANG_PIT_P` should have gone up, and `ATC_RAT_RLL_D` / `ATC_RAT_PIT_D` should
  be above `AUTOTUNE_MIN_D`.
- Sanity check against the docs' rule of thumb: roll and pitch P = I, with D about P / 10. Yaw I = P / 10.
- Too twitchy: redo with a lower `AUTOTUNE_AGGR` (not below 0.05), or set `ATC_INPUT_TC` to 0.25.
- Sloppy: raise `AUTOTUNE_AGGR` (not above 0.1) and redo.
- Too responsive overall: the docs suggest lowering `ATC_ANG_RLL_P`, `_PIT_P`, `_YAW_P` (for example
  from 10 to 6).
- AutoTune fails or never finishes: strong wind, high gyro noise, wrong `MOT_THST_EXPO`, a flexible frame
  or payload mount, too-soft flight controller dampers, very low `MOT_SPIN_MIN`, or overloaded motors.
  Fix the cause, or tune by hand.
- If pitch overshoots in AltHold, try `ATC_THR_MIX_MAX` 0.9 (default 0.5).

AutoTune's own log messages are `ATUN` and `ATDE`.

> **10-inch example:** `AUTOTUNE_AGGR` 0.075, one axis per session on 17 Nov.
>
> | Axis | Rate P / I / D | Angle P | Max accel (4.6, centideg/s²) | Time |
> |---|---|---|---|---|
> | Roll | 0.143 / 0.143 / 0.0054 | 12.44 | 88,359 | 3 min 41 s |
> | Pitch | 0.205 / 0.205 / 0.0077 | 11.85 | 104,259 | 1 min 50 s |
> | Yaw (yaw D pass) | 1.515 / 0.151 / 0.0328 | 7.22 | 33,608 | 1 min 43 s |
>
> Yaw P 1.5 is three times QuikTune's cap, which is why yaw needs AutoTune and not only QuikTune.

## Step 5: input shaping (stick feel)

Goal: set how fast and smoothly the drone responds to the sticks without touching the PID tune.
AutoTune's `ATC_ACC_*_MAX` values are the ceiling: never raise them above what AutoTune found.

| Parameter | What it does | Starting point |
|---|---|---|
| `ATC_INPUT_TC` | Time to reach 63% of the commanded angle (×3 for all of it) | 0.15 default. 0.2–0.25 is smoother and camera-friendly; lower is crisper |
| `ATC_ACC_R_MAX`, `ATC_ACC_P_MAX`, `ATC_ACC_Y_MAX` | Maximum angular acceleration | AutoTune's values. With a heavy payload that comes and goes, multiply by (min take-off weight / max take-off weight) |
| `PILOT_Y_RATE` | Maximum yaw rate, deg/s | About 0.5 × `ATC_ACC_Y_MAX` (in deg/s²), so full yaw rate comes in about half a second |
| `PILOT_Y_RATE_TC` | Time to reach 63% of the yaw rate | Raise for smoother yaw |
| `ATC_ANGLE_MAX` (4.6: `ANGLE_MAX`, centidegrees) | Maximum lean angle | To suit the job |
| `ATC_RATE_R_MAX`, `ATC_RATE_P_MAX`, `ATC_RATE_Y_MAX` | Maximum rotation rates | Optional caps (0 = none) |

The acceleration limits apply in every mode, Auto included. A heavy, steady survey drone can fly with
the max-weight values all the time; it just feels a little less snappy.

**Check the feel:** in Stabilize or AltHold give small, then bigger, inputs on roll, pitch and the
diagonals, letting the sticks spring back to centre. Adjust `ATC_INPUT_TC` first, then the accel limits.

> **10-inch example:** during QuikTune a 0.1 s roll flick commanded 8°; the drone went to 14°, swung to
> −12° and settled in about 1.5 s. `ATC_INPUT_TC` went from 0.15 to 0.20 until AutoTune had run.
> After AutoTune, `ATC_ACCEL_Y_MAX` 33,608 centideg/s² = 336 deg/s², so the rule above gives
> `PILOT_Y_RATE` ≈ 168 deg/s; it flies 202.5.

## Step 6: final checks

- [ ] **Standard test:** in AltHold or Stabilize, small inputs (5°) on pitch, roll and the diagonals,
      working up to full stick and letting it spring back. No big overshoot, no oscillation
- [ ] **Stick-release test:** set `ATC_RATE_FF_ENAB` = 0, hold a roll or pitch input and let go, working
      up to full stick. It should level with no big overshoot or oscillation. Set `ATC_RATE_FF_ENAB`
      back to 1
- [ ] **AltHold:** holds height without bouncing. Redo the Step 0.4 accel gains if `MOT_THST_HOVER`
      has moved
- [ ] **Loiter:** holds position and stops cleanly after a stick input
- [ ] **An Auto mission:** tracks the lines without wobbling in the turns
- [ ] **Vibration:** `VIBE` X/Y/Z below 30 m/s² (normally below 15), clipping 0
- [ ] **Attitude error in hover** compared with before the tune (see [Reading the logs](#reading-the-logs))
- [ ] Extra logging off: `INS_RAW_LOG_OPT` = 0, `INS_LOG_BAT_MASK` = 0
- [ ] AutoTune taken off the mode and aux switches before anyone else flies the drone *(ours)*
- [ ] A dated `.param` file of the finished tune saved, with the date and firmware version in the
      tuning log

## Reading the logs

Message and field names as in Mission Planner's log browser.

| What | Where | Good |
|---|---|---|
| Vibration | `VIBE.VibeX`, `VibeY`, `VibeZ`; `VIBE.Clip` | Below 30 m/s² (normally below 15). Above 60 nearly always breaks position or altitude hold. Clipping 0; a few on a hard landing are fine, a steadily rising count is a serious vibration problem |
| Which vibration | the same | X and Y both high: prop balance or motor bearings. Only X or only Y: the flight controller mount. Z high: bent prop or motor play |
| Attitude tracking | `ATT.DesRoll` vs `ATT.Roll` (and `Pitch`, `Yaw`) | Actual follows desired closely; no ringing after a stick input |
| Rate tracking | `RATE.RDes` vs `RATE.R` (and `P`, `Y`) | The same, for rotation rates |
| Motor headroom | `RCOU` motor channels | No motor stuck at its maximum or minimum while manoeuvring; hover outputs close together |
| Hover throttle | `CTUN.ThH`; `MOT_THST_HOVER` | Steady. Hover above about 0.6 leaves little headroom *(ours)* |
| Altitude hold | `CTUN.DAlt` vs `CTUN.Alt` | Small difference, no bounce |
| Motor RPM | `ESC.RPM` | RPM ÷ 60 = the gyro's motor peak in Hz |
| AutoTune | `ATUN`, `ATDE` | |

To put a number on a tune *(ours)*: take a minute of hands-off hover and work out the RMS of
`ATT.Roll` − `ATT.DesRoll` (and pitch, yaw). Do it before and after each step. Pick windows where
nothing was being tuned: QuikTune and AutoTune change the gains mid-flight.

> **10-inch example:** RMS hover attitude error went from roll 0.31°, pitch 0.20°, yaw 1.65° on the
> default gains to 0.19°, 0.11°, 0.09° after AutoTune; QuikTune alone had taken yaw to 0.37°.
> Vibration stayed at 2.5–4.7 m/s² with no clipping on every flight. The first version of these
> numbers used a "before" window that overlapped a QuikTune run; it happened not to change the result.

## When to re-tune

*(ours)* What to redo after a change to the drone:

| Change | Redo |
|---|---|
| Props (size, pitch, blade count) or motors | Everything from Step 0.2: expo, filters, notch, QuikTune, AutoTune |
| ESCs or ESC firmware | ESC settings check (0.1), motor test, notch (Steps 1–2), evaluate the tune |
| Battery cell count or chemistry | `MOT_BAT_VOLT_*`, hover learn and 0.4, throttle notch `REF`, evaluate |
| Payload or weight change of more than about 10–20% | Hover learn and 0.4, throttle notch `REF`, accel limits (Step 5); AutoTune if it no longer feels right |
| Flight controller moved, re-mounted or new dampers | Notch log (Steps 1–2), evaluate; AutoTune if the noise changed |
| Firmware upgrade across a major version (4.6 → 4.7) | Check renamed parameters kept their values, then evaluate the tune |
| Crash or rebuild | Vibration check, notch log, evaluate the tune |

## Troubleshooting

| Problem | Likely cause | What to do |
|---|---|---|
| Oscillates on the first hover | Default gains too high for this airframe | Halve roll and pitch P, I and D (Step 0.3) |
| AltHold bounces | Vertical gains too high, or still set for an old hover throttle | Redo 0.4; halve `PSC_D_POS_P`, `PSC_D_VEL_P` |
| Filter Review says there isn't enough data | Raw logging dropped samples | FFT window 1024 → 512, or log only the pre-filter gyro and use the estimate |
| Filter Review runs out of memory | Raw log too big, or raw and batch logging both on | Shorter flight, `INS_RAW_LOG_OPT` = 9 only, or use batch logging |
| Notch line doesn't follow the motor peak | `REF` = 0 or wrong (throttle mode); no RPM in the log (ESC mode) | Set `REF` to the learned hover thrust; check `ESC` messages in the log |
| ESC RPM and gyro peak disagree by a fixed ratio | Wrong `SERVO_BLH_POLES` | Set it to the motor's magnet count |
| Noise is down but it flies worse | Too much phase lag from wide or many notches | Narrower `BW`, fewer harmonics; check the Bode plot |
| `QUIK_` parameters don't appear | Script not loaded | `SCR_ENABLE` = 1, file really ends in `.lua`, in `APM/scripts`; reboot, refresh |
| QuikTune finished but the gains are gone | Landed or disarmed before switching high | Switch high, then land |
| AutoTune won't start twitching | Sticks not seen as centred | Remove trim; raise `RC1_DZ` to `RC4_DZ` to 50 |
| AutoTune runs out of battery | All axes at once | One axis per flight with `AUTOTUNE_AXES` |
| Twitchy after AutoTune | Over-tuned (low-noise drone or a windy day) | Lower `AUTOTUNE_AGGR` (0.075) and redo, or `ATC_INPUT_TC` 0.25 |
| Sloppy after AutoTune | Under-tuned | Raise `AUTOTUNE_AGGR` towards 0.1 and redo |
| Sinks with high throttle late in a flight | Motors out of headroom on a sagging pack, or an ESC protection limiting power | Check `RCOU` and `ESC.RPM`: if throttle rises but RPM doesn't, look at the ESC settings (0.1) |
| Compass calibration or MAVFtp fails | Batch logging holds memory | `INS_LOG_BAT_MASK` = 0 |
| A parameter change didn't take effect | Not written to the flight controller | Write, refresh the list, read it back |

## Worked example: the 10-inch quad

Holybro X500 V2 frame, T-Motor MN2212 920 KV motors, 10 × 4.5 props, 4S 13.5 Ah solid-state Li-ion,
CUAV Pixhawk V6X on ArduCopter 4.6.3, DShot300. Parameter snapshots for each stage are in
[`drone-10inch/params/`](../drone-10inch/params/); the details are in
[`drone-10inch/docs/01-tuning.md`](../drone-10inch/docs/01-tuning.md).

| Step | Date | What happened |
|---|---|---|
| 0 | 8–15 Nov | Mission Planner helper values (expo 0.6, gyro filter 42 Hz). First hovers on default gains, no oscillation. Hover learned 0.34; vertical accel gains corrected |
| 1–2 | 8–16 Nov | Raw IMU logging. Motor peak 88 Hz; poles 14 → 12; throttle notch recentred to 88 Hz, `HMNCS` 7, `REF` 0.37 |
| 3 | 16 Nov | QuikTune in Loiter; second run kept. Roll the weak axis; yaw at QuikTune's caps |
| 4 | 17 Nov | AutoTune, one axis per pack, `AGGR` 0.075. Yaw P rose to 1.5 |
| 5 | 16–17 Nov | `ATC_INPUT_TC` 0.15 → 0.20 after a roll overshoot |
| 6 | 17 Nov | Yaw hold error about 18× smaller; vibration 2.5–4.7 m/s². Then the thrust loss at 21 min, traced to an ESC setting |

Lessons that apply to any build:

1. Check `SERVO_BLH_POLES` by comparing ESC RPM ÷ 60 with the gyro's motor peak.
2. `INS_HNTCH_REF` = 0 quietly turns a throttle notch into a fixed one.
3. Read parameters back after writing them; one notch change wasn't saved and a whole flight was spent
   on the old value.
4. QuikTune gains are only kept if the switch goes high before landing.
5. QuikTune's yaw caps can hide what yaw really needs; AutoTune yaw anyway.
6. Raw and batch logging on together wastes memory: the batch log is ignored.
7. Read the ESC firmware settings before long flights; the ESC can limit power without ArduPilot knowing.
8. If you write your own FFT script for raw gyro logs, use the true average sample rate (total samples
   ÷ time), not the median gap between samples: the samples arrive unevenly, and the median put the
   88 Hz peak at 84 Hz.

## Tuning log template

Copy this into the drone's own docs and add a row per flight.

| Date | Firmware | Log | Step | Changed (before → after) | Why | Result |
|---|---|---|---|---|---|---|
| 15 Nov 2026 | 4.6.3 | `2026-11-15 23-29-07.bin` | 2 | `INS_HNTCH_FREQ` 80 → 88 | Motor peak at 88 Hz in the 8 Nov log | Cut at the motor peak 24 → 30–42 dB |

## Sources

ArduPilot Copter documentation (read 15 Nov 2026, key facts re-checked 20 Nov 2026):

- [Tuning Process Instructions](https://ardupilot.org/copter/docs/tuning-process-instructions.html)
- [Setting the Aircraft Up for Tuning](https://ardupilot.org/copter/docs/setting-up-for-tuning.html)
- [Initial Tuning Flight](https://ardupilot.org/copter/docs/initial-tuning-flight.html) (also lists the 4.7 renames of the `PSC_` parameters)
- [Evaluating the Aircraft Tune](https://ardupilot.org/copter/docs/evaluating-the-aircraft-tune.html)
- [Measuring Vibration](https://ardupilot.org/copter/docs/common-measuring-vibration.html)
- [Managing Gyro Noise with the Dynamic Harmonic Notch Filters](https://ardupilot.org/copter/docs/common-imu-notch-filtering.html)
- [Throttle Based Dynamic Notch Setup](https://ardupilot.org/copter/docs/common-throttle-based-notch.html)
- [ESC Telemetry Based Harmonic Notch Setup](https://ardupilot.org/copter/docs/common-esc-telem-based-notch.html)
- [Raw IMU Logging for FFT Analysis](https://ardupilot.org/copter/docs/common-raw-imu-logging.html)
- [Measuring Vibration with IMU Batch Sampler](https://ardupilot.org/copter/docs/common-imu-batchsampling.html)
- [QuikTune](https://ardupilot.org/copter/docs/quiktune.html) and the script's parameter list,
  [`VTOL-quicktune.md`](https://github.com/ArduPilot/ardupilot/blob/master/libraries/AP_Scripting/applets/VTOL-quicktune.md)
- [AutoTune](https://ardupilot.org/copter/docs/autotune.html)
- [Input Shaping](https://ardupilot.org/copter/docs/input-shaping.html)
- [Complete Parameter List](https://ardupilot.org/copter/docs/parameters.html)
- [Filter Review tool announcement and tips](https://discuss.ardupilot.org/t/new-fft-filter-setup-and-review-web-tool/102572) (ArduPilot forum)

10-inch numbers come from its logs and parameter snapshots, via [`drone-10inch/`](../drone-10inch/README.md);
the 8–16 Nov log reviews are in [`drone-10inch/docs/01-tuning.md`](../drone-10inch/docs/01-tuning.md#5-log-reviews-816-nov).
