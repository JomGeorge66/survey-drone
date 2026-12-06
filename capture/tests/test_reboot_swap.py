"""A Pixhawk reboot while disarmed counts as a battery swap.

With the Jetson powered separately (bench, SITL, later swap power) only the Pixhawk reboots on a
swap, so the Jetson's boot_id does not change. The service must still tag the next panel pre_F(n+1)
and repeat CAM READY and the battery check. Runs without SITL: the MAVLink state is set by hand.
"""
import os
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.service import Service  # noqa: E402


class RebootSwapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = config.load(None)
        cfg.update(data_root=self.tmp.name, http={"enabled": False})
        cfg["camera"]["type"] = "fake"
        cfg["battery"]["cells"] = 3
        cfg["clock"]["set_from_gps"] = False
        self.svc = Service(cfg)
        self.svc.cam.ok = True                 # camera thread not started; pretend it is up
        self.said = []
        self.svc.say = lambda text, *a: self.said.append(text)
        self.svc.mav.request_mission = lambda cb: None   # no link in this test
        st = self.svc.mav.state
        st.connected, st.gps_fix, st.lat, st.lon = True, 3, 16.802, 81.524
        self.boot_ms = 100_000

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, t, fresh_voltage=True):
        st = self.svc.mav.state
        if fresh_voltage:
            st.batt_v, st.batt_a, st.batt_v_t = 12.4, 0.2, t   # same clock as the patched monotonic
        with unittest.mock.patch("time.monotonic", return_value=t):
            self.svc.tick()

    def fly_one(self, post_panel):
        st, svc = self.svc.mav.state, self.svc
        st.armed, st.mode, st.rel_alt = True, "AUTO", 30.0
        self.tick(1010)
        st.armed, st.mode, st.rel_alt = False, "LOITER", 0.0
        self.tick(1020)
        if post_panel:
            svc.sessions.data["flights"][-1]["post_panel"] = True

    def reboot(self):
        mav = self.svc.mav
        self.assertFalse(mav._boot_time(self.boot_ms))
        self.assertTrue(mav._boot_time(1_500))          # time_boot_ms went backwards
        self.assertFalse(mav._boot_time(2_500))         # counted once

    def test_boot_time_forward_and_jitter_is_not_a_reboot(self):
        mav = self.svc.mav
        for ms in (0, 1_000, 5_000, 4_000, 60_000):      # small step back = out-of-order packet
            self.assertFalse(mav._boot_time(ms))
        self.assertEqual(mav.reboots, 0)

    def test_disarmed_reboot_is_a_swap(self):
        for t in (1000, 1004, 1006):
            self.tick(t)
        self.assertEqual(sum("CAM READY" in s for s in self.said), 1)
        self.assertEqual(sum("batt" in s for s in self.said), 1)
        self.fly_one(post_panel=False)
        # the post panel was missed; without a reboot the next shot is still the post panel
        self.assertEqual(self.svc.sessions.calibration_tag(), "post_F01")

        self.reboot()
        self.tick(1030, fresh_voltage=False)
        self.assertEqual(self.svc.sessions.calibration_tag(), "pre_F02")
        self.assertTrue(self.svc.sessions.state["swap_since_disarm"])
        self.assertIsNone(self.svc.rest_v)            # the old pack's voltage is not reused
        # CAM READY and the battery line come back after the same settle delays as at power-up
        self.tick(1032)
        self.assertEqual(sum("CAM READY" in s for s in self.said), 1)
        self.tick(1034)
        self.tick(1036)
        self.assertEqual(sum("CAM READY" in s for s in self.said), 2)
        self.assertEqual(sum("batt" in s and "rest" in s for s in self.said), 2)
        events = [e[1] for e in self.svc.sessions.data["events"]]
        self.assertTrue(any("battery swap" in e for e in events))

        # the next flight clears the swap, so its own post panel is tagged post_F02
        self.fly_one(post_panel=False)
        self.assertEqual(self.svc.sessions.calibration_tag(), "post_F02")

    def test_reboot_in_flight_is_not_a_swap(self):
        self.tick(1000)
        st = self.svc.mav.state
        st.armed = True
        self.tick(1010)
        self.reboot()
        self.tick(1012)
        self.assertFalse(self.svc.sessions.state.get("swap_since_disarm"))
        events = [e[1] for e in self.svc.sessions.data["events"]]
        self.assertTrue(any("rebooted in flight" in e for e in events))


if __name__ == "__main__":
    unittest.main()
