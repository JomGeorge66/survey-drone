"""The Phase 4 drill against devsim, through the real UDP link, controller and HTTP API.

One field, several sorties with battery swaps (reboots), one sortie cut short by the pilot (RTL) and
not followed by a reboot, so the autopilot would resume the next mission mid-way; the dashboard must
catch that before arming. devsim runs 12x faster than real time; the whole drill takes about a minute
and a half. The same drill against ArduPilot SITL is still required (docs/phases/4-dashboard-sitl.md).
"""
import socket
import tempfile
import threading
import time
import unittest

import helpers  # noqa: F401
from helpers import HOME, rectangle

from fastapi.testclient import TestClient

from devsim.vehicle import SimVehicle
from surveydash import config
from surveydash.api import create_app
from surveydash.capture import CaptureClient
from surveydash.controller import Controller
from surveydash.link import VehicleLink
from surveydash.store import JobStore


def free_port(kind):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class DrillTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        port, cport = free_port(socket.SOCK_STREAM), free_port(socket.SOCK_STREAM)
        cfg = config.load(None)
        cfg["data_dir"] = self.tmp.name
        cfg["mavlink"]["connection"] = f"tcp:127.0.0.1:{port}"
        cfg["capture"]["url"] = f"http://127.0.0.1:{cport}"
        cfg["battery"]["cells"] = 3
        cfg["energy"].update(full_pack_minutes=6, flight_log=None)     # 4.2 usable min per full pack
        # the sim's pack lasts longer than the dashboard assumes, as a measured model should be conservative
        self.sim = SimVehicle(f"tcpin:127.0.0.1:{port}", (HOME[0], HOME[1], 10.0), pack_minutes=9, cells=3,
                              speedup=15, capture_port=cport)
        threading.Thread(target=self.sim.run, daemon=True).start()
        time.sleep(0.3)   # let devsim start listening before the dashboard connects
        self.ctrl = Controller(cfg, VehicleLink(cfg["mavlink"]), CaptureClient(cfg["capture"]["url"], period_s=0.5),
                               JobStore(self.tmp.name))

    def tearDown(self):
        self.sim.stop()
        self.tmp.cleanup()

    def wait(self, c, cond, timeout, what):
        end = time.time() + timeout
        while time.time() < end:
            hello = c.get("/api/state").json()
            if cond(hello):
                return hello
            time.sleep(0.2)
        st = c.get("/api/state").json()["state"]
        self.fail(f"timed out waiting for {what}; prompt: {st['prompt']}; checks: "
                  f"{[c['label'] for c in st['checks'] if c['level'] != 'ok']}")

    def swap(self, c):
        """Battery swap: the Pixhawk reboots; wait until the dashboard has seen it and re-measured the pack."""
        before = sum("rebooted" in e["text"] for e in c.get("/api/state").json()["log"])
        self.sim.reboot(new_pack=True)
        self.wait(c, lambda h: sum("rebooted" in e["text"] for e in h["log"]) > before
                  and h["state"]["vehicle"]["connected"] and h["state"]["battery"]["rest_v"] is not None,
                  20, "the reboot and a new pack reading")

    def fly(self, c, n, interrupt=False):
        sim = self.sim
        sim.panel_shot()
        sim.set_mode("LOITER")
        self.assertTrue(sim.arm())
        time.sleep(0.5)
        sim.set_mode("AUTO")
        if interrupt:   # the pilot ends the sortie 40 m into its first pass
            first = c.get("/api/state").json()["job"]["sorties"][-1]["work"][0]
            target = first["from_m"] + 40.0
            self.wait(c, lambda h: h["state"]["progress"]["done_to"].get(str(first["pass_id"]), 0) >= target, 60,
                      "the drone to get into the pass")
            sim.set_mode("RTL")
        self.wait(c, lambda h: not h["state"]["vehicle"]["armed"]
                  and h["job"]["sorties"][-1]["status"] == "landed", 120, f"sortie {n} to land")
        sim.panel_shot()

    def test_full_field_with_swaps_and_an_interrupted_sortie(self):
        sim = self.sim
        with TestClient(create_app(self.ctrl)) as c:
            r = c.post("/api/jobs", json={"name": "drill", "boundary": rectangle(w=160, h=90)})
            self.assertEqual(r.status_code, 200, r.text)
            hello = self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Upload sortie 1"), 30,
                              "the first upload prompt")
            passes = len(hello["job"]["plan"]["passes"])
            seen_hazard = False
            for n in range(1, 9):
                if hello["state"]["prompt"]["level"] == "good":
                    break
                hello = self.wait(c, lambda h: "upload sortie" in h["state"]["prompt"]["title"].lower(), 30,
                                  f"upload prompt for sortie {n}")
                r = c.post("/api/job/upload", json={"expected_n": n})
                self.assertEqual(r.status_code, 200, r.text)
                self.assertTrue(r.json()["verified"])
                if n == 3:
                    # sortie 2 was stopped mid-mission and the Pixhawk was not rebooted
                    self.wait(c, lambda h: h["state"]["prompt"]["title"] == "Reboot the Pixhawk before arming", 10,
                              "the reboot warning")
                    seen_hazard = True
                    self.swap(c)
                self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith(f"Sortie {n}/"), 30,
                          f"sortie {n} ready to arm")
                self.fly(c, n, interrupt=(n == 2))
                if n != 2:
                    self.swap(c)
                hello = c.get("/api/state").json()
            job = hello["job"]
            done = hello["state"]["progress"]["done_to"]
            covered = sum(1 for p in job["plan"]["passes"] if done.get(str(p["id"]), 0) >= p["length_m"] - 1.0)
            self.assertEqual(covered, passes, f"coverage: {done}")
            self.assertEqual(hello["state"]["prompt"]["level"], "good")
            self.assertTrue(seen_hazard)
            sorties = job["sorties"]
            self.assertGreaterEqual(len(sorties), 4)
            self.assertTrue(all(s["verified"] and s["status"] == "landed" for s in sorties))
            self.assertEqual(sorties[1]["result"], "partial")
            self.assertGreater(sorties[2]["work"][0]["from_m"], 0, "sortie 3 resumes mid-pass")
            self.assertGreater(sum(s["images"] for s in sorties), 0)

    def test_arm_and_disarm_without_auto_keeps_the_sortie(self):
        """Arm, notice the missing panel shot, disarm, shoot it, arm again: still sortie 1."""
        sim = self.sim
        with TestClient(create_app(self.ctrl)) as c:
            c.post("/api/jobs", json={"name": "ground arm", "boundary": rectangle(w=120, h=60)})
            self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Upload sortie 1"), 30, "ready")
            self.assertEqual(c.post("/api/job/upload", json={"expected_n": 1}).status_code, 200)
            self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Sortie 1/"), 30, "sortie 1 ready")
            sim.set_mode("LOITER")
            self.assertTrue(sim.arm())                  # no pre-flight panel shot
            h = self.wait(c, lambda h: h["state"]["alerts"], 10, "the missing-panel pop-up")
            self.assertTrue(h["state"]["alerts"][0]["id"].startswith("nopanel-"))
            self.assertTrue(h["state"]["prompt"]["title"].startswith("No pre-flight panel shot"))
            self.assertTrue(sim.disarm())
            h = self.wait(c, lambda h: not h["state"]["vehicle"]["armed"]
                          and h["state"]["prompt"]["title"].startswith("Sortie 1/"), 10, "sortie 1 ready again")
            s1 = h["job"]["sorties"]
            self.assertEqual(len(s1), 1)
            self.assertEqual((s1[0]["status"], s1[0]["flights"]), ("uploaded", 0))
            self.assertEqual(h["state"]["alerts"], [])
            self.assertTrue(any("not flown" in e["text"] for e in h["log"]))
            self.assertEqual(h["state"]["capture"]["next_panel_tag"], "pre_F01")
            self.fly(c, 1)                              # takes the panel shot, then flies
            h = c.get("/api/state").json()
            s1 = h["job"]["sorties"]
            self.assertEqual((len(s1), s1[0]["flights"], s1[0]["status"]), (1, 1, "landed"))
            self.assertGreater(s1[0]["images"], 0)

    def test_each_survey_is_sent_to_the_capture_service(self):
        """A second survey the same day, from the same spot, gets its own capture session: the
        dashboard tells the capture service which survey is active (10 Nov: "Field B" photos
        went into the "Field A" folder because the capture service only knew the GPS position)."""
        sim = self.sim
        with TestClient(create_app(self.ctrl)) as c:
            a = c.post("/api/jobs", json={"name": "Field A", "boundary": rectangle(w=120, h=60)}).json()
            h = self.wait(c, lambda h: h["state"]["capture"].get("survey_set") == a["id"], 10, "survey A at capture")
            self.assertNotIn("capture_survey", [x["id"] for x in h["state"]["checks"]])
            self.assertEqual((sim.capture_survey["name"], len(sim.capture_survey["boundary"])), ("Field A", 4))
            posts = sim.capture_survey_posts
            time.sleep(1.5)                             # nothing changed: not sent again
            self.assertEqual(sim.capture_survey_posts, posts)
            c.put("/api/job/name", json={"name": "Field A East"})
            self.wait(c, lambda h: sim.capture_survey["name"] == "Field A East", 10, "the rename at capture")

            sim.set_mode("LOITER")
            self.assertTrue(sim.arm())
            self.wait(c, lambda h: h["state"]["vehicle"]["armed"], 10, "armed")
            r = c.post("/api/jobs", json={"name": "Field B"})
            self.assertEqual(r.status_code, 409, "a new survey while armed would split a flight")
            self.assertTrue(sim.disarm())
            self.wait(c, lambda h: not h["state"]["vehicle"]["armed"], 10, "disarmed")

            b = c.post("/api/jobs", json={"name": "Field B"}).json()
            time.sleep(1.5)                             # no boundary yet: capture keeps survey A
            self.assertEqual(sim.capture_survey["id"], a["id"])
            c.put("/api/job/boundary", json={"boundary": rectangle(w=100, h=50)})
            self.wait(c, lambda h: h["state"]["capture"].get("survey_set") == b["id"], 10, "survey B at capture")
            self.assertEqual(sim.capture_survey["name"], "Field B")

    def test_no_photos_pops_up_and_blocks(self):
        """The autopilot never triggers the camera (CAM1_TYPE=0): flagged in flight, at landing, and
        as a blocking check before the next upload."""
        sim = self.sim
        with TestClient(create_app(self.ctrl)) as c:
            c.post("/api/jobs", json={"name": "no photos", "boundary": rectangle(w=120, h=60)})
            self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Upload sortie 1"), 30, "ready")
            self.assertEqual(c.post("/api/job/upload", json={"expected_n": 1}).status_code, 200)
            self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Sortie 1/"), 30, "sortie 1 ready")
            sim.camera_works = False
            sim.panel_shot()
            sim.set_mode("LOITER")
            self.assertTrue(sim.arm())
            time.sleep(0.5)
            sim.set_mode("AUTO")
            self.wait(c, lambda h: any(a["id"].startswith("noimg-") for a in h["state"]["alerts"]), 60,
                      "the no-photos pop-up in flight")
            h = self.wait(c, lambda h: not h["state"]["vehicle"]["armed"]
                          and h["job"]["sorties"][-1]["status"] == "landed", 120, "sortie 1 to land")
            self.assertEqual([a["id"] for a in h["state"]["alerts"]], ["zero-1-1"])
            self.assertTrue(any(e["level"] == "critical" and e["text"].startswith("Sortie 1 landed")
                                for e in h["log"]))
            sim.panel_shot()
            self.swap(c)
            h = self.wait(c, lambda h: "cam_trigger" in [ch["id"] for ch in h["state"]["checks"]], 10, "the check")
            self.assertEqual({ch["id"]: ch["level"] for ch in h["state"]["checks"]}["cam_trigger"], "block")
            self.assertEqual(c.post("/api/job/upload", json={}).status_code, 409)

    def test_upload_refused_while_armed(self):
        with TestClient(create_app(self.ctrl)) as c:
            c.post("/api/jobs", json={"name": "armed", "boundary": rectangle(w=120, h=60)})
            self.wait(c, lambda h: h["state"]["prompt"]["title"].startswith("Upload sortie 1"), 30, "ready")
            self.sim.set_mode("LOITER")
            self.sim.arm()
            self.wait(c, lambda h: h["state"]["vehicle"]["armed"], 10, "armed")
            r = c.post("/api/job/upload", json={})
            self.assertEqual(r.status_code, 409)
            self.assertIn("armed", [ch["id"] for ch in r.json()["checks"] if ch["level"] == "block"])
            self.assertEqual(c.get("/api/state").json()["state"]["prompt"]["level"], "critical")


if __name__ == "__main__":
    unittest.main()
