# Dual-antenna GPS heading (CUAV C-RTK 2HP)

## Why

The C-RTK 2HP is an RTK receiver with **two antennas**. From the RTK solution it measures the vector
from one antenna to the other, which gives the drone's heading directly. That heading doesn't depend
on the magnetometer, so it isn't thrown off by motor currents, the battery leads or steel nearby.
ArduPilot uses it as the primary heading source and falls back to the compass only if GPS heading
is lost (`EK3_SRC1_YAW 3`).

The catch: the two antennas have to be far apart (longer baseline = more accurate heading), level
with each other, and clear of the frame and props. The stock frame has nowhere to put them, so the
mounts were modelled in CAD and 3D-printed.

## The printed parts

In the Fusion 360 assembly (`x500v2-frame` + *Antenna Armx650* + *Antenna Armx650 v2 (Mirror)*), the two
arms clamp under the X500 V2 centre plate, one each side. The antenna mounting holes at their ends
are **423.808 mm** apart, centre to centre. That is the number in `GPS1_MB_OFS_Y`.

![CAD: 423.808 mm between the antenna mounting holes](../images/antenna-baseline-cad.jpg)

| File | What | Size (L × W × H) |
|---|---|---|
| `../cad/antenna-arm-v5.stl` | antenna arm from the *CSE Drone* folder. **May be an older version than the *Armx650* arms in the assembly** | 165.8 × 30 × 6 mm |
| `../cad/antenna-arm-v3.stl` | longer arm from the *Project Drone* folder, likewise unconfirmed | 196.8 × 38 × 6 mm |
| `../cad/antenna-mount-v2.stl` | cup that holds the antenna puck on the end of the arm | 34.4 × 34.4 × 44 mm |

**(fill in: export *Antenna Armx650* and its mirror from Fusion as STL, add them here and remove
whichever of the two files above is not on the drone. Material and print settings.)**

## Geometry (what ArduPilot is told)

```
                 FRONT (+X)
                     ^
                     |
  antenna  O=========[ FC ]=========O  antenna
           <------ 423.8 mm ------>            +Y = right
                     |
```

| Param | Value | Meaning |
|---|---|---|
| `GPS1_TYPE` | 9 | DroneCAN GPS |
| `GPS1_CAN_NODEID` | 125 | the C-RTK 2HP on CAN1 |
| `GPS1_POS_X / Y / Z` | 0 / **+0.2219** / −0.065 m | position of the GPS reference antenna relative to the flight controller: 221.9 mm to the right, 65 mm above (Z is down) |
| `GPS1_MB_TYPE` | 1 | baseline given by the offsets below (both antennas belong to one receiver) |
| `GPS1_MB_OFS_X / Y / Z` | 0 / **0.4238** / 0 m | the second antenna is 423.8 mm from the first, straight across the frame, same height |
| `EK3_SRC1_YAW` | 3 | heading from GPS, compass as fallback |
| `GPS_AUTO_CONFIG` | 1 | ArduPilot configures the receiver at boot |

Both antennas sit at the same fore-aft position and height, side by side across the frame, so the
baseline is perpendicular to the direction of flight.

## Does it work? (17 Nov endurance flight)

![Baseline histogram and GPS-vs-EKF heading](../figures/fig09_gps_dual_antenna.png)

- **Every** heading sample in the 22-minute flight (6,650 of 6,650) passed ArduPilot's checks on
  baseline length and antenna height difference.
- GPS heading and EKF heading agree to a median of **+0.01°**, within about ±0.5° for the whole flight.
- The receiver measures the two antennas level with each other (height difference median 0.2 mm,
  95 % within −13 to +22 mm).

### How the receiver measures the baseline

The C-RTK 2HP runs an RTK solution between its own two antennas: one acts as a moving base station
for the other. RTK works on the phase of the satellite carrier wave (about 19 cm per cycle), and once
it has resolved the whole cycles it knows the 3D vector from one antenna to the other to within a few
millimetres. The direction of that vector gives the heading; its length is the baseline.

The receiver sends heading, length and height difference to ArduPilot with every update. ArduPilot
logs them in the `GPYW` message (`RHD` heading, `RDist` length, `RDown` height difference) and
compares the length with `GPS1_MB_OFS_*` before accepting the heading. The numbers in this doc are
`RDist` over the whole 17 Nov flight: 6,650 samples, standard deviation 1.9 mm.

### Configured vs measured

The receiver measures the baseline as **434.6 mm** (95 % of samples 431.4–437.5 mm), **10.8 mm
longer** than the 423.8 mm from CAD. The noise is about 2 mm, so this is a real difference, not
scatter. The two numbers measure different things:

- **CAD:** centre of one mounting hole to the centre of the other, on the model.
- **Receiver:** the electrical *phase centre* of one antenna to the other, on the real drone.

So the 10.8 mm is some mix of: the arms clamped a few millimetres further out than in the model,
the antenna cups not exactly centred over the holes, arm or print tolerances, and each antenna's
phase centre sitting a little off its mechanical centre. ArduPilot tolerates the difference, so the
heading is unaffected today. It's still worth fixing, because the length check is how ArduPilot
spots a bad heading:

1. Measure centre to centre of the two antenna pucks on the drone with a steel rule or calipers.
2. If it agrees with the receiver (~435 mm), set `GPS1_MB_OFS_Y` to the measured value in metres.
   If it agrees with CAD instead, the remaining difference is the antennas' phase centres; then use
   the receiver's 0.435.
3. Re-measure the reference antenna's offset from the flight controller and update `GPS1_POS_Y`
   (now 0.2219 m, 10 mm more than half the CAD baseline; with the antennas centred on the frame it
   should be about half the real baseline).

## If the antennas are remounted or swapped

- Keep them level and on the same line across the frame. Keep at least a few centimetres between each
  antenna and any prop tip or carbon part.
- Swapping the two antenna leads (or mounting the arms the other way round) turns the heading
  around by 180°. Before the next arm, check on the ground that Mission Planner's heading matches the
  way the nose points, and that the *GPS yaw* status is good.
- After any change, fly a short hover and look at the `GPYW` messages: `OK` should be 1 and `RDist`
  should match the new `GPS1_MB_OFS_Y`.
