# 17 Nov 2026: loss of thrust at 21 minutes

**Summary.** On the first endurance flight after AutoTune, the drone hovered normally for 21½ minutes,
then started a slow wobble, sank about 2 m in AltHold although the flight controller was asking for
up to 97 % throttle, and landed hard. On the ground the motors spun up again until the pilot disarmed.
The cause was an ESC setting, **BLHeli_32 *Low RPM Power Protect* = On**, which capped the power the
ESCs would deliver once the pack voltage had sagged. With it turned **Off**, the next flight hovered
normally down to 12.4 V and lasted 29 minutes.

Log: `2026-11-17 00-45-27.bin` (ArduCopter 4.6.3). Times are counted from arming (the start of the log), like Mission Planner's time-in-air clock.

## What the log shows

![The last 100 seconds](../figures/fig06_incident_last_100s.png)

| Flight time | Event |
|---|---|
| 0:00–21:30 | Steady hover in AltHold at ~2 m real height, 22 A, motors at ~5,300 RPM. Attitude error < 0.5° |
| 20:03 / 20:39 | `BATT_LOW_VOLT` lowered 13.0 → 12.8 and `RTL_ALT` 15 → 5 m *in flight*, so the low-battery RTL couldn't trigger |
| **21:33** | Wobble starts. Battery 13.36 V under load (3.34 V/cell). From here the throttle demand rises, but **motor RPM and battery current stay flat** |
| 22:18–22:21 | Throttle demand 70–97 %, drone sinking ~1 m/s. ArduPilot logs *Potential Thrust Loss* three times between 22:20 and 22:23 (a motor at 100 % while descending) |
| 22:21 | Touchdown. AltHold still has its target ~2 m higher, so it keeps pushing 80–96 % throttle into the ground |
| 22:22 | Pilot pulls throttle to minimum: AltHold only starts lowering its target, so the motors keep running for ~1.5 s ("as if it wanted to fly again"). At 22:23 a brief full pitch-stick input tips the drone to ~66° |
| 22:24 | Disarmed with the switch |

About 5 minutes later, with the low-battery action set to 0 (none) and the same pack at 13.95 V,
the drone was armed again. It hovered in Stabilize, but 3 s after switching to Loiter it showed the
same thrust loss and was disarmed. The problem was repeatable on a sagging pack.

## Why

Rule-outs first:

- **Not the tune.** 21 minutes of hover with < 0.5° attitude error on the new gains.
- **Not vibration.** 2.6–4.5 m/s², no clipping, all flight.
- **Not the battery collapsing.** Voltage stayed at 13.2 V and current at ~22 A while throttle
  demand doubled; a pack that couldn't deliver would have sagged hard.
- **Not ESC low-voltage cut-off.** That was the first guess; BLHeliSuite32 showed *Low Voltage
  Protection: Off* on all four ESCs.

What BLHeliSuite32 did show was **Low RPM Power Protect: On**. This feature limits how much power the
ESC applies according to how fast the motor is already turning, to stop it losing sync at low speed.
BLHeli_32's own description says turning it off may be needed to reach full power with **low-KV
motors on a low supply voltage**: here, 920 KV motors swinging 10-inch props at the end of a 4S pack:

1. As the pack sags, the motors need a larger share of the supply voltage to hold hover RPM.
2. The power cap depends on RPM, not voltage. At ~3.34 V/cell, hover RPM needed more power than the
   cap allowed at hover RPM.
3. To go faster a motor needs more power, but the cap only rises once it's already faster. The
   motors were stuck at hover RPM: thrust no longer followed the command, the controller overcorrected
   (the slow wobble) and the drone sank.

## Fix and proof

In BLHeliSuite32, on all four ESCs: **Low RPM Power Protect → Off** and **Demag Compensation
Low → High** (High reduces the desync risk that switching the protection off brings). After *Write
Setup*, read each ESC back and check.

![Before vs after the ESC fix](../figures/fig07_before_after_esc_fix.png)

Same pack type, same hover. Before the fix (orange) the throttle and motor command shoot up below
13.36 V. After it (blue, 29-min flight at 03:09) both keep rising smoothly as the pack sags, down to
12.4 V under load (3.1 V/cell), and the flight ended on the battery failsafe instead.

## Lessons

- **Check ESC settings as part of the build checklist, not only the flight controller.** Write down
  every BLHeliSuite32 value in `05-parameters.md` once confirmed. The survey drone's ESCs should be
  checked for the same setting.
- **Don't change failsafe parameters in the air.** Twice now `BATT_LOW_VOLT` has been lowered mid-flight
  to keep testing (17 Nov 00:45 and 02:56). For an endurance test, set the thresholds you mean on
  the ground, and leave a margin.
- **Don't re-fly a pack that has just shown a problem.** The second arm on 13.95 V repeated the fault
  at low altitude.
- **AltHold/Loiter on the ground keep pushing toward their target altitude.** After an unplanned
  touchdown, disarm (switch) rather than waiting for the throttle stick to bring the motors down.
- ArduPilot's *Potential Thrust Loss* message is worth a pre-flight-briefing mention: if it appears,
  land immediately.
