"""ZED X health check: one open, grab for a while, one close.

This is the "safe" camera test (see docs/jetson-setup.md): one process, one open, no `timeout`
kill, stops at the first open failure and after 20 grab errors, no retry loop. Killing a process
mid-open or reopening in a tight loop is what wedged the camera RTCPU on JetPack 7.

Stop surveycam first (`sudo systemctl stop surveycam`): only one process can hold the camera.

usage: python3 tools/cam_test.py [seconds=180] [first_left.png]
Pass: open SUCCESS, about 15 fps, fail=0. The first ever open also downloads the factory
calibration to /usr/local/zed/settings/SN<serial>.conf (needs internet).
"""
import sys
import time

import pyzed.sl as sl

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 180
PNG = sys.argv[2] if len(sys.argv) > 2 else "first_left.png"

init = sl.InitParameters()
init.camera_resolution = sl.RESOLUTION.HD1200
init.camera_fps = 15
init.depth_mode = sl.DEPTH_MODE.NONE        # same as surveycam: stills only

cam = sl.Camera()
t0 = time.time()
err = cam.open(init)
print("open:", err, f"({time.time() - t0:.1f}s)")
if err != sl.ERROR_CODE.SUCCESS:
    raise SystemExit(1)
info = cam.get_camera_information()
print("SN", info.serial_number, "| model", info.camera_model,
      "| fw", info.camera_configuration.firmware_version)

img, rt = sl.Mat(), sl.RuntimeParameters()
ok = fail = 0
start = last = time.time()
while time.time() - start < SECONDS:
    e = cam.grab(rt)
    if e == sl.ERROR_CODE.SUCCESS:
        ok += 1
        if ok == 1:
            cam.retrieve_image(img, sl.VIEW.LEFT)
            img.write(PNG)
            print("first left image ->", PNG)
    else:
        fail += 1
        print("grab error:", e, f"at {time.time() - start:.1f}s")
        if fail >= 20:
            print("20 grab errors, stopping early")
            break
        time.sleep(0.1)
    if time.time() - last >= 15:
        el = time.time() - start
        print(f"t={el:.0f}s ok={ok} fail={fail} fps={ok / el:.1f}")
        last = time.time()
cam.close()
print("closed | ok", ok, "| fail", fail)
sys.exit(0 if fail == 0 else 1)
