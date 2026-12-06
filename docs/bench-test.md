# Bench test, with the props on

**Passed:** Part A on 12–13 Nov 2026, Part B by 15 Nov (exact date not recorded). Re-run it after any
change to the wiring, the Jetson's setup or the Pixhawk's parameters.

Goal: every link between the parts works on the real drone before it flies a dashboard sortie. Nothing
flies and **nothing is ever armed**. The props stay on, so the run is split in two:

- **Part A, no flight pack:** the Pixhawk on USB, the Jetson on its own adapter. With no flight pack
  the ESCs have no power, so the motors **cannot** turn whatever happens. Most of the test is here.
- **Part B, flight pack in:** only what needs the drone's own power. **Transmitter off** the whole
  time: with no RC link neither the RC10 arm switch nor the rudder stick can arm it, and the RC
  failsafe blocks arming from Mission Planner too. Stay outside the prop circle except to plug or
  unplug the pack.

What this run does not need to prove: survey photos in AUTO (they fire by distance flown: SITL proved
them, the dashboard sortie proves them in the air) and power in flight (the 12 Nov endurance flight
ran the Jetson off the drone for 23 min).

## Part A: Pixhawk on USB, Jetson on its adapter (motors can't spin)

Unplug the Jetson's 12 V lead from the drone and plug in its own adapter instead. **Never both at once**:
two supplies on one input without diodes.

- [x] **A1. Update and start the services** (on the Jetson, from the laptop):
  ```bash
  ssh -t jetson 'cd ~/ms-survey-drone && git pull && sudo cp -r capture/surveycam /opt/jetson-survey/ && sudo ./deploy/jetson/setup-services.sh'
  ```
  It ends with `ALL UP`. It already ran on 12 Nov; this re-run picks up the capture update (swap fix)
  and links `/etc/surveydash.yaml` to the repo's config. What it does: `docs/jetson-setup.md`,
  "Services: mavlink-router + dashboard at boot".
- [x] **A2. `BATT_OPTIONS 1` and `SCR_ENABLE 1`.** Mission Planner on USB → Full Parameter List →
  `BATT_OPTIONS` 0 → 1 and `SCR_ENABLE` 0 → 1 → Write Params → reboot the Pixhawk (unplug and replug
  USB). Then copy `ardupilot/scripts/jetson_watch.lua` (from a `git pull` on the Mission Planner PC)
  to **`APM/scripts/`** on the SD card: Config → **MAVFtp** → open `APM`, create `scripts` if it is
  missing, upload the file. Reboot again: Messages show `Jetson watch running (sysid 1)`, then
  `Jetson connected`. `docs/drone-params.md` steps 5 and 6.
- [x] **A3. Heartbeat through the router** (proven 12 Nov; check it again after A2's reboot).
  `ssh jetson journalctl -u surveycam -n 40 --no-pager | grep -iE "connected|CAM READY"` shows
  `autopilot sysid 1 connected`; Mission Planner's Messages show `CAM READY …`; the dashboard's top bar
  shows the autopilot (no "No telemetry from the autopilot"). If the USB doesn't power the GPS or the
  receiver, do A4–A6 in Part B instead.
- [x] **A4. Panel shot (transmitter on: safe here, no flight pack).** Flick **RC12** →
  `CAM: pre_Fnn panel saved` (or `post_Fnn`: the number follows the day's flights, e.g. the endurance
  flight was F01); the TIFF in `calibration/` opens and looks right.
- [x] **A5. Real geotag** (GPS fix: near a window or outside). Mission Planner → right-click the map →
  **Trigger Camera NOW**. Disarmed, every photo counts as a panel shot, so it lands in `calibration/`:
  `calibration/calibration.csv` has the real lat/lon on the new row, `exiftool` shows the GPS tags on the
  TIFF, the session folder has a field ID (not `NOFIX`), the field page at `http://jetson:8080` shows a
  preview. (Survey photos go to `Fnn/images/` + `images.csv` only when armed in a flight.)
  13 Nov: found that panel shots had no EXIF GPS (only `calibration.csv` had the position); fixed the
  same day, they are now tagged as soon as they are saved (`findings.md`, 13 Nov).
- [x] **A6. Mission upload.** Dashboard → draw the small plot you will fly (within 1 km of the drone) →
  Plan → Fly → **Upload sortie 1** → "verified". Mission Planner → Plan → **Read WPs** shows the same
  items. If the dashboard blocks the upload because there is no battery voltage on USB, do this in B3.
- [x] **A7. Reboot = swap.** Unplug and replug the Pixhawk's USB: `CAM READY` again, the session's
  events log `autopilot rebooted while disarmed: counted as a battery swap`, and the dashboard asks for
  the sortie to be uploaded again (the reboot cleared it). The panel number only moves on after a flight.
- [x] **A8. Jetson-lost alert** (Mission Planner speech on: Config → Planner → Speech). Pull the Jetson's
  adapter plug: within ~4 s Messages show **`JETSON LOST: no heartbeat (power/cable?)`** in red on the
  HUD, and every 30 s `JETSON LOST for N s`. Plug it back: about a minute later `Jetson back after N s`,
  and `CAM READY` again. Then one service alone: `ssh jetson sudo systemctl stop surveydash` →
  `Jetson: dashboard stopped (no heartbeat)` after ~6 s (no `JETSON LOST`);
  `ssh jetson sudo systemctl start surveydash` → `Jetson: dashboard back`.

## Part B: flight pack in, transmitter OFF, never armed

**Transmitter off before the pack goes in.** Mode switch position doesn't matter with no RC link.
Drone on the ground, outdoors for GPS. Unplug the USB and the Jetson's adapter; plug the Jetson's 12 V
lead back into the drone.

- [x] **B1. Drone power.** Pack in, step back. `Jetson connected`, `CAM READY` and `CAM: batt …V rest ~NN%` in Mission Planner (on the radio now: so the alerts reach the field laptop too).
- [x] **B2. Current.** Mission Planner Quick tab `current`, disarmed: idle, then while pressing
  **Trigger Camera NOW** a few times. The Jetson's 12 V output is rated 3 A = 36 W, which is about
  **1.4 A on the pack** at 25 V. The reading is the whole drone (Pixhawk, GPS, receiver too), so
  below ~1.3 A is fine. Above that, measure the Jetson's 12 V lead with a clamp or inline meter.
- [x] **B3. Upload again on drone power** (or for the first time, if A6 was blocked): Upload sortie 1 →
  "verified" → Mission Planner Read WPs matches.
- [x] **B4. Swap fix** (if you have a partly used pack): pack in → within ~10 s of `CAM READY`:
  `CAM: pack ~NN%: FC battery set to NN%`; Quick tab `battery_usedmah` ≈ (100 − NN) % × 16 000. With a
  full pack nothing happens. `docs/battery.md`, "Checking the swap fix".
- [x] **B5. Power pull.** 2–3 × Trigger Camera NOW, then unplug the pack right after the last one.
  Plug it back: `CAM READY`, every TIFF opens, the session carries on, and
  `ssh jetson journalctl -b -1 -u surveycam --no-pager | tail` shows the log from before the pull.

When every box is ticked, the drone is ready for a multi-sortie test (`field-test-multisortie.md`), with
`crew-card.md` in hand. Note what you re-ran, and when, in `timeline.md`.
