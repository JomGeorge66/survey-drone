"""Arming on the ground without flying is not a flight, and wrong autopilot camera parameters are
reported. Runs without SITL: the MAVLink state is set by hand."""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.service import Service  # noqa: E402


class FlightChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = config.load(None)
        cfg.update(data_root=self.tmp.name, http={"enabled": False})
        cfg["camera"]["type"] = "fake"
        cfg["battery"]["cells"] = 3
        cfg["clock"]["set_from_gps"] = False
        self.svc = Service(cfg)
        self.svc.cam.ok = True
        self.said = []
        self.svc.say = lambda text, *a: self.said.append(text)
        self.svc.mav.request_mission = lambda cb: None
        self.svc._finalize_flight = lambda f: None          # no report thread racing the cleanup
        st = self.svc.mav.state
        st.connected, st.gps_fix, st.lat, st.lon = True, 3, 16.802, 81.524
        st.mode = "LOITER"

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, t):
        st = self.svc.mav.state
        st.batt_v, st.batt_a, st.batt_v_t = 12.4, 0.2, t   # same clock as the patched monotonic
        with unittest.mock.patch("time.monotonic", return_value=t):
            self.svc.tick()

    def arm_disarm(self, t, mode="LOITER", alt=0.0):
        st = self.svc.mav.state
        st.armed, st.mode, st.rel_alt = True, mode, alt
        self.tick(t)
        self.tick(t + 1)
        st.armed, st.mode, st.rel_alt = False, "LOITER", 0.0
        self.tick(t + 2)

    def test_arm_disarm_on_the_ground_is_not_a_flight(self):
        sess = self.svc.sessions
        self.tick(1000)
        self.assertEqual(sess.calibration_tag(), "pre_F01")
        self.arm_disarm(1010)
        self.assertEqual(sess.data["flights"], [])
        self.assertEqual(sess.calibration_tag(), "pre_F01")      # not post_F01
        self.assertFalse((sess.dir / "F01").exists())
        self.assertTrue(any("not used" in s for s in self.said))
        self.arm_disarm(1020, mode="AUTO", alt=30.0)                # a real flight is still F01
        self.assertEqual([f["n"] for f in sess.data["flights"]], [1])
        self.assertEqual(sess.calibration_tag(), "post_F01")

    def test_ground_arm_after_a_swap_keeps_the_swap(self):
        sess = self.svc.sessions
        self.tick(1000)
        self.arm_disarm(1010, mode="AUTO", alt=30.0)
        sess.state["swap_since_disarm"] = True                     # e.g. the Pixhawk rebooted
        self.assertEqual(sess.calibration_tag(), "pre_F02")
        self.arm_disarm(1020)
        self.assertEqual(sess.calibration_tag(), "pre_F02")
        self.assertEqual(len(sess.data["flights"]), 1)

    def test_climb_without_auto_is_a_flight(self):
        self.tick(1000)
        self.arm_disarm(1010, mode="LOITER", alt=5.0)
        self.assertEqual(len(self.svc.sessions.data["flights"]), 1)

    def test_camera_parameters_reported_once_per_boot(self):
        mav = self.svc.mav
        self.assertEqual(mav.watch_params[:2], ["CAM1_TYPE", "RC8_OPTION"])   # + battery params (test_fc_charge)
        self.tick(1000)
        self.assertFalse(any("CAM1_TYPE" in s for s in self.said))   # nothing known yet
        mav.state.params.update(CAM1_TYPE=0.0, RC8_OPTION=0.0)
        self.tick(1001)
        self.tick(1002)
        self.assertEqual(sum("CAM1_TYPE=0" in s for s in self.said), 1)
        self.assertEqual(sum("RC8_OPTION=0" in s for s in self.said), 1)
        self.assertEqual(self.svc.status()["fc_camera"], {"cam1_type": 0, "panel_rc": 8, "panel_rc_option": 0})
        mav._boot_time(100_000)
        mav._boot_time(1_000)                                        # reboot: parameters are read again
        self.assertEqual(mav.state.params, {})
        mav.state.params.update(CAM1_TYPE=5.0, RC8_OPTION=9.0)
        self.tick(1003)
        self.tick(1004)
        self.assertEqual(sum("CAM1_TYPE" in s for s in self.said), 1)

    def test_status_reports_missing_pre_panel(self):
        st = self.svc.mav.state
        self.tick(1000)
        st.armed = True
        self.tick(1001)
        self.assertIs(self.svc.status()["flight_pre_panel"], False)
        self.assertTrue(any("NO pre-flight panel" in s for s in self.said))


if __name__ == "__main__":
    unittest.main()
