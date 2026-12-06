"""After a swap, a partly used pack: the capture service tells the Pixhawk its real charge.

Without swap power the Pixhawk reboots at every swap and assumes a full pack, so its mAh failsafes
would fire far too late on a partly used one. Runs without SITL: the MAVLink state is set by hand.
"""
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.service import Service  # noqa: E402

FULL_V = 25.1      # 6S Li-ion, ~4.18 V/cell
HALF_V = 22.2      # ~3.70 V/cell


class FcChargeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        cfg = config.load(None)
        cfg.update(data_root=self.tmp.name, http={"enabled": False})
        cfg["camera"]["type"] = "fake"
        cfg["battery"].update(cells=6, chemistry="liion")
        cfg["clock"]["set_from_gps"] = False
        self.svc = Service(cfg)
        self.svc.cam.ok = True
        self.said = []
        self.svc.say = lambda text, *a: self.said.append(text)
        self.svc.mav.request_mission = lambda cb: None
        self.resets = []
        mav = self.svc.mav
        real_reset = mav.battery_reset

        def record(pct):
            self.resets.append(pct)
            mav.m = None                     # no link: _cmd becomes a no-op
            return real_reset(pct)
        mav.battery_reset = record
        st = mav.state
        st.connected, st.gps_fix, st.lat, st.lon = True, 3, 16.802, 81.524
        st.params.update(CAM1_TYPE=5, RC8_OPTION=9, BATT_MONITOR=4, BATT_CAPACITY=16000, BATT_OPTIONS=0)
        self.volts, self.mah = HALF_V, 150.0

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, t):
        st = self.svc.mav.state
        st.batt_v, st.batt_a, st.batt_v_t = self.volts, 0.9, t
        st.batt_mah, st.batt_mah_t = self.mah, t
        with unittest.mock.patch("time.monotonic", return_value=t):
            self.svc.tick()

    def run_to(self, t_end, t0=1000):
        for t in range(t0, t_end + 1, 1):
            self.tick(t)

    def ack(self, t, result=0):
        st = self.svc.mav.state
        st.batt_reset_result, st.batt_reset_t = result, t

    def events(self):
        return [e[1] for e in self.svc.sessions.data["events"]] if self.svc.sessions.data else []

    def test_full_pack_is_left_alone(self):
        self.volts = FULL_V
        self.run_to(1020)
        self.assertEqual(self.resets, [])

    def test_partial_pack_sets_the_fc_charge_once(self):
        self.run_to(1010)
        pct = self.svc._rest_pct(HALF_V)
        self.assertTrue(20 < pct < 80, pct)
        self.assertEqual(self.resets, [pct])
        self.ack(1010.5)
        self.run_to(1030, 1011)
        self.assertEqual(self.resets, [pct])                 # once per autopilot boot
        self.assertTrue(any(f"FC battery set to {pct}%" in s for s in self.said))
        self.assertTrue(all(len(s) <= 50 for s in self.said))

    def test_waits_for_settle_and_parameters(self):
        self.run_to(1006)                                     # < 8 s after connecting
        self.assertEqual(self.resets, [])
        self.svc.mav.state.params.pop("BATT_CAPACITY")
        self.run_to(1015, 1007)
        self.assertEqual(self.resets, [])                     # capacity not known yet
        self.svc.mav.state.params["BATT_CAPACITY"] = 16000
        self.tick(1016)
        self.assertEqual(len(self.resets), 1)

    def test_never_raises_the_fc_charge(self):
        # capture service restarted after a flight: the Pixhawk has already counted 9000 mAh
        # (44 % left) and the resting voltage says a little more: leave the Pixhawk's lower figure
        self.mah = 9000.0
        self.volts = HALF_V                                   # ~49 %
        self.run_to(1020)
        self.assertEqual(self.resets, [])
        # ... but if the voltage says clearly less (34 % vs 44 %), lower it
        self.svc.flags.discard("fcset")
        self.volts = 21.6                                     # ~3.60 V/cell
        self.run_to(1030, 1021)
        self.assertEqual(self.resets[:1], [self.svc._rest_pct(21.6)])

    def test_dronecan_without_ignore_soc_warns_instead(self):
        self.svc.mav.state.params.update(BATT_MONITOR=8, BATT_OPTIONS=0)
        self.run_to(1020)
        self.assertEqual(self.resets, [])
        self.assertTrue(any("BATT_OPTIONS=1" in s for s in self.said))
        self.assertTrue(any("BATT_OPTIONS=1" in e for e in self.events()))

    def test_dronecan_with_ignore_soc_is_reset(self):
        self.svc.mav.state.params.update(BATT_MONITOR=8, BATT_OPTIONS=1)
        self.run_to(1010)
        self.assertEqual(len(self.resets), 1)

    def test_refused_reset_warns(self):
        self.run_to(1010)
        self.ack(1010.5, result=4)                            # MAV_RESULT_FAILED
        self.tick(1011)
        self.assertTrue(any("RTL LATE" in s for s in self.said))
        self.run_to(1030, 1012)
        self.assertEqual(len(self.resets), 1)

    def test_no_answer_retries_then_warns(self):
        self.run_to(1040)
        self.assertEqual(len(self.resets), 3)
        self.assertTrue(any("no answer" in s for s in self.said))

    def test_never_while_armed(self):
        self.svc.mav.state.armed = True
        self.run_to(1020)
        self.assertEqual(self.resets, [])

    def test_runs_again_after_a_swap_reboot_and_ignores_the_old_mah(self):
        self.volts = FULL_V
        self.run_to(1010)
        self.assertEqual(self.resets, [])
        mav = self.svc.mav
        mav._boot_time(100_000)
        self.assertTrue(mav._boot_time(1_500))               # Pixhawk rebooted: a swap
        self.assertEqual((mav.state.batt_mah, mav.state.batt_mah_t), (0.0, 0.0))
        mav.state.params.update(CAM1_TYPE=5, RC8_OPTION=9, BATT_MONITOR=4, BATT_CAPACITY=16000, BATT_OPTIONS=0)
        self.volts, self.mah = HALF_V, 20.0                  # half-used pack, fresh mAh count
        self.run_to(1020, 1011)                              # settles 8 s after the reboot, then sends
        self.assertEqual(self.resets, [self.svc._rest_pct(HALF_V)])

    def test_switched_off_in_config(self):
        self.svc.cfg["battery"]["set_fc_charge"] = False
        self.run_to(1020)
        self.assertEqual(self.resets, [])


if __name__ == "__main__":
    unittest.main()
