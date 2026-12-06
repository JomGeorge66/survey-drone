# Crew card: paddy survey drone

One page, printed and kept with the drone. Messages starting `CAM:` come from the Jetson and show in
Mission Planner's **Messages** tab. If something here doesn't match what you see: **don't fly, call the project lead.**
A condensed version is also a 3D-printed plate (`cad/crew-card-plate/`): if you change this card, change the plate too.

**Project lead:** ______________________  **Phone:** ______________________

**Switches:** RC10 = Arm/Disarm · RC11 = flight mode (Stabilize, AltHold, **Loiter**, **Auto**, Land, RTL) ·
RC12 = **panel shot**.
**Laptop:** Mission Planner on the radio (always connected) + the dashboard at `http://jetson:8000`.

## Before leaving
- [ ] Packs charged (25.2 V). Laptop, radio, transmitter charged. Grey panel clean.
- [ ] **Jetson 12 V lead pushed fully home and tied down.** A loose plug = a whole sortie with no photos.
- [ ] **Plan to fly between about 9:30 and 2:30** (sun well up). Near sunset the photos come out black.

## Every sortie
1. Props clear, mode switch on **Loiter**, arm switch **off**. Plug in the pack. Step back.
2. Wait for **`Jetson connected`**, **`CAM READY …`** (about 1 min) and **`CAM: batt …V rest ~NN%`**.
   **No `CAM READY` = no photos: don't fly.** Unplug the pack, re-seat the Jetson's 12 V lead and the camera cable, plug back in.
   **`CAM: LIGHT TOO LOW` = too dark: don't fly** (the photos would be black).
3. Dashboard → **Fly** → **Upload sortie N**. Wait for "verified". The box at the top says what's next.
4. **Pre panel:** hold the drone ~1 m over the grey panel (no shadow on it), flick **RC12** →
   `CAM: pre_Fnn panel saved`. The left landing skid covers the left edge of the picture: keep the
   panel under the middle of the drone, not under the left skid.
5. Everyone back behind the pilot. **Arm in Loiter** (RC10), then mode switch to **Auto**: it takes off by itself.
6. During the flight: `CAM: Fnn armed, recording`, then at survey height `CAM: Fnn exposure locked …`.
   To take over: mode switch to **Loiter**. To come home: **RTL**.
7. After landing and disarming: `CAM: Fnn done N img. Do post panel` → **post panel** (RC12) →
   `post_Fnn panel saved` → **safe to unplug**.
8. **After any RTL landing (including low battery): flick the mode switch back to Loiter before arming
   again.** Otherwise it refuses with "RTL mode not armable".
9. Swap the pack and go back to step 1. The dashboard plans the next sortie from where the photos stopped.

## Messages that need action
| Message | Do this |
|---|---|
| no `CAM READY` after 2 min, or `Jetson not seen since boot` | don't fly. Unplug the pack, push the Jetson's 12 V lead and the camera cable home, wait 10 s, plug back in (a full restart). Still nothing: call the project lead |
| **`JETSON LOST`** (red, spoken) in the air | the Jetson lost power or its cable: **no photos from now on.** The drone itself is fine. Mode switch to **RTL**, land, unplug the pack, re-seat the Jetson's 12 V lead. The dashboard replans from where the photos stopped |
| **`JETSON LOST`** on the ground | don't arm; re-seat the Jetson's 12 V lead and wait for `Jetson back after N s` and `CAM READY` |
| `Jetson: capture stopped` / `capture not running` | no photos: same as `JETSON LOST` (RTL in the air, don't arm on the ground); call the project lead |
| `Jetson: dashboard stopped` | in the air: carry on, the mission is on the drone. After landing: call the project lead before the next sortie |
| `CAM: CAMERA NOT WORKING` | land; don't fly again until it's fixed |
| `CAM: LIGHT TOO LOW …` (on the ground or at arming) | don't fly: too dark for the camera. Come back with the sun higher |
| `CAM: Fnn PHOTOS TOO DARK` | RTL: this sortie's photos are no use. Don't fly again until the light is better |
| `CAM: Fnn exposure NOT locked, on auto` | carry on; tell the project lead |
| `CAM: … NO pre-flight panel` | step 4 was skipped: carry on, but don't skip the post panel |
| `CAM: batt … NOT FULL` | fine: the dashboard makes the sortie shorter to fit the pack |
| `CAM: pack ~NN%, FC thinks full: BATT_OPTIONS=1` | the low-battery return will be late: use a full pack, tell the project lead |
| `CAM: DISK LOW` | finish the field, tell the project lead |
| Low battery (Mission Planner) | it flies home by itself: let it land, don't override |

## Never
- Never stand inside the prop circle with a pack plugged in.
- Never put the mode switch on **Auto** while handling the drone: after an upload it would take off as soon as it is armed.
- Never plug a second battery into the Jetson's lead.
- Never unplug before `safe to unplug` (or before the post panel) unless something is wrong.
