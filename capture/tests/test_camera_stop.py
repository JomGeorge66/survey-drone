"""The ZED must be closed on shutdown (systemctl stop/restart sends SIGTERM).

Uses a stub pyzed.sl so it runs without the SDK or a camera.
"""
import os
import signal
import sys
import threading
import time
import types
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

OK, FAIL = "SUCCESS", "CAMERA STREAM FAILED TO START"


class StubCamera:
    open_result = OK
    instances = []

    def __init__(self):
        self.opened = self.closed = False
        StubCamera.instances.append(self)

    def open(self, init):
        self.opened = True
        self.init = init
        return StubCamera.open_result

    def grab(self, rt):
        time.sleep(0.01)
        return OK

    def close(self):
        self.closed = True

    def get_camera_information(self):
        lc = NS(fx=1.0, fy=1.0, cx=0.0, cy=0.0)
        cc = NS(resolution=NS(width=1920, height=1200), firmware_version=2001,
                calibration_parameters=NS(left_cam=lc))
        return NS(camera_model="ZED X", serial_number=1, camera_configuration=cc)

    def set_camera_settings(self, *a):
        pass

    def get_camera_settings(self, *a):
        return (OK, 0)


def install_stub_sl():
    sl = types.ModuleType("pyzed.sl")
    sl.ERROR_CODE = NS(SUCCESS=OK)
    sl.RESOLUTION = NS(HD1200="HD1200")
    sl.DEPTH_MODE = NS(NONE="NONE")
    sl.VIDEO_SETTINGS = NS()
    sl.InitParameters = lambda: NS()
    sl.RuntimeParameters = lambda: NS()
    sl.Mat = lambda: NS()
    sl.Camera = StubCamera
    pkg = types.ModuleType("pyzed")
    pkg.sl = sl
    sys.modules["pyzed"], sys.modules["pyzed.sl"] = pkg, sl


class CameraStopTest(unittest.TestCase):
    def setUp(self):
        install_stub_sl()
        StubCamera.instances.clear()
        StubCamera.open_result = OK
        from surveycam.camera import ZedCamera
        self.cam = ZedCamera({"type": "zed", "resolution": "HD1200", "fps": 15})

    def wait_for(self, cond, timeout=2.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end and not cond():
            time.sleep(0.01)
        return cond()

    def test_stop_closes_open_camera(self):
        self.cam.start()
        self.assertTrue(self.wait_for(lambda: self.cam.ok))
        self.cam.stop()
        self.assertFalse(self.cam._thread.is_alive())
        self.assertEqual(len(StubCamera.instances), 1)
        self.assertTrue(StubCamera.instances[0].closed)

    def test_self_calibration_off_by_default(self):
        from surveycam import config
        from surveycam.camera import ZedCamera
        cam = ZedCamera(dict(config.DEFAULTS["camera"]))
        cam.start()
        self.assertTrue(self.wait_for(lambda: cam.ok))
        cam.stop()
        self.assertTrue(StubCamera.instances[0].init.camera_disable_self_calib)

    def test_failed_open_is_closed_and_stop_is_prompt(self):
        StubCamera.open_result = FAIL
        self.cam.start()
        self.assertTrue(self.wait_for(lambda: StubCamera.instances and StubCamera.instances[0].closed))
        self.assertIn(FAIL, self.cam.error)
        t0 = time.monotonic()
        self.cam.stop()                        # must not sit out the 3 s retry wait
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertFalse(self.cam._thread.is_alive())
        self.assertTrue(all(c.closed for c in StubCamera.instances))


class SigtermTest(unittest.TestCase):
    def test_sigterm_runs_finally(self):
        from surveycam.__main__ import _exit_on_sigterm
        old = signal.signal(signal.SIGTERM, _exit_on_sigterm)
        cleaned = []
        try:
            with self.assertRaises(SystemExit):
                try:
                    threading.Timer(0.05, os.kill, (os.getpid(), signal.SIGTERM)).start()
                    time.sleep(2)
                finally:
                    cleaned.append(True)
        finally:
            signal.signal(signal.SIGTERM, old)
        self.assertEqual(cleaned, [True])


if __name__ == "__main__":
    unittest.main()
