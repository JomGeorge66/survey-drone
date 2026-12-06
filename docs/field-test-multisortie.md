# Field test: multi-sortie survey on the real drone

The procedure used for the first multi-sortie survey (13 Nov 2026) and the four campus tests (14–15 Nov).
Use it for any test survey; results so far are at the end. For a real survey, the crew card is enough.

**Goal:** what the SITL drill (R12) proved, now on the real drone: the dashboard splits a plot into
sorties, each sortie flies in AUTO and takes photos only on the passes, the drone lands, the pack is
swapped (the Pixhawk and Jetson reboot), the next sortie resumes where the photos stopped, until the
dashboard says **Field complete**, all in one session folder.

On 13 Nov it also covered the bench checks still open then (B2 current, B4 swap fix, B5 power pull).

## Trick: small sorties on a small plot
A full pack gives a 24-min sortie, so a small plot would be one sortie. For this test, tell the
dashboard the pack is small, so a ~2–3 acre plot splits into 3 short sorties (the SITL drill did the
same with 11). On the Jetson (the file is tracked in git, so it's undone with one command afterwards).
Log in with `ssh jetson` and type these in the Jetson's shell (from Windows PowerShell, a one-line
`ssh jetson '…'` with double quotes inside breaks: PowerShell mangles the inner quotes):
```bash
cd ~/ms-survey-drone && git pull && sudo cp -r capture/surveycam /opt/jetson-survey/
sed -i 's/full_pack_minutes: 34/full_pack_minutes: 8/' deploy/jetson/surveydash.yaml
grep -n full_pack /etc/surveydash.yaml                 # full_pack_minutes: 8
sudo systemctl restart surveycam surveydash && sleep 15 && systemctl is-active mavlink-router surveycam surveydash
```
8 min × (100 − 30) % ≈ **5.6 min per sortie** from a full pack, arm to disarm. A partly used pack gets
a shorter one. **Undo it after the test** (end of this file).

## Before take-off (once)
- [ ] Two or three packs; one partly used is useful (it tests the swap fix).
- [ ] Mission Planner on the **radio**, dashboard over Tailscale. Transmitter: RC10 arm, RC11 modes
      (Stabilize, AltHold, **Loiter**, **Auto**, Land, **RTL**), RC12 panel.
- [ ] A spotter. Home point in the open, away from the coconut trees (`RTL_ALT` is only 10 m).
- [ ] Wind light (under ~5 m/s at 30 m).
- [ ] Mission Planner → Full Parameter List: `CAM1_TYPE` 5, `CAM_AUTO_ONLY` 1, `BATT_OPTIONS` 1, `SCR_ENABLE` 1.
- [ ] Jetson 12 V lead pushed home and tied down.

## Plan
- [ ] Pack in, step back. Messages: `Jetson connected`, `CAM READY …`, `CAM: batt …V rest ~NN%`.
      With a partly used pack also `CAM: pack ~NN%: FC battery set to NN%` → Quick tab battery % ≈ NN (**B4**).
- [ ] **B2:** Quick tab `current`, disarmed: idle and while pressing Trigger Camera NOW. Under ~1.3 A.
- [ ] HUD: GPS 3D fix, no `PreArm` errors except "RC not found" while the transmitter is off.
- [ ] Dashboard → Field: draw a plot of ~2–3 acres (e.g. 100 × 100 m) near home → **Plan** (30 m, defaults)
      → it should say **3 sorties**. More or fewer: resize the plot until it does.
- [ ] Checks: everything green except the yellow "placeholder" energy pill (expected).

## Each sortie (repeat 3×)
1. [ ] Dashboard → **Upload sortie N** → "verified". Sortie 1 only: Mission Planner → Plan → **Read WPs**:
       takeoff, speed, camera-distance on, the passes, camera-distance off, RTL. Same as the dashboard map.
2. [ ] **Pre panel:** drone ~1 m over the grey panel, RC12 → `CAM: pre_Fnn panel saved`.
3. [ ] Mode switch **Loiter**, arm (RC10), everyone back, mode switch **Auto** → it takes off by itself.
4. [ ] **Watch:**
   - `CAM: Fnn armed, recording`
   - climbs to 30 m, flies straight to the first pass, 5 m/s along the passes
   - the dashboard map turns each pass white as it's photographed; nothing turns white during transit or the turns
   - Mission Planner stays connected the whole time
5. [ ] It ends with RTL, lands at home and disarms. `CAM: Fnn done N img. Do post panel`.
       Write down **N** and the dashboard's planned trigger count for the sortie.
6. [ ] **Post panel** (RC12) → `post_Fnn panel saved` → `safe to unplug`.
7. [ ] Mode switch back to **Loiter**.
8. [ ] **Swap:** unplug the pack (that's also the power pull, **B5**), plug the next one in (or the same one back).
       `Jetson connected` → `CAM READY` → `CAM: batt …` (→ `FC battery set to NN%` if not full).
       Dashboard: next prompt is "Upload sortie N+1".

**Sortie 2: test the interruption.** About a minute into the passes, mode switch → **RTL**.
It comes home and lands. Post panel, mode switch → Loiter, swap. The dashboard should **re-split** the rest
and the next sortie should start ~11 m (two trigger distances) **before** where the photos stopped.

**Last sortie:** the dashboard says **Field complete**.

## Stop and take over (mode switch → Loiter) if
- it heads somewhere that isn't the next pass, climbs past ~35 m, or drifts off the line
- `JETSON LOST` in flight: the Pixhawk keeps flying the mission fine, but the photos stop. Bring it home (RTL)
- any battery failsafe on these short sorties (it shouldn't come close: something is wrong)

## Record per sortie
| Sortie | Pack | Rest V before | % msg | FC set msg? | Take-off | Landing | mAh at landing | N images | Planned | Notes |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | | | | | | | | | | |
| 2 | | | | | | | | | | interrupted |
| 3 | | | | | | | | | | |

## After the test
- [ ] **Undo the small-pack setting:**
  `ssh -t jetson 'cd ~/ms-survey-drone && git checkout deploy/jetson/surveydash.yaml && grep -n full_pack deploy/jetson/surveydash.yaml && sudo systemctl restart surveydash'` → `full_pack_minutes: 34`.
- [ ] Session folder (`~/Desktop/surveys` on the Jetson): **one** folder for the plot; `F0x/images/` per
      sortie; `calibration/` with pre and post for every flight; `SESSION.md` and `map.html` open and
      make sense (the map shows the photo positions covering the plot, no gap at the interruption).
- [ ] Image count per flight = CAM lines in that flight's `.BIN` (download the logs over USB later;
      panel shots also log CAM, so subtract them).
- [ ] A few photos: sharp, well exposed, looking straight down.
- [ ] `flight-log.csv`: one row per sortie (rest V before/after, mAh, minutes). 3 rows → the energy pill
      turns from "placeholder" to measured.
- [ ] Add the result to the end of this file and to `timeline.md`. Anything surprising goes in `findings.md`.
- [ ] The photos into WebODM. No orthomosaic has been made yet (`timeline.md`, "What's left").

## Results

**13 Nov, survey "test 2" (first multi-sortie survey):** 10 passes at 30 m in 4 sorties. The pilot
RTL'd sortie 2 in pass 6 and sortie 3 resumed it: 10/10 passes covered. Survey CAM lines in the `.BIN`s =
images saved: 116, 48 + 56, 58 (278), triggers consecutive, |roll| < 2.2°. Every upload read back and
matched; in a deliberate test Mission Planner's Write WPs replaced sortie 1, and the dashboard caught it
and uploaded again. All images carry EXIF GPS, within 30 cm of the autopilot's trigger positions. VIBE
< 22, no clipping, EKF test ratios < 0.3, 28 satellites. The swap fix set three partly used packs to
87, 71 and 89 %. **The images were unusable: far too dark** (flown 17:08–17:36 with an untuned locked
exposure). That led to the exposure lock per flight, the 2.2 mm camera profile and the skid masks
(`findings.md`, 13 Nov).

**14–15 Nov, four campus tests:** four multi-sortie surveys over a large open area on campus, flown as
if it were a paddy field, with the small-pack trick above. Sorties, swaps and resume worked, and each
survey's photos ended up in one session folder. Sorties not logged in `flight-log.csv`; no orthomosaic yet.
