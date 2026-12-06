"""Messages are stamped when they arrive, not when the receive loop started waiting for them.

The receive loop waits up to 0.2 s for the next message. A COMMAND_ACK stamped with the time the
wait began could look older than the command it answers, and the service then ignored it: on
13 Nov two of three battery resets worked but never said `FC battery set`.
"""
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from surveycam import config  # noqa: E402
from surveycam.mav import MAV_CMD_BATTERY_RESET, MavLink  # noqa: E402


class ReceiveTimeTest(unittest.TestCase):
    def test_ack_is_stamped_on_arrival(self):
        mav = MavLink(config.load(None)["mavlink"], on_trigger=lambda *a: None)
        ack = mock.Mock(command=MAV_CMD_BATTERY_RESET, result=0)
        ack.get_type.return_value = "COMMAND_ACK"
        ack.get_srcSystem.return_value = 1
        ack.get_srcComponent.return_value = 1
        arrived = {}

        def recv_match(**kw):
            if not arrived:
                time.sleep(0.15)                  # the loop waited for this message
                arrived["t"] = time.monotonic()
                return ack
            mav._stop.set()
            return None

        mav.m = mock.MagicMock()
        mav.m.recv_match.side_effect = recv_match
        mav._loop()
        self.assertEqual(mav.state.batt_reset_result, 0)
        self.assertGreaterEqual(mav.state.batt_reset_t, arrived["t"])


if __name__ == "__main__":
    unittest.main()
