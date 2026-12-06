# 10-inch quad: build, tuning and endurance

The project's second airframe: a 10-inch ArduCopter quad with dual-antenna RTK heading, flying on a
4S solid-state Li-ion pack. This folder records how it got from first hover to a ~29-minute flight: the
parts, the 3D-printed antenna mounts, the tuning, one serious in-flight problem and its fix, and the
parameters at each step.

The survey drone (15-inch) is documented in the rest of this repo (`docs/`). Nothing here changes it.

![10-inch frame, CAD render with the 3D-printed antenna arms highlighted](images/frame-cad-render.png)

*CAD render. The blue parts are the 3D-printed arms that carry the two GPS antennas. Replace with a
photo of the real drone when one is available.*

## Where it stands (19 Nov 2026)

| | |
|---|---|
| Flight time, hover | **29 min** arm to disarm on one pack, ending on the low-battery RTL (17 Nov, 03:09) |
| Usable charge seen | 9.75 Ah to ≈ 3.2 V/cell at rest (pack rated 13.5 Ah; see [battery](docs/03-battery-and-endurance.md)) |
| Hover power | ≈ 285 W, 18 → 23 A as the pack sags |
| Tune | QuikTune 16 Nov, then ArduPilot AutoTune on all axes (roll, pitch, yaw, yaw D), 17 Nov |
| Hover attitude error | roll 0.19°, pitch 0.11°, yaw 0.09° RMS (defaults: 0.31°, 0.20°, 1.65°; corrected 20 Nov, see [tuning](docs/01-tuning.md#2-did-it-help-attitude-hold-in-hover)) |
| Vibration | 2.5–4.7 m/s², zero clipping, on every flight |
| Heading | CUAV C-RTK 2HP dual antenna, agrees with the EKF to ±0.5° |
| Open issue | motors very hot after long hovers; usable capacity and current-sensor accuracy unconfirmed |

## Contents

| Document | What's in it |
|---|---|
| [docs/01-tuning.md](docs/01-tuning.md) | Default → QuikTune → AutoTune gains, before/after attitude hold, notch filter, vibration, the 8–16 Nov log reviews |
| [docs/02-thrust-loss-incident.md](docs/02-thrust-loss-incident.md) | 17 Nov: drone lost thrust at 21 min. Cause (BLHeli_32 *Low RPM Power Protect*), fix, evidence |
| [docs/03-battery-and-endurance.md](docs/03-battery-and-endurance.md) | Discharge curve, flight-time numbers, failsafe settings flown and recommended |
| [docs/04-gps-dual-antenna.md](docs/04-gps-dual-antenna.md) | Antenna geometry, printed mounts, ArduPilot moving-baseline setup, heading check |
| [docs/05-parameters.md](docs/05-parameters.md) | The parameters that matter on this drone, grouped, with the reason for each |
| `params/` | Full parameter snapshots at each stage, plus the recommended battery file |
| `figures/` | All graphs (regenerate with `tools/make_figures.py`) |
| `cad/` | STL files for the antenna arms and mounts |

## Components

Read from the flight logs and parameters where possible. Rows marked **(fill in)** are still unknown. The MicoAir MTF-01P on the parts list is not fitted.

| Part | What | Notes |
|---|---|---|
| Frame | **Holybro X500 V2** frame kit | 500 mm class; the antenna arms clamp under its centre plate |
| Flight controller | **CUAV Pixhawk V6X** | runs ArduPilot's `Pixhawk6X` firmware, ArduCopter **4.6.3** |
| ESC | **T-Motor V45A 6S 4-in-1**, BLHeli_32 rev **32.8** | connected with the T-Motor *Pixhawk PWM cable for Tekko32 4-in-1*. DShot300 with bidirectional DShot (RPM telemetry) on outputs 9–12; serial ESC telemetry on TELEM2 |
| Motors | **T-Motor Navigator MN2212 V2.0 920 KV** ×4 | 22 × 13 mm stator, 2–4S, 15 A / 220 W max for 180 s. Hover ≈ 5,300 RPM (88–90 Hz), ≈ 70 W each |
| Propellers | **HQProp 10 × 4.5**, CW and CCW pairs | |
| GPS | **CUAV C-RTK 2HP**, dual-antenna RTK heading | DroneCAN, node 125. Antennas on 3D-printed arms, 423.8 mm apart (see [GPS doc](docs/04-gps-dual-antenna.md)) |
| Compass | the C-RTK 2HP's compass (DroneCAN) + the flight controller's | used only as fallback: heading comes from the GPS (`EK3_SRC1_YAW 3`) |
| Battery | **GenX Pro+ solid-state Li-ion, 4S1P 13,500 mAh**, 5C continuous / 7C burst | 16.8 V full, 2.8 V/cell cut-off. The shop's spec sheet lists the 6S model of the same line. Replaced the original Molicel 14.4 V 9,000 mAh pack on the parts list; all logged flights here are on the GenX |
| Battery monitor | DroneCAN power module (`BATT_MONITOR 8`) | **(fill in: model)**. Current accuracy not yet checked against a charger |
| RC receiver | **RadioMaster RP4TD ExpressLRS** | CRSF on SERIAL5 (`RC_PROTOCOLS` all) |
| Telemetry | SiK-type radio on TELEM1, MAVLink at 57,600 | **(fill in: model)**; reports RSSI/noise in the logs (`RAD`) |
| 3D-printed | antenna arms (left and mirrored right) and antenna mounts (`cad/`) | **(fill in: material, printer settings)** |
| AUW | **(fill in: weigh with pack)** | needed to compare hover efficiency with the 15-inch |


## Timeline

| Date (IST) | What happened | Log |
|---|---|---|
| 8 Nov 02:58 | About 3 min in Loiter on default gains, raw IMU logging on. Reviewed 15 Nov: led to the motor-pole and notch fixes ([tuning](docs/01-tuning.md#5-log-reviews-816-nov)) | `2026-11-08 02-58-08.bin` (in `Downloads`) |
| 15 Nov 23:29 | 2 min hover on default gains (from the initial-parameters calculator), with the 15 Nov notch and pole fixes. *Corrected 20 Nov:* first written here as the first flight; the 8 Nov log is earlier | `2026-11-15 23-29-07.bin` |
| 16 Nov 01:13 | QuikTune in Loiter: the first run was reverted because the drone landed before the switch went high; the second was saved at 7:53. *Corrected 20 Nov:* first written here as "rate gains raised by hand" | `2026-11-16 01-13-26.bin` |
| 17 Nov 00:11 | AutoTune: roll, pitch, yaw, then yaw D (four sessions, gains saved after each) | `2026-11-17 00-11-13.bin` |
| 17 Nov 00:45 | Endurance flight: from 21:33 the drone wobbles and sinks, lands hard at 22:21 | `2026-11-17 00-45-27.bin` |
| 17 Nov ~02:30 | ESCs in BLHeliSuite32: *Low RPM Power Protect* **Off**, *Demag Compensation* Low → **High** ([ESC table](docs/05-parameters.md#esc-settings-blhelisuite32-all-four-escs)) | (no log) |
| 17 Nov 02:40 | 22-min hover on a part-charged pack, ends on the low-battery RTL. Motors very hot afterwards | `2026-11-17 02-41-12.tlog` |
| 17 Nov 03:09 | **29-min hover** on a full pack, ends on the low-battery RTL (12.82 V) at 28:51, no thrust problems. Taken as the "~28 min" flight; a later one may exist on the drone's SD card | same tlog |

Logs are on the ground-station laptop in `Documents/Mission Planner/logs/QUADROTOR/1/` (the 8 Nov
log is in `Downloads`); they are not in git.

## Open items

- [ ] **Charger test:** charge the pack used for the 29-min flight and note the mAh put back. That
      says whether the current sensor is right and what the real usable capacity is
      ([battery doc](docs/03-battery-and-endurance.md#what-to-check-next)).
- [ ] **Motor temperature:** measure the stators with an IR thermometer right after a 20-min hover.
      Above ~80 °C needs action. Each MN2212 hovers at ≈ 70 W for the whole flight (rated 220 W for
      only 180 s), so warm motors are expected on long hovers; how hot is the question.
- [ ] **Restore normal failsafes:** `BATT_LOW_VOLT` back to 13.2 and `BATT_ARM_VOLT` to 14.8 (the
      29-min test used 12.82 and 13.5). Set `BATT_CAPACITY` to the measured value after the charger test.
- [x] **High-rate gyro log** (`INS_LOG_BAT_MASK 1`) on one flight, to see the real noise spectrum
      and confirm the notch. *Corrected 20 Nov:* not needed; raw IMU logging was already on for the
      8, 15 and 16 Nov flights and the spectra were analysed then
      ([tuning doc](docs/01-tuning.md#5-log-reviews-816-nov)). A new raw log is only needed to check
      the notch if it is switched to ESC RPM (mode 3).
- [ ] **Bidirectional DShot RPM:** the flight controller runs the standard `Pixhawk6X` build and the
      logs show no `EDT2` messages, so it's unconfirmed whether RPM comes over DShot or only over serial
      telemetry. Flash `Pixhawk6X-bdshot`, then repeat the RPM test with `SERIAL2_PROTOCOL -1`
      ([tuning doc](docs/01-tuning.md#follow-ups-status-on-20-nov)).
- [ ] **Roll-axis mechanics:** a 16.6 Hz peak shows on roll only, before and after tuning. Check the
      arm clamps, flight controller mount and dampers, and battery strap.
- [ ] **Re-measure the antenna baseline** with calipers: the receiver measures 434.6 mm, the
      parameter says 423.8 mm ([GPS doc](docs/04-gps-dual-antenna.md#configured-vs-measured)).
- [ ] Fill in the **(fill in)** rows above and replace the render with a photo.
- [ ] Export the two arms that are actually on the drone from Fusion (*Antenna Armx650* and its mirror,
      *Antenna Armx650 v2*) into `cad/`, and delete `antenna-arm-v5.stl` / `-v3.stl` if they're older versions.

## Regenerating the figures

```bash
pip install pymavlink matplotlib numpy
cd drone-10inch/tools
python3 make_figures.py \
  --first    ".../2026-11-15 23-29-07.bin" \
  --defaults ".../2026-11-16 01-13-26.bin" \
  --autotune ".../2026-11-17 00-11-13.bin" \
  --incident ".../2026-11-17 00-45-27.bin" \
  --after    ".../2026-11-17 02-41-12.tlog"
```

Each figure is skipped if its log isn't given. To add a future flight, extend the script rather than
editing PNGs by hand, so every graph can be traced back to a log.
