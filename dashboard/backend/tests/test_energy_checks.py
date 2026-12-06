"""Battery model, flight-log endurance, pre-upload checks and the next-action prompt."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

import helpers  # noqa: F401
from helpers import BACKEND

from surveydash.checks import Context, NextSortie, next_action, resume_hazard, upload_checks
from surveydash.energy import REST_CURVES, EnergyModel, load_energy_model, rest_pct
from surveydash.models import Sortie, Work

REPO = BACKEND.parents[1]
ENERGY_CFG = {"full_pack_minutes": 20, "flight_log": "log.csv"}


class EnergyTest(unittest.TestCase):
    def test_curve_matches_capture_service(self):
        geo_py = REPO / "capture" / "surveycam" / "geo.py"
        spec = importlib.util.spec_from_file_location("capture_geo", geo_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.REST_CURVES, REST_CURVES,
                         "keep surveydash/energy.py REST_CURVES identical to capture/surveycam/geo.py")

    def test_rest_pct(self):
        self.assertEqual(rest_pct(6 * 3.71, 6), 50)
        self.assertEqual(rest_pct(3 * 4.2, 3), 100)
        self.assertEqual(rest_pct(0, 6), -1)
        with self.assertRaises(ValueError):
            rest_pct(24, 6, "nimh")

    def test_usable_time(self):
        m = EnergyModel(20, "placeholder", 0, "")
        self.assertEqual(m.usable_s(100, 30), 20 * 60 * 0.7)
        self.assertEqual(m.usable_s(25, 30), 0)

    def _model(self, text):
        with tempfile.TemporaryDirectory() as d:
            if text is not None:
                (Path(d) / "log.csv").write_text(text)
            return load_energy_model(ENERGY_CFG, 6, "liion", Path(d))

    def test_placeholder_without_log(self):
        m = self._model(None)
        self.assertEqual((m.source, m.full_pack_min), ("placeholder", 20))

    def test_placeholder_with_too_few_rows(self):
        head = "date,field,sortie,pack,rest_v_before,rest_v_after,mah,flight_min,mission_min,wind,notes\n"
        m = self._model(head + "2026-12-01,FLD-001,1,A,25.2,22.26,9000,15,12,2,\n")
        self.assertEqual(m.source, "placeholder")
        self.assertEqual(m.rows, 1)

    def test_from_flight_log(self):
        head = "date,field,sortie,pack,rest_v_before,rest_v_after,mah,flight_min,mission_min,wind,notes\n"
        # 4.20 -> 3.71 V/cell is 100 -> 50 %: 15 min for 50 % -> 30 min per full pack
        rows = "".join(f"2026-12-0{i},FLD-001,{i},A,25.20,22.26,9000,15,12,2,\n" for i in range(1, 4))
        m = self._model(head + rows + "bad,row,,,x,y,,,,,\n")
        self.assertEqual(m.source, "flight-log")
        self.assertEqual(m.rows, 3)
        self.assertAlmostEqual(m.full_pack_min, 30.0, delta=0.1)


def sortie(status="uploaded", n=1, flights=0):
    return Sortie(n=n, status=status, work=[Work(pass_id=0, from_m=0, to_m=100)], est_s=600, budget_s=840,
                  mission=[], digest="abc", uploaded_at="t", flights=flights)


def ready(**kw):
    base = dict(link_ok=True, gps_fix=3, sats=14, field_distance_m=30, rest_v=12.4, rest_pct=95,
                rest_source="telemetry", energy_source="flight-log", energy_full_min=20, has_boundary=True,
                total_passes=12, next=NextSortie(1, 3, 4, 600, 840),
                capture={"reachable": True, "camera_ok": True, "free_gb": 400, "next_panel_tag": "pre_F01"})
    base.update(kw)
    return Context(**base)


def levels(checks):
    return {c.id: c.level for c in checks}


class UploadChecksTest(unittest.TestCase):
    def test_all_clear(self):
        lv = levels(upload_checks(ready()))
        self.assertNotIn("block", lv.values())
        self.assertNotIn("warn", lv.values())

    def test_blockers(self):
        cases = {
            "link": dict(link_ok=False), "armed": dict(armed=True), "gps": dict(gps_fix=2),
            "distance": dict(field_distance_m=5000), "battery": dict(rest_v=None),
            "plan": dict(next=None), "transfer": dict(transfer_busy=True),
        }
        for check_id, kw in cases.items():
            with self.subTest(check_id):
                self.assertEqual(levels(upload_checks(ready(**kw)))[check_id], "block")
        self.assertEqual(levels(upload_checks(ready(rest_pct=30)))["battery"], "block")
        self.assertEqual(levels(upload_checks(ready(first_insufficient=True)))["battery"], "block")
        self.assertEqual(levels(upload_checks(ready(plan_error="crosses itself")))["plan"], "block")

    def test_warnings(self):
        self.assertEqual(levels(upload_checks(ready(energy_source="placeholder")))["energy"], "warn")
        self.assertEqual(levels(upload_checks(ready(capture={"reachable": False})))["capture"], "warn")
        self.assertEqual(levels(upload_checks(ready(capture={"reachable": True, "camera_ok": False})))["camera"], "warn")
        self.assertEqual(levels(upload_checks(ready(capture={"reachable": True, "camera_ok": True, "free_gb": 5})))["disk"], "warn")
        self.assertEqual(levels(upload_checks(ready(field_distance_m=None)))["distance"], "warn")

    def test_autopilot_camera_parameters(self):
        cap = {"reachable": True, "camera_ok": True, "free_gb": 400,
               "fc_camera": {"cam1_type": 0, "panel_rc": 8, "panel_rc_option": 0}}
        lv = levels(upload_checks(ready(capture=cap)))
        self.assertEqual((lv["cam_trigger"], lv["panel_switch"]), ("block", "warn"))
        cap["fc_camera"] = {"cam1_type": 5, "panel_rc": 8, "panel_rc_option": 9}
        lv = levels(upload_checks(ready(capture=cap)))
        self.assertNotIn("cam_trigger", lv)
        self.assertNotIn("panel_switch", lv)
        cap["fc_camera"] = {"cam1_type": None, "panel_rc": 8, "panel_rc_option": None}   # not read yet
        self.assertNotIn("cam_trigger", levels(upload_checks(ready(capture=cap))))

    def test_prompts_name_the_panel_switch_channel(self):
        """Our drone's panel switch is RC12 (SITL: RC8); the prompts say whichever the capture service watches."""
        landed = sortie("landed", flights=1)
        cap = {"reachable": True, "camera_ok": True, "free_gb": 400, "next_panel_tag": "post_F01",
               "fc_camera": {"cam1_type": 5, "panel_rc": 12, "panel_rc_option": 9}}
        p = next_action(ready(current=landed, capture=cap))
        self.assertIn("flick RC12", p.detail)
        cap["fc_camera"] = None                        # old capture service: no channel reported
        self.assertIn("flick the panel switch", next_action(ready(current=landed, capture=cap)).detail)

    def test_capture_survey(self):
        """Photos go to this survey's own session folder on the Jetson, or the pilot is told."""
        cap = lambda **kw: {"reachable": True, "camera_ok": True, "free_gb": 400, "next_panel_tag": "pre_F01",
                            "session": "2026-11-10_FLD-001", **kw}
        self.assertNotIn("capture_survey", levels(upload_checks(ready(job_id="B", capture=cap(survey_set="B", survey_id="B")))))
        # an old capture service, or the POST has not gone through yet
        self.assertEqual(levels(upload_checks(ready(job_id="B", capture=cap())))["capture_survey"], "warn")
        # taken, but GPS says the drone is far from this survey's boundary
        c = upload_checks(ready(job_id="B", capture=cap(survey_set="B", survey_id=None)))
        self.assertEqual(levels(c)["capture_survey"], "warn")
        self.assertIn("2026-11-10_FLD-001", next(x.detail for x in c if x.id == "capture_survey"))
        # waiting for the previous survey's post-flight panel: expected, not a warning
        self.assertNotIn("capture_survey", levels(upload_checks(ready(
            job_id="B", capture=cap(survey_set="B", survey_id="A", next_panel_tag="post_F04")))))

    def test_camera_mount_matches_the_capture_service_and_the_plan(self):
        """Turning the camera means changing the dashboard's profile and /etc/surveycam.yaml together."""
        turned = dict(camera_profile="zedx-2.2mm-turned",
                      camera_mount={"mount_yaw_deg": 90, "blocked_px": [[0, 1090, 1920, 1200]]})
        cap = lambda m: {"reachable": True, "camera_ok": True, "free_gb": 400, "camera_mount": m}
        same = {"mount_yaw_deg": 90, "mask_px": [[0, 1090, 1920, 1200]]}
        self.assertNotIn("camera_mount", levels(upload_checks(ready(capture=cap(same), **turned))))
        old = {"mount_yaw_deg": 0, "mask_px": [[150, 110, 470, 1200]]}
        c = upload_checks(ready(capture=cap(old), **turned))
        self.assertEqual(levels(c)["camera_mount"], "block")
        self.assertIn("/etc/surveycam.yaml", next(x.detail for x in c if x.id == "camera_mount"))
        self.assertNotIn("camera_mount", levels(upload_checks(ready(capture=cap(None), **turned))))  # older service
        # a survey planned before the camera was turned
        self.assertEqual(levels(upload_checks(ready(plan_camera="zedx-2.2mm", **turned)))["plan"], "block")
        self.assertEqual(levels(upload_checks(ready(plan_camera="zedx-2.2mm-turned", **turned)))["plan"], "ok")
        self.assertEqual(levels(upload_checks(ready(plan_camera=None, **turned)))["plan"], "ok")   # plans before 16 Nov

    def test_resume_hazard(self):
        ctx = ready(mission_state=2, mission_seq=25)
        self.assertTrue(resume_hazard(ctx))
        self.assertEqual(levels(upload_checks(ctx))["resume"], "warn")
        self.assertFalse(resume_hazard(ready(mission_state=5, mission_seq=25)))   # completed: restarts at 1
        self.assertFalse(resume_hazard(ready(mission_state=2, mission_seq=0)))    # fresh boot


class PromptTest(unittest.TestCase):
    def test_sequence_of_a_sortie(self):
        self.assertEqual(next_action(ready(link_ok=False)).level, "critical")
        self.assertEqual(next_action(ready(has_boundary=False)).step, "field")
        p = next_action(ready())
        self.assertEqual((p.level, p.title), ("action", "Upload sortie 1/3"))
        p = next_action(ready(current=sortie(), fc_matches=True))
        self.assertEqual(p.title, "Sortie 1/3 uploaded")
        self.assertIn("pre_F01", p.detail)
        self.assertIn("Loiter", p.detail)
        p = next_action(ready(current=sortie(), fc_matches=True, armed=True, mode="LOITER"))
        self.assertEqual(p.title, "Switch to AUTO to start sortie 1")
        nopanel = {"reachable": True, "camera_ok": True, "free_gb": 400, "recording": True, "flight": "F01",
                   "flight_pre_panel": False}
        p = next_action(ready(current=sortie("flying", flights=1), fc_matches=True, armed=True, mode="LOITER",
                              capture=nopanel))
        self.assertEqual((p.level, p.title), ("warning", "No pre-flight panel shot (F01)"))
        p = next_action(ready(current=sortie("flying", flights=1), fc_matches=True, armed=True, mode="AUTO",
                              flying_label="Pass 2 of 4"))
        self.assertEqual((p.level, p.detail), ("info", "Pass 2 of 4"))
        p = next_action(ready(current=sortie("flying", flights=1), fc_matches=True, armed=True, mode="LOITER",
                              flight_progressed=True))
        self.assertEqual(p.level, "warning")
        landed = sortie("landed", flights=1)
        cap = {"reachable": True, "camera_ok": True, "free_gb": 400, "next_panel_tag": "post_F01"}
        p = next_action(ready(current=landed, capture=cap, next=NextSortie(2, 3, 4, 600, 840)))
        self.assertEqual(p.title, "Take the post-flight panel shot (post_F01)")
        cap["next_panel_tag"] = "pre_F02"
        p = next_action(ready(current=landed, capture=cap, next=NextSortie(2, 3, 4, 600, 840)))
        self.assertEqual(p.title, "Swap the battery, then upload sortie 2/3")
        p = next_action(ready(current=landed, capture=cap, next=NextSortie(2, 3, 4, 600, 840), pack_swapped=True))
        self.assertEqual(p.title, "Upload sortie 2/3")

    def test_unverified_mission_when_armed(self):
        p = next_action(ready(current=sortie(), fc_matches=False, armed=True, mode="AUTO"))
        self.assertEqual(p.level, "critical")
        p = next_action(ready(current=None, armed=True, mode="AUTO"))
        self.assertEqual(p.level, "critical")

    def test_reboot_needed_before_arming(self):
        p = next_action(ready(current=sortie(), fc_matches=True, mission_state=2, mission_seq=17))
        self.assertEqual((p.level, p.title), ("critical", "Reboot the Pixhawk before arming"))

    def test_low_pack_and_unknown_pack(self):
        self.assertEqual(next_action(ready(rest_pct=25)).title, "Swap the pack (about 25 %)")
        self.assertEqual(next_action(ready(rest_v=None)).title, "Measuring the pack")

    def test_done(self):
        self.assertEqual(next_action(ready(passes_done=12)).level, "good")

    def test_mission_changed_and_checking(self):
        self.assertEqual(next_action(ready(current=sortie(), fc_matches=False)).title, "The autopilot's mission has changed")
        self.assertEqual(next_action(ready(current=sortie(), fc_matches=None)).title, "Checking the autopilot's mission")


if __name__ == "__main__":
    unittest.main()
