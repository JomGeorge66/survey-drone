"""The dashboard's active survey names the session folder.

Before this, a session was (today, field matched by GPS within 400 m). A second survey flown the
same day at the same place (SITL always is; neighbouring paddies often are) went into the first
survey's folder with continuing flight numbers (10 Nov: "Field B" landed in the Field A folder
2026-11-10_FLD-001 as F05-F08). Runs without SITL: the MAVLink state is set by hand.
"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.camera import Frame  # noqa: E402
from surveycam.service import Service  # noqa: E402

IMG = np.zeros((12, 16, 3), np.uint8)     # the service reads a photo's brightness and size
HOME = (16.802, 81.524)
# two neighbouring paddies, home on the bund between them (~60 m from each)
FIELD_A = [[16.8025, 81.5236], [16.8031, 81.5236], [16.8031, 81.5244], [16.8025, 81.5244]]
FIELD_B = [[16.8009, 81.5236], [16.8015, 81.5236], [16.8015, 81.5244], [16.8009, 81.5244]]


class SurveySessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.svc = self.make_service()

    def make_service(self):
        cfg = config.load(None)
        cfg.update(data_root=self.tmp.name, http={"enabled": False})
        cfg["camera"]["type"] = "fake"
        cfg["battery"]["cells"] = 3
        cfg["clock"]["set_from_gps"] = False
        svc = Service(cfg)
        svc.cam.ok = True
        svc.said = []
        svc.say = lambda text, *a: svc.said.append(text)
        svc.mav.request_mission = lambda cb: None
        svc.writer.submit = self.write_now
        st = svc.mav.state
        st.connected, st.gps_fix, st.lat, st.lon = True, 3, *HOME
        return svc

    def tearDown(self):
        for th in threading.enumerate():          # report writers started after each landing
            if th is not threading.current_thread() and th.daemon and th.name != "writer":
                th.join(timeout=10)
        self.tmp.cleanup()

    @staticmethod
    def write_now(job):
        p = Path(job["left_path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"tif")
        job["done"](job)

    def tick(self, t=1000):
        st = self.svc.mav.state
        st.batt_v, st.batt_a, st.batt_v_t = 12.4, 0.2, t   # same clock as the patched monotonic
        with unittest.mock.patch("time.monotonic", return_value=t):
            self.svc.tick()

    def fly(self, images=3):
        st, svc = self.svc.mav.state, self.svc
        st.armed, st.mode, st.rel_alt = True, "AUTO", 30.0
        self.tick(1010)
        for i in range(images):
            svc._on_frame(Frame(time.monotonic(), time.time(), IMG), "survey", time.monotonic(), i + 1)
        st.armed, st.mode, st.rel_alt = False, "LOITER", 0.0
        self.tick(1020)

    def panel(self):
        self.svc._on_frame(Frame(time.monotonic(), time.time(), IMG), "panel", time.monotonic(), 0)

    def sessions(self):
        return sorted(d.name for d in self.root.iterdir() if d.is_dir())

    def session_json(self, name):
        return json.loads((self.root / name / "session.json").read_text())

    def test_two_surveys_same_day_same_place_get_separate_folders(self):
        self.tick()
        self.svc.set_survey({"id": "A", "name": "Field A", "boundary": FIELD_A})
        self.panel()
        self.fly()
        self.panel()                                   # post_F01
        self.svc.set_survey({"id": "B", "name": "Field B", "boundary": FIELD_B})
        self.panel()                                   # pre_F01 of the new survey
        self.fly()
        a, b = self.sessions()
        self.assertTrue(a.endswith("_FLD-001") and b.endswith("_FLD-002"), (a, b))
        ja, jb = self.session_json(a), self.session_json(b)
        self.assertEqual((ja["survey_id"], ja["survey_name"], ja["field_name"]), ("A", "Field A", "Field A"))
        self.assertEqual((jb["survey_id"], jb["survey_name"]), ("B", "Field B"))
        self.assertEqual([f["n"] for f in ja["flights"]], [1])
        self.assertEqual([f["n"] for f in jb["flights"]], [1])          # numbering restarts
        self.assertEqual([c["file"] for c in ja["calibration"]], ["pre_F01_01.tif", "post_F01_01.tif"])
        self.assertEqual([c["file"] for c in jb["calibration"]], ["pre_F01_01.tif"])
        self.assertEqual(len(list((self.root / b / "F01" / "images").iterdir())), 3)
        self.assertTrue(any("photos now go to" in s and b in s for s in self.svc.said))
        self.assertEqual(self.svc.status()["survey_id"], "B")

    def test_new_survey_with_same_boundary_keeps_the_field(self):
        self.svc.set_survey({"id": "A", "name": "Field A", "boundary": FIELD_A})
        self.fly()
        self.panel()
        self.svc.set_survey({"id": "A2", "name": "Field A (reflight)", "boundary": FIELD_A})
        self.fly()
        a, a2 = self.sessions()
        self.assertTrue(a2 == a + "_2", (a, a2))
        fields = json.loads((self.root / "fields.json").read_text())["fields"]
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]["surveys"], ["A", "A2"])

    def test_switch_waits_for_the_post_flight_panel(self):
        self.svc.set_survey({"id": "A", "name": "A", "boundary": FIELD_A})
        self.fly()
        self.svc.set_survey({"id": "B", "name": "B", "boundary": FIELD_B})
        st = self.svc.status()
        self.assertEqual((st["survey_id"], st["survey_set"], st["next_panel_tag"]), ("A", "B", "post_F01"))
        self.panel()                                   # the post panel stays with survey A's flight
        st = self.svc.status()
        self.assertEqual((st["survey_id"], st["next_panel_tag"]), ("B", "pre_F01"))
        a, b = self.sessions()
        self.assertEqual([c["file"] for c in self.session_json(a)["calibration"]], ["post_F01_01.tif"])

    def test_arming_switches_even_without_the_post_panel(self):
        self.svc.set_survey({"id": "A", "name": "A", "boundary": FIELD_A})
        self.fly()
        self.svc.set_survey({"id": "B", "name": "B", "boundary": FIELD_B})
        self.fly()
        a, b = self.sessions()
        self.assertEqual(self.session_json(b)["survey_id"], "B")
        self.assertEqual(len(self.session_json(b)["flights"]), 1)

    def test_far_from_the_survey_uses_gps_as_before(self):
        far = [[p[0] + 0.05, p[1]] for p in FIELD_A]      # ~5.5 km north
        self.svc.set_survey({"id": "X", "name": "Elsewhere", "boundary": far})
        self.fly()
        (s,) = self.sessions()
        self.assertIsNone(self.session_json(s)["survey_id"])
        self.assertEqual(self.svc.status()["survey_set"], "X")

    def test_unflown_session_is_removed_on_switch(self):
        self.tick()                                    # GPS session made at the first fix
        self.assertEqual(len(self.sessions()), 1)
        self.svc.set_survey({"id": "A", "name": "A", "boundary": FIELD_A})
        self.svc.set_survey({"id": "B", "name": "B", "boundary": FIELD_B})
        (s,) = self.sessions()                         # only B; the empty GPS and A folders are gone
        self.assertEqual(self.session_json(s)["survey_id"], "B")
        fields = json.loads((self.root / "fields.json").read_text())["fields"]
        self.assertEqual(sum(len(f["sessions"]) for f in fields), 1)

    def test_survey_survives_a_restart_and_resumes_its_folder(self):
        self.svc.set_survey({"id": "A", "name": "A", "boundary": FIELD_A})
        self.fly()
        self.svc = self.make_service()                 # Jetson reboot (same day)
        self.tick()
        self.fly()
        (s,) = self.sessions()
        self.assertEqual([f["n"] for f in self.session_json(s)["flights"]], [1, 2])

    def test_rename_updates_the_session(self):
        self.svc.set_survey({"id": "A", "name": "Santosh", "boundary": FIELD_A})
        self.svc.set_survey({"id": "A", "name": "Field A", "boundary": FIELD_A})
        self.fly()
        (s,) = self.sessions()
        j = self.session_json(s)
        self.assertEqual((j["survey_name"], j["field_name"]), ("Field A", "Field A"))

    def test_bad_survey_is_refused(self):
        with self.assertRaises(ValueError):
            self.svc.set_survey({"name": "no id"})
        with self.assertRaises(ValueError):
            self.svc.set_survey({"id": "A", "boundary": [[1, 2, 3]]})


if __name__ == "__main__":
    unittest.main()
