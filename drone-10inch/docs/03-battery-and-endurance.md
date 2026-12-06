# Battery and endurance

**Pack:** GenX Pro+ solid-state Li-ion, 4S1P 13,500 mAh (4.2 V/cell full, 2.8 V/cell cut-off,
5C continuous / 7C burst). Hover draws ~20 A, about 1.5C, so the pack is lightly loaded.
**Battery monitor:** DroneCAN power module (`BATT_MONITOR 8`); its current reading has not yet been
checked against a charger. All flights below are on this GenX pack (it replaced the drone's original Molicel 4S 9,000 mAh pack).

## Measured flights

All hover in Loiter/AltHold at a few metres, same airframe and payload.

| Flight | Start | Ended by | Time (arm → disarm) | Charge used | Avg current / power | Rest voltage ~5 min after |
|---|---|---|---|---|---|---|
| 17 Nov 00:45 | full, 16.68 V | ESC power cap (see [incident](02-thrust-loss-incident.md)) | 22.4 min | 7,339 mAh | 19.7 A / 290 W | 13.95 V (3.49 V/cell) |
| 17 Nov 02:40 | part-charged, 15.6 V under load | low-battery RTL (`BATT_LOW_VOLT` 12.82) | ~22 min | 7,376 mAh | 20.1 A / 281 W | 13.15 V (3.29 V/cell) |
| **17 Nov 03:09** (the "~28 min" flight) | **full, 16.73 V** | **low-battery RTL at 28:51** | **29.1 min** | **9,750 mAh** | **20.1 A / 287 W** | **12.89 V (3.22 V/cell)** |

![Voltage vs charge used](../figures/fig08_battery_discharge.png)

The two full-pack flights lie on the same curve, so the pack and the hover load are repeatable.
Consumption is **≈ 335 mAh per minute** of hover (as counted by the power module).

## What the numbers say

The 29-minute flight took the pack to **3.22 V/cell at rest**, which is very close to empty on a
Li-ion curve (about 5 % left on the generic curve used for the survey drone). The power module
counted only 9.75 Ah by then, not 13.5 Ah. Either:

- the current sensor reads about 25 % low, so the real charge used was nearer 13 Ah; or
- the pack delivers about 10–11 Ah usable, not 13.5.

**The flight times don't depend on which of these it is:** they were measured with a clock, not
calculated from mAh. Only the mAh-based failsafes and `BATT_CAPACITY` depend on it.

| Planning number (this airframe, hover, ~285 W) | Value |
|---|---|
| Full pack to ≈ 3.2 V/cell at rest (treat as empty) | **≈ 29–30 min** |
| Sortie with a 20 % reserve | **≈ 24 min** |
| Sortie with a 25 % reserve | ≈ 22 min |
| Low-battery RTL with `BATT_LOW_VOLT 13.2` (resting estimate 3.30 V/cell) | ≈ 26–27 min (estimated from the curve) |

An earlier estimate, made from the 22-minute flight, assumed the full rated 13.5 Ah and came out at
~41 min to empty. The 29-minute flight shows that doesn't hold for this pack on this sensor.

Forward flight (surveys) usually costs a little less power than hover, so these numbers are on the safe
side for slow missions. Wind and extra payload work the other way.

## Failsafes

| Param | Flown on 17 Nov 03:09 | Recommended for normal flying | Why |
|---|---|---|---|
| `BATT_CAPACITY` | 13500 | **charger-test value**, then 20 % / 10 % of it below | makes the mAh failsafes mean something |
| `BATT_LOW_VOLT` | 12.82 (3.21 V/cell) | **13.2** (3.30 V/cell) | RTL with a margin. 12.82 is fine for a supervised endurance test, too deep for routine use |
| `BATT_LOW_MAH` | 2700 | 20 % of measured capacity | with 13500 it would fire after 10.8 Ah: later than the pack is empty |
| `BATT_CRT_VOLT` | 12.4 (3.10 V/cell) | 12.4 | land where it is |
| `BATT_CRT_MAH` | 1350 | 10 % of measured capacity | |
| `BATT_FS_LOW_ACT` / `BATT_FS_CRT_ACT` | 2 (RTL) / 1 (Land) | same | |
| `BATT_FS_VOLTSRC` | 1 | 1 | uses the sag-compensated (resting) estimate, so a climb doesn't trigger it |
| `BATT_ARM_VOLT` | 13.5 | **14.8** (3.70 V/cell) | refuses to arm on a mostly used pack; 13.5 allowed the 13.95 V re-arm on 17 Nov |
| `RTL_ALT` | 300 (3 m) | site dependent | 3 m only works with no trees or poles between the drone and home |

The recommended set is in `../params/battery_liion_4s13500_10in.parm` (load it in Mission Planner:
*Config → Full Parameter List → Load from file → Write Params*).

## What to check next

1. **Charger test.** Charge the pack from the 29-min flight (or the next full-pack flight) and write
   down the mAh the charger puts back.
   - About 9,800 mAh: the sensor is right, the pack's usable capacity is ~10 Ah. Set
     `BATT_CAPACITY 10000`, `BATT_LOW_MAH 2000`, `BATT_CRT_MAH 1000`.
   - About 13,000 mAh: the sensor reads low. Set `BATT_CURR_MULT` to charger mAh ÷ logged mAh (it scales
     the DroneCAN module's current), and keep `BATT_CAPACITY 13500`.
2. **Log every flight** in the same way as the survey drone (`docs/flight-log.csv` in this repo,
   or a separate 10-inch sheet): pack id, rest V before and after, mAh, minutes.
3. **Pack health.** Compare voltage-vs-mAh curves between packs and over time; a pack that sags
   earlier than the others is ageing.
