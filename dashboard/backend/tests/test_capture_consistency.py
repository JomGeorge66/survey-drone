"""Things the dashboard and the capture service (capture/surveycam) must agree on.

- Both ask the Pixhawk for some of the same telemetry over the same port, and the last request wins:
  on 13 Nov the dashboard's 5 Hz kept replacing the capture service's 20 Hz position stream.
- The area of the image the drone covers: masked by the capture service, left out of the overlaps here.
"""
import sys
import unittest

import helpers

sys.path.insert(0, str(helpers.BACKEND.parents[1] / "capture"))

from surveycam import config as capture_config  # noqa: E402
from surveycam.mav import STREAMS  # noqa: E402

from surveydash import config  # noqa: E402
from surveydash.link import STREAMS_HZ  # noqa: E402


class CaptureConsistencyTest(unittest.TestCase):
    def test_shared_telemetry_uses_the_same_rate(self):
        pose_hz = capture_config.DEFAULTS["mavlink"]["pose_rate_hz"]
        capture = {mid: hz or pose_hz for mid, hz in STREAMS.items()}
        shared = sorted(set(capture) & set(STREAMS_HZ))
        self.assertTrue(shared)
        for mid in shared:
            self.assertEqual(STREAMS_HZ[mid], capture[mid], f"message id {mid}")

    def test_mask_matches_the_cameras_blocked_area(self):
        self.assertEqual(config.load(None)["camera"]["blocked_px"], capture_config.DEFAULTS["camera"]["mask_px"])
        self.assertEqual(config.load(None)["camera"]["mount_yaw_deg"], capture_config.DEFAULTS["camera"]["mount_yaw_deg"])


if __name__ == "__main__":
    unittest.main()
