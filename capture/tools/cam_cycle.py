"""ZED X open/close cycling in one process: open, grab 75 frames (about 5 s), close, wait 3 s.

This is the "safe" repeat test (see docs/jetson-setup.md): one process, no `timeout` kill, stops at
the first failed open or the first failed grab, no retry loop. On JetPack 7 the camera opened only
once per boot; this proves the opposite. Also run it 2 or 3 times as separate processes.

Stop surveycam first (`sudo systemctl stop surveycam`): only one process can hold the camera.

usage: python3 tools/cam_cycle.py [cycles=10]
Pass: "all N cycles passed", each open about 4.5-5 s, ok=75 fail=0.
"""
import sys
import time

import pyzed.sl as sl

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10

init = sl.InitParameters()
init.camera_resolution = sl.RESOLUTION.HD1200
init.camera_fps = 15
init.depth_mode = sl.DEPTH_MODE.NONE
rt = sl.RuntimeParameters()

for i in range(1, N + 1):
    cam = sl.Camera()
    t0 = time.time()
    err = cam.open(init)
    dt = time.time() - t0
    if err != sl.ERROR_CODE.SUCCESS:
        print(f"cycle {i}: open FAILED: {err} ({dt:.1f}s)")
        sys.exit(1)
    ok = fail = 0
    for _ in range(75):                      # about 5 s of frames at 15 fps
        if cam.grab(rt) == sl.ERROR_CODE.SUCCESS:
            ok += 1
        else:
            fail += 1
    cam.close()
    print(f"cycle {i}: open {dt:.1f}s ok={ok} fail={fail}")
    if fail:
        sys.exit(1)
    time.sleep(3)
print(f"all {N} cycles passed")
