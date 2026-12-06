"""Mission building, the outbound allowlist and the source scan that keeps GUIDED/arming out."""
import re
import unittest
from pathlib import Path

import helpers  # noqa: F401
from helpers import BACKEND, HOME, ZED_X, ZED_X_TURNED, params, rectangle

from pymavlink.dialects.v20 import ardupilotmega as apm

from surveydash import mission as mi
from surveydash.config import load, validate
from surveydash.models import Work
from surveydash.planner import plan_survey
from surveydash.safety import SafeSender, SafetyViolation, check_own_sysid, validate_mission

FIELD = rectangle()
PARAMS = params(heading_deg=90)
PLAN = plan_survey(FIELD, PARAMS, ZED_X)
TURNED = plan_survey(FIELD, PARAMS, ZED_X_TURNED)


def build(work=None, p=PARAMS, plan=PLAN):
    work = work or [Work(pass_id=0, from_m=0, to_m=plan.passes[0].length_m),
                    Work(pass_id=1, from_m=0, to_m=plan.passes[1].length_m)]
    return mi.build_sortie(plan, p, work, HOME, 10.0)


def renumber(items):
    return [it.model_copy(update={"seq": i}) for i, it in enumerate(items)]


class MissionTest(unittest.TestCase):
    def test_layout(self):
        items = build()
        cmds = [it.command for it in items]
        self.assertEqual(items[0].role, "home")
        self.assertEqual(cmds[1], mi.NAV_TAKEOFF)
        self.assertEqual(cmds[2], mi.DO_CHANGE_SPEED)
        self.assertEqual(cmds[-1], mi.NAV_RETURN_TO_LAUNCH)
        roles = [it.role for it in items[3:-1]]
        self.assertEqual(roles, ["lead_in", "entry", "trig_on", "exit", "trig_off", "overshoot"] * 2)
        self.assertNotIn(mi.CONDITION_YAW, cmds)          # faces the way it flies: WP_YAW_BEHAVIOR does it
        trig_on = [it for it in items if it.role == "trig_on"]
        self.assertTrue(all(it.params[0] == round(PLAN.trigger_m, 2) and it.params[2] == 1 for it in trig_on))
        self.assertEqual([it.seq for it in items], list(range(len(items))))
        self.assertEqual(validate_mission(items, PLAN, PARAMS, FIELD, HOME, 1000), [])

    def test_no_lead_in_or_overshoot(self):
        p = params(heading_deg=90, lead_in_m=0, overshoot_m=0)
        items = build(p=p)
        self.assertNotIn("lead_in", [it.role for it in items])
        self.assertNotIn("overshoot", [it.role for it in items])

    def test_partial_pass(self):
        items = build([Work(pass_id=3, from_m=50, to_m=120)])
        p = PLAN.passes[3]
        from surveydash.planner import progress_on_pass
        entry = next(it for it in items if it.role == "entry")
        exit_ = next(it for it in items if it.role == "exit")
        self.assertAlmostEqual(progress_on_pass(p, (entry.lat, entry.lon)), 50, delta=0.05)
        self.assertAlmostEqual(progress_on_pass(p, (exit_.lat, exit_.lon)), 120, delta=0.05)
        with self.assertRaises(ValueError):
            build([Work(pass_id=3, from_m=50, to_m=999)])

    def test_validate_catches_tampering(self):
        items = build()
        bad = [it.model_copy() for it in items]
        self.assertEqual((items[3].role, items[4].role), ("lead_in", "entry"))
        bad[4] = bad[4].model_copy(update={"lat": bad[4].lat + 0.01})      # ~1.1 km off
        self.assertTrue(any("outside the field" in e for e in validate_mission(bad, PLAN, PARAMS, FIELD, HOME, 1000)))
        bad = [it.model_copy() for it in items]
        bad[3] = bad[3].model_copy(update={"alt": 80.0})
        self.assertTrue(any("altitude" in e for e in validate_mission(bad, PLAN, PARAMS, FIELD, HOME, 1000)))
        bad = [it.model_copy() for it in items[:-1]]
        self.assertTrue(any("RETURN_TO_LAUNCH" in e for e in validate_mission(bad + [items[-2]], PLAN, PARAMS, FIELD, HOME, 1000)))
        bad = [it.model_copy() for it in items]
        bad[2] = bad[2].model_copy(update={"command": 400})   # COMPONENT_ARM_DISARM smuggled in as an item
        self.assertTrue(any("not allowed" in e for e in validate_mission(bad, PLAN, PARAMS, FIELD, HOME, 1000)))
        no_off = [it for it in items if not (it.role == "trig_off" and it.work == 1)]
        no_off = [it.model_copy(update={"seq": i}) for i, it in enumerate(no_off)]
        self.assertTrue(any("still triggering" in e for e in validate_mission(no_off, PLAN, PARAMS, FIELD, HOME, 1000)))
        self.assertTrue(any("from home" in e for e in validate_mission(items, PLAN, PARAMS, FIELD, HOME, 100)))

    def test_waypoints_file(self):
        text = mi.waypoints_file(build())
        lines = text.strip().split("\n")
        self.assertEqual(lines[0], "QGC WPL 110")
        first = lines[1].split("\t")
        self.assertEqual(len(first), 12)
        self.assertEqual(first[1], "1")          # home is the current item
        self.assertEqual(lines[2].split("\t")[3], str(mi.NAV_TAKEOFF))

    def test_digest_and_compare(self):
        a, b = build(), build()
        self.assertEqual(mi.digest(a), mi.digest(b))
        self.assertEqual(mi.compare(a, b), [])
        # ArduPilot rewrites home and may report frame 6 for 3: neither counts as a difference
        b[0] = b[0].model_copy(update={"lat": 0.0, "lon": 0.0})
        b[4] = b[4].model_copy(update={"frame": mi.FRAME_GLOBAL_RELATIVE_ALT_INT})
        self.assertEqual(mi.compare(a, b), [])
        self.assertEqual(mi.digest(a), mi.digest(b))
        b[4] = b[4].model_copy(update={"alt": 31.0})
        self.assertEqual(len(mi.compare(a, b)), 1)
        self.assertNotEqual(mi.digest(a), mi.digest(b))
        self.assertIn("holds", mi.compare(a, b[:-1])[0])


class TurnedCameraMissionTest(unittest.TestCase):
    """Camera turned 90 degrees on its mount: the drone is held 90 degrees off its track on every leg."""

    def test_layout(self):
        items = build(plan=TURNED)
        roles = [it.role for it in items]
        piece = ["lead_in", "yaw", "entry", "yaw", "trig_on", "exit", "yaw", "trig_off", "overshoot"]
        self.assertEqual(roles, ["home", "takeoff", "speed", "yaw"] + piece + ["yaw"] + piece + ["rtl"])
        self.assertEqual([it.seq for it in items], list(range(len(items))))
        bearings = [p.bearing_deg for p in TURNED.passes[:2]]
        self.assertEqual(sorted(bearings), [90.0, 270.0])
        for it in items:
            if it.role == "yaw":                         # work i flies pass i here
                self.assertEqual(it.command, mi.CONDITION_YAW)
                self.assertEqual(it.params, ((bearings[it.work] - 90.0) % 360.0, 0.0, 0.0, 0.0))
        # the yaw after the first overshoot is the second pass's: the drone turns on the way there
        overshoot = roles.index("overshoot")
        self.assertEqual((items[overshoot + 1].role, items[overshoot + 1].work), ("yaw", 1))
        self.assertEqual(validate_mission(items, TURNED, PARAMS, FIELD, HOME, 1000), [])

    def test_without_overshoot_the_camera_stops_before_the_turn(self):
        p = params(heading_deg=90, overshoot_m=0)
        items = build(p=p, plan=TURNED)
        roles = [it.role for it in items]
        first_off = roles.index("trig_off")
        self.assertEqual(roles[first_off - 1:first_off + 2], ["exit", "trig_off", "yaw"])
        self.assertEqual(items[first_off + 1].work, 1)
        self.assertEqual(roles[-3:], ["exit", "trig_off", "rtl"])
        self.assertEqual(validate_mission(items, TURNED, p, FIELD, HOME, 1000), [])

    def test_validate_catches_bad_headings(self):
        items = build(plan=TURNED)
        on = [k for k, it in enumerate(items) if it.role == "trig_on"][0] - 1    # the heading for the camera-on leg
        self.assertEqual(items[on].role, "yaw")

        def errors(k, params4):
            bad = list(items)
            bad[k] = items[k].model_copy(update={"params": params4})
            return validate_mission(bad, TURNED, PARAMS, FIELD, HOME, 1000)

        h = items[on].params[0]
        # turned the wrong way round: still the next pass's heading, so only the leg check sees it
        self.assertTrue(any("camera is on" in e for e in errors(on, ((h + 180) % 360, 0.0, 0.0, 0.0))))
        self.assertTrue(any("absolute" in e for e in errors(on, (h, 0.0, 0.0, 1.0))))
        self.assertTrue(any("not a pass bearing" in e for e in errors(on, (33.0, 0.0, 0.0, 0.0))))
        no_yaw = renumber([it for k, it in enumerate(items) if k != on])
        self.assertTrue(any("camera is on" in e for e in validate_mission(no_yaw, TURNED, PARAMS, FIELD, HOME, 1000)))
        # headings in a mission for a camera that faces forward
        self.assertTrue(any("faces the way it flies" in e
                            for e in validate_mission(items, PLAN, PARAMS, FIELD, HOME, 1000)))

    def test_read_back_compares_headings(self):
        a, b = build(plan=TURNED), build(plan=TURNED)
        self.assertEqual(mi.compare(a, b), [])
        k = next(i for i, it in enumerate(b) if it.role == "yaw")
        b[k] = b[k].model_copy(update={"params": (b[k].params[0] + 1.0, 0.0, 0.0, 0.0)})
        self.assertEqual(len(mi.compare(a, b)), 1)
        self.assertNotEqual(mi.digest(a), mi.digest(b))
        self.assertIn(f"\t{mi.CONDITION_YAW}\t", mi.waypoints_file(a))      # in the Mission Planner backup too


class SafeSenderTest(unittest.TestCase):
    def setUp(self):
        self.mav = apm.MAVLink(None, srcSystem=245, srcComponent=191)
        self.sent = []
        self.armed = False
        self.s = SafeSender(self.sent.append, lambda: self.armed)

    def test_allows_the_dashboard_messages(self):
        mav = self.mav
        for msg in [mav.heartbeat_encode(6, 8, 0, 0, 4),
                    mav.command_long_encode(1, 1, 511, 0, 33, 200000, 0, 0, 0, 0, 0),
                    mav.command_long_encode(1, 1, 512, 0, 242, 0, 0, 0, 0, 0, 0),
                    mav.mission_count_encode(1, 1, 5, 0),
                    mav.mission_item_int_encode(1, 1, 1, 3, 16, 0, 1, 0, 0, 0, 0, 1, 1, 30, 0),
                    mav.mission_request_list_encode(1, 1, 0),
                    mav.mission_request_int_encode(1, 1, 0, 0),
                    mav.mission_ack_encode(1, 1, 0, 0)]:
            self.s.send(msg)
        self.assertEqual(len(self.sent), 8)

    def test_refuses_flight_control(self):
        mav = self.mav
        forbidden = [
            mav.command_long_encode(1, 1, 400, 0, 1, 0, 0, 0, 0, 0, 0),     # COMPONENT_ARM_DISARM
            mav.command_long_encode(1, 1, 176, 0, 1, 4, 0, 0, 0, 0, 0),     # DO_SET_MODE (GUIDED)
            mav.command_long_encode(1, 1, 22, 0, 0, 0, 0, 0, 0, 0, 30),     # NAV_TAKEOFF as a command
            mav.command_long_encode(1, 1, 300, 0, 0, 0, 0, 0, 0, 0, 0),     # MISSION_START
            mav.command_long_encode(1, 1, 192, 0, -1, 0, 0, 0, 0, 0, 0),    # DO_REPOSITION
            mav.command_long_encode(1, 1, 246, 0, 1, 0, 0, 0, 0, 0, 0),     # PREFLIGHT_REBOOT_SHUTDOWN
            mav.set_mode_encode(1, 1, 4),
            mav.mission_set_current_encode(1, 1, 5),
            mav.rc_channels_override_encode(1, 1, *([1500] * 8)),
            mav.manual_control_encode(1, 0, 0, 500, 0, 0),
            mav.set_position_target_global_int_encode(0, 1, 1, 6, 0, 0, 0, 30, 0, 0, 0, 0, 0, 0, 0, 0),
            mav.param_set_encode(1, 1, b"WPNAV_SPEED", 1000, 9),
            mav.command_int_encode(1, 1, 6, 192, 0, 0, 0, 0, 0, 0, 0, 0, 30),
            mav.mission_clear_all_encode(1, 1, 0),
            mav.mission_count_encode(1, 1, 3, 1),                           # fence
        ]
        for msg in forbidden:
            with self.subTest(msg=msg.get_type()), self.assertRaises(SafetyViolation):
                self.s.send(msg)
        self.assertEqual(self.sent, [])

    def test_no_mission_writes_while_armed(self):
        self.armed = True
        with self.assertRaises(SafetyViolation):
            self.s.send(self.mav.mission_count_encode(1, 1, 5, 0))
        with self.assertRaises(SafetyViolation):
            self.s.send(self.mav.mission_item_int_encode(1, 1, 1, 3, 16, 0, 1, 0, 0, 0, 0, 1, 1, 30, 0))
        self.s.send(self.mav.mission_request_list_encode(1, 1, 0))   # reading back is fine
        self.assertEqual(len(self.sent), 1)

    def test_mission_item_commands_limited(self):
        with self.assertRaises(SafetyViolation):
            self.s.send(self.mav.mission_item_int_encode(1, 1, 1, 3, 400, 0, 1, 1, 0, 0, 0, 0, 0, 0, 0))
        self.s.send(self.mav.mission_item_int_encode(1, 1, 4, 2, 115, 0, 1, 270, 0, 0, 0, 0, 0, 0, 0))   # CONDITION_YAW
        self.assertEqual(len(self.sent), 1)

    def test_sysid(self):
        check_own_sysid(245)
        for bad in (255, 0, 256):
            with self.assertRaises(ValueError):
                check_own_sysid(bad)
        cfg = load(None)
        cfg["mavlink"]["system_id"] = 255
        with self.assertRaises(ValueError):
            validate(cfg)


class SourceScanTest(unittest.TestCase):
    """Fails if a way to fly the vehicle creeps back into the dashboard package."""

    FORBIDDEN = [
        r"\bset_mode\w*\(", r"arducopter_arm", r"\.arm\(\)", r"motors_armed_wait",
        r"COMPONENT_ARM_DISARM", r"MAV_CMD_DO_SET_MODE", r"MAV_CMD_MISSION_START", r"DO_REPOSITION",
        r"SET_POSITION_TARGET", r"set_position_target", r"rc_channels_override", r"manual_control",
        r"mission_set_current", r"param_set", r"command_int", r"GUIDED", r"\.mav\.send\(",
        r"_send\(.*command_long", r"command_long_send", r"mission_count_send", r"mission_item_int_send",
    ]
    ALLOWED = {
        # the guard itself documents what it refuses; the link wires SafeSender to the socket exactly once
        "safety.py": {r"GUIDED", r"MAV_CMD_DO_SET_MODE", r"mission_set_current"},
        "link.py": {r"\.mav\.send\("},
        "__init__.py": {r"GUIDED"},
    }

    def test_no_flight_control_in_source(self):
        pkg = BACKEND / "surveydash"
        problems = []
        for path in sorted(pkg.glob("*.py")):
            text = path.read_text(encoding="utf-8")
            for pat in self.FORBIDDEN:
                if pat in self.ALLOWED.get(path.name, set()):
                    continue
                for m in re.finditer(pat, text):
                    line = text.count("\n", 0, m.start()) + 1
                    problems.append(f"{path.name}:{line}: {m.group(0)}")
        self.assertEqual(problems, [], "flight-control code found in the dashboard:\n" + "\n".join(problems))

    def test_link_sends_only_through_the_guard(self):
        text = (BACKEND / "surveydash" / "link.py").read_text(encoding="utf-8")
        self.assertEqual(text.count(".mav.send"), 1)
        self.assertIn("SafeSender(self.conn.mav.send", text)
        self.assertNotRegex(text, r"\.write\(")

    def test_devsim_is_not_imported_by_the_dashboard(self):
        for path in (BACKEND / "surveydash").glob("*.py"):
            self.assertNotIn("devsim", path.read_text(encoding="utf-8"), path.name)


if __name__ == "__main__":
    unittest.main()
