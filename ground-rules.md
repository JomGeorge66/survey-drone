# Ground rules

For everyone who works on this repo: students, staff and AI coding agents alike. Read it before your
first change. If a rule gets in your way, change it here and say why. Don't quietly work around it.

## Safety (not negotiable)

1. **Our software never flies the drone.** It never sends GUIDED, arm, takeoff or mode-change commands.
   It uploads AUTO missions; the pilot arms in Loiter and switches to AUTO on the RC. In the dashboard
   every outbound MAVLink message goes through `safety.SafeSender`, and `tests/test_mission_safety.py`
   fails if anything gets around it. Missions only change while the drone is on the ground.
2. **Mission Planner on the telemetry radio stays connected** as the backup ground station, every flight.
   Our MAVLink system id is never 255, because that is Mission Planner's (the dashboard is 245/191).
3. **SITL first, then the bench, then the air.** Nothing new flies before it has passed in ArduPilot SITL
   (`docs/reference.md`). The bench is props off, or props on with no flight pack, or pack in with the
   transmitter off (`docs/bench-test.md`).
4. **Never load `ardupilot/params/survey_capture.parm` onto the real drone.** It is for SITL. The real
   drone's changes are listed one by one in `docs/drone-params.md`. Export the parameters before you change any.
5. **One power source on the Jetson at a time.** Never connect its bench adapter and the drone's 12 V
   lead together: there are no diodes yet.
6. **Don't upgrade JetPack/L4T on the Jetson** unless Stereolabs has a ZED Link Duo driver for that exact
   L4T version. The L4T packages and the driver are on `apt-mark hold` for this reason (`docs/jetson-setup.md`).
   A driver built for a neighbouring L4T version is what broke the camera on 8 Nov 2026.
7. **In the field, follow `docs/crew-card.md`.** No `CAM READY` = no photos = don't fly.

## Facts that trip people up

- The drone runs **ArduCopter 4.6.x** (old parameter names, in cm/s). SITL on the dev VM is 4.7.2 (new
  names, in m/s) and silently ignores old names in a `.parm` file. Everything our software relies on is
  the same in both (`docs/drone-params.md`); for an exact match use Copter-4.6.3 SITL (`docs/reference.md` R13).
- The camera is the **wide ZED X (2.2 mm)** and the left landing skid is in every photo. Plans use the
  dashboard profile `zedx-2.2mm`; the capture service masks the skid.
- The Jetson's dashboard config is **`deploy/jetson/surveydash.yaml` in git**. Change it on a laptop and
  push. The Jetson's deploy key is read-only, so an edit made on the Jetson blocks its next `git pull`.
- The capture service runs from a **copy in `/opt/jetson-survey`**, so `git pull` alone doesn't update it
  (`docs/jetson-setup.md`, "Services").
- Start SITL from `~/ardupilot/ArduCopter`: it keeps its parameters in `eeprom.bin` in whatever folder
  you start it from (`docs/reference.md` R1).
- From Windows PowerShell, `ssh jetson '… "…" …'` mangles the inner quotes. Log in with `ssh jetson` and
  type the command there.

## Tests

Run them before every push. Kill leftover simulators first (`docs/reference.md` R9).

```bash
# from the repo root, each in its venv (capture: docs/reference.md R6; dashboard: dashboard/README.md)
(cd capture && python3 -m unittest discover -s tests)             # numpy, opencv-python-headless, pymavlink, pyyaml
(cd capture && python3 tests/sitl_test.py ~/ardupilot)            # capture service against SITL
(cd dashboard/backend && python -m unittest discover -s tests)    # ~90 s, includes the devsim drill
(cd dashboard/frontend && npm test && npm run build)
python3 ardupilot/tests/sitl_jetson_watch.py ~/ardupilot          # the Pixhawk's Jetson-lost script
```

## When you finish a piece of work

1. Run the unit tests and the SITL test for the part you changed.
2. Update the doc that describes it (the part's README or the file in `docs/`). If it closes an open
   item or is a milestone, add it to `docs/timeline.md` with the date.
3. Add anything that surprised you to `docs/findings.md`: dated, newest first. Say what happened, why,
   what fixed it and how to check it.

## Writing docs

- Use real dates (`13 Nov 2026`, or `13 Nov` inside a dated file), never "today" or "last week".
- Say how you know: measured, read from a log, checked in the source, or assumed. Mark assumptions.
- Commands must be copy-pasteable and say where they run (laptop, dev VM, Jetson, MAVProxy console).
- File names: lowercase, words joined by hyphens (`bench-test.md`).
- Don't rewrite history. If a finding turns out wrong, mark it and point to the correction (see the
  8 Nov and 9 Nov mission-reset findings).

## Git

- `main` is what the Jetson runs. Work on a branch and merge it with a pull request.
- Commit messages: `area: what changed` (for example `capture: geotag panel shots in calibration/`).
- Never commit flight logs (`.BIN`, `.tlog`), photos, venvs or `node_modules` (`.gitignore` covers
  them), or secrets: hotspot password, Tailscale keys, SSH keys.

AI coding agents follow these same rules. `CLAUDE.md` only points here.
