"""Mission upload / read-back state machines against a lossy fake autopilot sharing the link with Mission Planner."""
import unittest

import helpers  # noqa: F401
from helpers import HOME, ZED_X, params, rectangle

from pymavlink.dialects.v20 import ardupilotmega as apm

from surveydash.mission import build_sortie, compare
from surveydash.models import Work
from surveydash.planner import plan_survey
from surveydash.protocol import Download, Upload
from surveydash.safety import SafeSender

GCS, AP, MP = (245, 191), (1, 1), (255, 190)


class _Buf:
    def __init__(self):
        self.data = b""

    def write(self, b):
        self.data += b


def _codec(sys_comp):
    buf = _Buf()
    return apm.MAVLink(buf, srcSystem=sys_comp[0], srcComponent=sys_comp[1]), buf


class FakeAutopilot:
    """Just the ArduPilot mission protocol, vehicle side."""

    def __init__(self, deny=False):
        self.mav, self.buf = _codec(AP)
        self.mission = []
        self.upload = None
        self.deny = deny

    def handle(self, m):
        src = (m.get_srcSystem(), m.get_srcComponent())
        t = m.get_type()
        if t == "MISSION_COUNT":
            if self.deny:
                return [self.mav.mission_ack_encode(src[0], src[1], 14, 0)]
            self.upload = {"n": m.count, "items": {}}
            return [self.mav.mission_request_int_encode(src[0], src[1], 0, 0)]
        if t == "MISSION_ITEM_INT" and self.upload:
            self.upload["items"][m.seq] = m
            nxt = len(self.upload["items"])
            if nxt >= self.upload["n"]:
                self.mission = [self.upload["items"][i] for i in range(self.upload["n"])]
                self.upload = None
                return [self.mav.mission_ack_encode(src[0], src[1], 0, 0)]
            return [self.mav.mission_request_int_encode(src[0], src[1], nxt, 0)]
        if t == "MISSION_REQUEST_LIST":
            return [self.mav.mission_count_encode(src[0], src[1], len(self.mission), 0)]
        if t == "MISSION_REQUEST_INT":
            it = self.mission[m.seq]
            x, y = (0, 0) if m.seq == 0 else (it.x, it.y)    # ArduPilot reports its own home at seq 0
            return [self.mav.mission_item_int_encode(src[0], src[1], it.seq, it.frame, it.command, 0, 1,
                                                     it.param1, it.param2, it.param3, it.param4, x, y, it.z, 0)]
        return []


class Harness:
    """Delivers packed messages both ways, dropping every `drop_every`-th one, with MP chatter mixed in."""

    def __init__(self, ap, drop_every=0, mp_noise=False):
        self.ap = ap
        self.gcs_mav, self.gcs_buf = _codec(GCS)
        self.to_gcs = apm.MAVLink(None, *GCS)
        self.to_ap = apm.MAVLink(None, *AP)
        self.drop_every, self.n = drop_every, 0
        self.mp_noise = mp_noise
        self.sent = []
        self.sender = SafeSender(self._from_gcs, lambda: False)
        self.queue_ap, self.queue_gcs = [], []

    def _drop(self):
        self.n += 1
        return self.drop_every and self.n % self.drop_every == 0

    def _from_gcs(self, msg):
        self.sent.append(msg.get_type())
        self.gcs_mav.send(msg)
        data, self.gcs_buf.data = self.gcs_buf.data, b""
        if not self._drop():
            self.queue_ap.extend(self.to_ap.parse_buffer(data) or [])

    def run(self, transfer, max_t=60.0):
        t = 0.0
        transfer.start(t)
        while not transfer.done and t < max_t:
            t += 0.1
            for m in self.queue_ap:
                for reply in self.ap.handle(m):
                    self.ap.mav.send(reply)
            self.queue_ap = []
            if self.mp_noise:   # the autopilot answering Mission Planner (sysid 255) on the same link
                self.ap.mav.send(self.ap.mav.mission_request_int_encode(MP[0], MP[1], 3, 0))
                self.ap.mav.send(self.ap.mav.mission_count_encode(MP[0], MP[1], 99, 0))
                self.ap.mav.send(self.ap.mav.mission_ack_encode(MP[0], MP[1], 0, 0))
            data, self.ap.buf.data = self.ap.buf.data, b""
            for m in self.to_gcs.parse_buffer(data) or []:
                if not self._drop():
                    transfer.on_message(m, t)
            transfer.tick(t)
        return t


PLAN = plan_survey(rectangle(), params(heading_deg=90), ZED_X)
ITEMS = build_sortie(PLAN, params(heading_deg=90), [Work(pass_id=i, from_m=0, to_m=PLAN.passes[i].length_m)
                                                    for i in range(4)], HOME, 10.0)


def transfer(cls, h, **kw):
    return cls(mav=h.gcs_mav, send=h.sender.send, target_sys=AP[0], own_sys=GCS[0], own_comp=GCS[1], **kw)


class ProtocolTest(unittest.TestCase):
    def roundtrip(self, drop_every=0, mp_noise=False):
        ap = FakeAutopilot()
        h = Harness(ap, drop_every, mp_noise)
        up = transfer(Upload, h, items=ITEMS)
        h.run(up)
        self.assertTrue(up.ok, up.error)
        self.assertEqual(len(ap.mission), len(ITEMS))
        down = transfer(Download, h)
        h.run(down)
        self.assertTrue(down.ok, down.error)
        self.assertEqual(compare(ITEMS, down.result), [])
        return h

    def test_clean_link(self):
        h = self.roundtrip()
        self.assertEqual(set(h.sent), {"MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_REQUEST_LIST",
                                       "MISSION_REQUEST_INT", "MISSION_ACK"})

    def test_lossy_link(self):
        for every in (3, 5, 7):
            with self.subTest(drop_every=every):
                self.roundtrip(drop_every=every)

    def test_ignores_mission_planner_traffic(self):
        self.roundtrip(mp_noise=True)

    def test_rejection_is_reported(self):
        h = Harness(FakeAutopilot(deny=True))
        up = transfer(Upload, h, items=ITEMS)
        h.run(up)
        self.assertFalse(up.ok)
        self.assertIn("denied", up.error)

    def test_silent_autopilot_times_out(self):
        class Silent(FakeAutopilot):
            def handle(self, m):
                return []
        h = Harness(Silent())
        up = transfer(Upload, h, items=ITEMS)
        t = h.run(up)
        self.assertFalse(up.ok)
        self.assertIn("did not answer", up.error)
        self.assertLess(t, 15)
        self.assertEqual(h.sent.count("MISSION_COUNT"), 6)     # first try + 5 retries

    def test_download_detects_a_changed_mission(self):
        ap = FakeAutopilot()
        h = Harness(ap)
        h.run(transfer(Upload, h, items=ITEMS))
        ap.mission[4].z = 45.0   # someone else edited the entry waypoint
        down = transfer(Download, h)
        h.run(down)
        self.assertTrue(down.ok)
        self.assertEqual(len(compare(ITEMS, down.result)), 1)


if __name__ == "__main__":
    unittest.main()
