# Flight pack: measured numbers, how we use them, and how to log flights

**Pack:** 6S1P 16 000 mAh solid-state Li-ion (GenX Pro+), three identical packs.
**Measured:** one endurance flight on 12 Nov 2026 (pack 1), Loiter hover with small left/right moves,
full payload (Jetson + ZED Link Duo + ZED X). No vibration problems, no brown-outs.
The other two packs were not flown for endurance; they are treated as identical.

## Summary (use these numbers)

| What | Value | How it was found |
|---|---|---|
| Hover current | **≈ 28 A** (27 A early → 30 A near the end) | mAh ÷ time; Quick tab `current` read 27 A at 8 min |
| Hover power | ≈ 615 W, roughly constant | V × A: current rises as the voltage falls |
| All-up weight | **4.8 kg** (with pack, Jetson, ZED X) | weighed 12 Nov |
| Hover efficiency | ≈ 128 W/kg (7.8 g/W) | 615 W ÷ 4.8 kg. Re-check hover current if the weight changes by more than ~200 g (e.g. the RedEdge-P swap): flight time scales roughly with 1/weight^1.5 |
| Consumption | **≈ 465 mAh per minute** of flight | 12 900 mAh ÷ 27.8 min |
| Full pack, 100 % → 0 % resting charge | **≈ 34–35 min** | two methods agree: 34.8 min from resting voltage, 34.5 min from mAh |
| Low-battery failsafe (RTL) | **27.8 min** from a full pack | triggered at 12 800 mAh used (`BATT_LOW_MAH` 3200 left) |
| Critical failsafe (Land) | ≈ 31 min (not reached) | 14 400 mAh used (`BATT_CRT_MAH` 1600 left) at 465 mAh/min |
| Charge left at the low failsafe | ≈ 20 % (rest 20.86 V = 3.48 V/cell) | resting voltage 10 min after landing |
| Estimated real capacity | ≈ 16–16.5 Ah | 13 186 mAh used at ≈ 19 % rest; the charger put back 13 400+ mAh |
| Voltage sag in hover | ≈ 1.7 V at the start, ≈ 0.9 V at the end | rest 25.18 → 23.47 V; load 19.9 V → rest 20.86 V |

**Dashboard settings from this:** `energy.full_pack_minutes: 34`.
- `reserve_pct: 30` → **24 min** of sortie per full pack (default; use on windy days and for the first real sorties)
- `reserve_pct: 25` → **26 min** per full pack (recommended once a few survey sorties have flown normally)
- Don't go below 25 %: the low-battery failsafe sits at about 20 %.

The sortie time the dashboard plans already includes take-off, climb, the transit to the first pass, the
passes, the return and the landing (`surveydash/splitter.py`). So "24 min per sortie" is arm to disarm.

## Raw readings (12 Nov, pack 1)

Times are Mission Planner time in air, read as **min:sec** (27.49 = 27 min 49 s).
The mAh counter ran from power-up, so it includes the ground time between the two parts.

| Time in air | Voltage | mAh used | Notes |
|---|---|---|---|
| before take-off | 25.18 (rest) | — | 4.197 V/cell, full |
| 1:00 | 23.47 (load) | — | |
| 2:00 | 23.33 (load) | — | |
| 5:00 | 23.10 (load) | — | landed for a brown-out check: **Jetson was not powered** (loose 12 V contact, see findings 12 Nov); fixed by re-plugging, on for the rest of the flight (checked in its logs) |
| after landing | 24.10 | not noted | read right after landing, so not a settled resting voltage |
| 8:00 | 22.74 | 3 500 | 27 A |
| 10:00 | 22.49 | 4 420 | |
| 15:00 | 21.28 | 6 680 | Mission Planner's battery % showed 0 % around here (see below) |
| 20:00 | 20.95 | 9 060 | |
| 23:27 | 20.50 | 10 750 | |
| 24:00 | 20.40 | 11 000 | |
| 25:41 | 20.22 | 11 827 | |
| 27:00 | 20.03 | 12 500 | |
| 27:49 | ≈ 19.9 | 12 800 | **low-battery failsafe (RTL)** |
| touchdown | 20.64 | 12 900 | |
| 10 min after landing | 20.86 (rest) | 13 032 | Jetson running |
| pack removed | 20.77 | 13 186 | |
| 13 h later (on the charger) | 20.88 | — | |
| charger, fast-charge phase done | 25.2 | 13 400 put back | +1.6 % vs Mission Planner's 13 186: **current sensor OK**, no scaling change. The final top-off at 1.5 A adds a little more |

Current per interval (mAh/min ÷ 1000 × 60): 27.6 A (8–10 min), 27.1 A (10–15), 28.6 A (15–20),
≈ 29.5 A (20–25:41), 30.7 A (25:41–27). The first 5 min ran **without the Jetson**, so the true average
with payload is slightly higher than 465 mAh/min; rounding the full-pack time down to 34 min covers it.

The generic Li-ion resting curve (`REST_CURVES` in the dashboard and the capture service) fits this
pack at the low end: it says 20 % at 3.48 V/cell, and the mAh says 13 032 of ≈ 16 000 used (≈ 19 % left).
Nothing has checked it nearer full yet ("Refitting the charge curve" below).

## What these numbers are for

1. **Sortie size.** The dashboard splits a field into sorties that each fit one pack, using the
   full-pack minutes above, the pack's *resting* voltage before take-off, and the reserve.
2. **Using every pack fully without a charger in the field.** The dashboard sizes each sortie to the
   charge actually left in the pack on the drone, not to a full pack. A pack at 60 % gets a
   (60 − 25) % × 34 min ≈ 12 min sortie instead of going back in the bag half used. With three packs and
   no charger, a field day is about 3 × 26 ≈ 75–80 min of flying, wasting only the reserve in each.
3. **Planning the day.** Number of packs needed for a field = total flight time ÷ ~26 min. The Plan tab
   shows the sortie count before you leave.
4. **Failsafe sanity.** The low failsafe fired at 27.8 min, where the numbers predict. The critical
   failsafe is ~3.5 min of hover behind it.

## Things to know

- **Mission Planner's battery % is not ours.** With `BATT_MONITOR 8` (DroneCAN) and `BATT_OPTIONS 0`,
  ArduPilot shows the power module's own state-of-charge estimate. It read 0 % around 21 V under load,
  as a LiPo-style estimate would. Our Li-ion work is in the dashboard and the capture service
  (resting voltage → %), not in the Pixhawk. The Pixhawk's failsafes use **volts and mAh**, not that %,
  so they were never affected. Fix: `BATT_OPTIONS 1` ("Ignore DroneCAN SoC"), step 5 in
  `docs/drone-params.md`, so the % counts down from mAh instead. Together with the swap fix below,
  the % is then right for full and partly used packs alike.
- **Partly used packs and the mAh failsafe (fixed 12 Nov, needs `BATT_OPTIONS 1`).** The Pixhawk
  reboots at every swap and assumes each pack is full (16 000 mAh). With a half-used pack, the mAh
  failsafe would fire far too late; only the voltage failsafes would protect it (`BATT_LOW_VOLT` 19.8 V,
  sag-compensated ≈ 3.3 V/cell at rest, ≈ 7 % left).
  **The fix:** once per Pixhawk boot, the capture service compares the pack's resting charge with
  what the Pixhawk thinks is left (`BATT_CAPACITY` minus the mAh it has counted). If the pack is
  clearly emptier (rests below 95 % and at least 5 points lower), it sends `MAV_CMD_BATTERY_RESET`
  with the real %, and Mission Planner shows `CAM: pack ~60%: FC battery set to 60%`. From then on the
  Pixhawk's mAh failsafes count from the right place: a 60 % pack starts at 6 400 mAh used, so the
  low-battery RTL still fires at 12 800 mAh used, i.e. at the real 20 %. It only ever lowers the
  Pixhawk's figure, never raises it, so it can only make the failsafes earlier. Switch:
  `battery.set_fc_charge` in `/etc/surveycam.yaml` (on by default).
  **It needs `BATT_OPTIONS 1` on this drone:** with a DroneCAN power module and bit 0 clear, ArduPilot
  refuses the reset ("Cannot reset external state of charge", `AP_BattMonitor_DroneCAN::reset_remaining`
  in Copter-4.6.3). The capture service then says `CAM: pack ~60%, FC thinks full: BATT_OPTIONS=1`
  instead. Load `BATT_OPTIONS 1` (`drone-params.md` step 5) together with this update.
- **Checking the swap fix** (once in SITL, once on the drone). **Drone: done 13 Nov**: three partly used
  packs were set to 87, 71 and 89 % (the first survey flights, `findings.md` 13 Nov). **SITL: not done.**
  - SITL (3 cells there): `param set SIM_BATT_VOLTAGE 11.4` then `reboot` (≈ 3.8 V/cell, a partly used
    pack). Within ~10 s of the reboot the Messages show `CAM: pack ~NN%: FC battery set to NN%`, and
    MAVProxy's `BATTERY_STATUS.current_consumed` jumps to about (100 − NN) % × `BATT_CAPACITY`.
    `param set SIM_BATT_VOLTAGE 12.6` + `reboot` afterwards.
  - Drone (props off, after `BATT_OPTIONS 1` and a reboot): plug in a partly used pack. Messages:
    `CAM: pack ~NN%: FC battery set to NN%`; Mission Planner's Quick tab `battery_usedmah` ≈
    (100 − NN) % × 16 000 and the battery % ≈ NN. With a full pack nothing happens (it is already right).
- **Wind** raises the consumption. On a gusty day use `reserve_pct: 30`.
- **Survey flying vs hover.** Forward flight at 5 m/s usually takes about the same or a little less power
  than hovering, so these hover numbers are on the safe side. Each real sortie logged in
  `flight-log.csv` refines them.

## Logging flights (`flight-log.csv`)

The dashboard counts charge in **% of resting charge**: the pack's voltage while the drone sits
disarmed, turned into % by the Li-ion curve. Each logged flight gives one number:

    minutes per % = flight minutes ÷ (rest % before − rest % after)

The dashboard takes the median over every row that used at least 5 %, times 100: the minutes from
full to empty (`surveydash/energy.py`). It needs **3 such rows**. Until then it uses
`energy.full_pack_minutes` from its config (34, the 12 Nov flight) and the Fly tab shows a yellow
"Flight time is a placeholder" pill.

**Status (19 Nov): one row**, the 12 Nov endurance flight. The 13 Nov and 14–15 Nov test sorties were
flown with a deliberately small pack time and not logged. Log every sortie of the next real survey.

One row per flight:

    date,field,sortie,pack,rest_v_before,rest_v_after,mah,flight_min,mission_min,wind,notes
    2026-11-12,test hover,E1,1,25.18,20.86,12900,27.82,,,"Loiter hover, full payload; ..."

- `rest_v_before`: whole-pack volts (25.18, not per cell), disarmed with the props still, about 1 min
  after power-up. The dashboard's Fly tab → Pack → "Resting voltage" shows it.
- `rest_v_after`: **10 min after landing**, disarmed and powered with the Jetson running. A Li-ion
  pack's voltage keeps rising for several minutes after the load stops; reading it early makes the
  pack look emptier than it is.
- `mah`: Mission Planner's `battery_usedmah` at disarm (add it to the Quick tab). `flight_min`: arm to
  disarm, in decimal minutes (14 min 30 s = 14.5).
- `sortie`: the sortie number; E1, E2… for endurance hovers. `mission_min`: empty for hovers.
- `notes`: anything unusual, and the mAh the charger put back when you have it.

Commit the new rows and push. The dashboard reads the log when it starts, so on the Jetson:

```bash
cd ~/ms-survey-drone && git pull && sudo systemctl restart surveydash
```

The minutes per % of different flights should agree within about ±15 %. If short flights disagree
with long ones, the curve doesn't fit this pack near full: refit it (below). If they all disagree with
the mAh estimate (16 000 ÷ mAh per minute), suspect the current sensor or the resting-voltage readings.

## Refitting the charge curve

**Not done yet.** The curve is generic for solid-state Li-ion (4.20 V full, 2.80 V cut-off). It matched
this pack at 20 % on 12 Nov and is untested higher up. It lives in two files that must stay identical:
`capture/surveycam/geo.py` and `dashboard/backend/surveydash/energy.py` (`REST_CURVES["liion"]`).
`dashboard/backend/tests/test_energy_checks.py` fails if they differ, and `capture/tests/test_battery.py`
pins the points, so update it too.

1. Take rows that started from a **full** pack (rest ≥ 25.1 V). For each, the charge left after the
   flight is `(capacity − mah) ÷ capacity`, with capacity ≈ 16 000 mAh (the Summary above). Pair it with
   `rest_v_after ÷ 6`.
2. Collect pairs at different depths: short sorties give points near full, long ones near empty.
3. Move the curve's points to follow the pairs, change both files and the test, run both test suites.

## Measuring endurance again

Needed when the weight changes by more than ~200 g (for example the RedEdge-P), or with new packs,
motors or props. The 12 Nov method, one full pack hovered to the low-battery failsafe, worked and was
quicker than the original plan of 10, 15 and 20-minute steps.

1. Before: failsafes as in `drone-params.md` (low 19.8 V or 3200 mAh left → RTL; critical 18.6 V or
   1600 mAh → Land). Quick tab: `battery_usedmah`, `timeInAir`, `current`.
2. A 3-minute payload hover first: VIBE under 30 m/s² with no clipping, the Jetson stays up, the
   drone holds position. Stop and fix anything that fails.
3. Full pack, payload on and powered. Loiter hover at 10–15 m, within 30 m, upwind of the pilot.
   Every 5 min note the voltage, `battery_usedmah` and current.
4. Let the low-battery RTL bring it down. Rest voltage 10 min after landing; the mAh the charger puts
   back (it should be within ~5 % of the counted mAh; if not, the current sensor needs fixing first).
5. Log it as an E row and update the Summary above and `energy.full_pack_minutes` in
   `deploy/jetson/surveydash.yaml`.
