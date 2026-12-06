# Jetson setup

Verified on the real Jetson on **9 Nov 2026**; services and access updated to 19 Nov. A broken JetPack upgrade with no notes costs days, so update this file whenever a version changes, and **never upgrade L4T without first checking that Stereolabs has a ZED Link Duo driver for the exact new version.**

## Versions

| Item | Value |
|---|---|
| Board | Jetson Orin Nano Developer Kit **Super**, board config `jetson-orin-nano-devkit-super`; power mode 25 W (`nvpmodel` mode 1) |
| JetPack | **6.2.3** (`nvidia-jetpack 6.2.3+b81`) |
| L4T | **R36.5.2** (`# R36 (release), REVISION: 5.2`, built 16 Jul 2026); `nvidia-l4t-core` / `-bootloader` `36.5.2-20260716114719` |
| Kernel | `5.15.199-tegra` (`nvidia-l4t-kernel 5.15.199-tegra-36.5.2-20260716114719`) |
| OS / Python | Ubuntu 22.04.5 LTS / Python 3.10.12 |
| CUDA | 12.6.68 (`/usr/local/cuda/bin/nvcc`, not on PATH) |
| ZED Link Duo driver | `stereolabs-zedlink-duo 1.4.4-LI-MAX96712-L4T36.5.2` (exact match), on hold (`hi` in dpkg) |
| ZED SDK / Python API | 5.5.1, `ZED_SDK_Tegra_L4T36.5_v5.5.1.zstd.run` (the one L4T 36.5 build covers 36.5.2); `pyzed` 5.5.1 |
| Camera | ZED X, firmware 2001, GMSL via ZED Link Duo; we run HD1200@15 (1920x1200) |
| Storage | 1 TB NVMe is root (`nvme0n1p1`, 915 G on `/`). No separate `/data`: `install.sh` creates `/data/surveys` on `/` |
| Host / user | hostname `jetson`, user `jetson` (groups include `dialout`, `video`, `zed`, `adm`) |

Sources: [Stereolabs drivers](https://www.stereolabs.com/developers/drivers) (1.4.4 changelog, 29 Sep 2026: "Added support for Jetson Linux 36.5.2"), [ZED SDK releases](https://www.stereolabs.com/developers/release), [NVIDIA: JetPack 6.2.3 / Jetson Linux 36.5.2 is live](https://forums.developer.nvidia.com/t/jetpack-6-2-3-jetson-linux-36-5-2-is-now-live/379871) (6.2.3 ships the same libraries as 6.2.2).

## How we got here (procedure that works)

### 1. Flash (only when changing JetPack major version or recovering)
Going from JetPack 7 back to 6 needs a full **USB recovery-mode flash**; an apt downgrade is not possible, and the QSPI bootloader firmware must match the OS release. The step-by-step guide we used from the VMware VM is `docs/jetson-reflash.md`. In short:
- Recovery mode: power off, jumper **J14 pin 9 (FC REC) to pin 10 (GND)** on the 12-pin button header, USB-C straight to the PC with a data cable, power on (screen stays black). `lsusb` shows `0955:7523`.
- VMware: USB 3.1 controller, auto-connect rules for `0955:7523` (recovery) and `0955:7035` (the board re-enumerates as this halfway through an NVMe flash), "connect to the foreground VM", keep the VM focused.
- BSP + sample rootfs from the Jetson Linux archive, `l4t_flash_prerequisites.sh`, `apply_binaries.sh`.
- **Create the user before flashing** (`tools/l4t_create_default_user.sh -u jetson -n jetson --accept-license -p <temp>`), otherwise the first boot sat on a black screen with only a mouse pointer (oem-config never drew).
- NVMe flash with `tools/kernel_flash/l4t_initrd_flash.sh --external-device nvme0n1p1 ... jetson-orin-nano-devkit-super internal` (full command in `jetson-reflash.md`). `The backup GPT table is corrupt` in the log is harmless. About 10 min.
- Jumper off, boot, `passwd`.

The flash landed on **L4T 36.4.4** (JetPack 6.2.1), the BSP we had downloaded, so step 2 was needed.

### 2. Bring L4T to the exact version the driver exists for, then freeze it
Do this **before** installing the ZED driver.
```bash
sudo sed -i 's/r36\.4/r36.5/g' /etc/apt/sources.list.d/nvidia-l4t-apt-source.list   # 3 lines: common, t234, ffmpeg
sudo apt update && sudo apt dist-upgrade
sudo apt install --fix-broken -o Dpkg::Options::="--force-overwrite"
sudo reboot
cat /etc/nv_tegra_release           # R36 ... REVISION: 5.2
dpkg -l 'nvidia-l4t-*' | awk '/^ii/{print $2}' | xargs sudo apt-mark hold
sudo apt install nvidia-jetpack
# nvidia-jetpack pulls in NEW nvidia-l4t-* packages (cudadebuggingsupport, dla-compiler, gstreamer,
# jetson-multimedia-api), so hold again afterwards and check nothing is left:
dpkg -l 'nvidia-l4t-*' | awk '/^ii/{print $2}' | xargs sudo apt-mark hold
comm -23 <(dpkg -l 'nvidia-l4t-*' | awk '/^ii/{print $2}' | sort) <(apt-mark showhold | sort)   # want: empty
```

### 3. ZED Link Duo driver (exact L4T match)
```bash
sudo apt install libqt5core5a
wget https://download.stereolabs.com/drivers/zedx/1.4.4/R36.5.2/stereolabs-zedlink-duo_1.4.4-LI-MAX96712-L4T36.5.2_arm64.deb
sudo dpkg -i stereolabs-zedlink-duo_1.4.4-LI-MAX96712-L4T36.5.2_arm64.deb
sudo apt-mark hold stereolabs-zedlink-duo     # dpkg -l then shows "hi"
sudo reboot
```
Check: `systemctl is-active zed_x_daemon`; `journalctl -k -b | grep -Ei 'zedx|max96712'` shows `Driver Version : v1.4.4` and "ZED-X sensor initialisation done" for `9-0020` and `9-0028`; `/dev/video0` and `/dev/video1` exist. The `zedxone_uhd ... modalias failure` lines are harmless (the Duo device tree also describes ZED X One ports).

### 4. ZED SDK 5.5.1
Run `ZED_SDK_Tegra_L4T36.5_v5.5.1.zstd.run` as `jetson`. Answers: no static build, no AI module dependencies, **Python API yes**, no neural-depth optimisation, no diagnostic. It puts numpy 2.2.6 in `~/.local` (see the venv note below).

The installer warns that **`libv4l-dev` breaks Jetson hardware encode/decode**. Blocked for good:
```bash
printf 'Package: libv4l-dev\nPin: version *\nPin-Priority: -1\n' | sudo tee /etc/apt/preferences.d/no-libv4l-dev
apt-cache policy libv4l-dev        # want: Candidate: (none)
```

### 5. Camera health (the "safe" tests)
`capture/tools/cam_test.py` and `capture/tools/cam_cycle.py`. Rules: **one process, never under `timeout`, stop at the first failure, no retry loops**, and stop `surveycam` first (only one process can hold the camera). Killing a process mid-open and tight reopen loops went with the RTCPU wedge on JetPack 7.
```bash
cd ~/ms-survey-drone/capture
python3 tools/cam_test.py            # 180 s single open
python3 tools/cam_cycle.py           # 10 x open / 75 frames / close; also run 2-3 times as separate processes
journalctl -k -b | grep -cEi 'PANIC|OOB|gone bad|response timeout'    # want 0
```
(`jetson` can't read `dmesg`; `journalctl -k` works because `jetson` is in `adm`.)

Results on 9 Nov: first open 7.1 s (it also downloaded the factory calibration to `/usr/local/zed/settings/SN<serial>.conf`; needs internet), 2691 frames at 14.9 fps over 180 s, 0 grab errors. 10 cycles in one process (open 4.4-5.2 s, 75/75 every cycle) plus 3 separate runs: all passed. 0 kernel errors before and after.

### 6. Capture service
```bash
cd ~/ms-survey-drone/capture
sudo cp config.example.yaml /etc/surveycam.yaml       # first time only; camera.type: fake to test without the ZED
sudo ./deploy/install.sh                              # venv + exiftool, copies the code, (re)starts surveycam
sudo systemctl enable surveycam                       # only once the camera is proven under the service
journalctl -u surveycam -f
```
- **The venv is still needed on JetPack 6** (`/opt/jetson-survey/venv`: numpy 2, `opencv-python-headless`, `pymavlink`, `pyserial`, `pyyaml`, `pyzed`). NVIDIA's OpenCV 4.8 (`libopencv-python`, from `nvidia-opencv`) is built for numpy 1.21; with the SDK's numpy 2.2.6 in `~/.local`, system `import cv2` fails with `numpy.core.multiarray failed to import`. In the venv: numpy 2.2.6, cv2 5.0.0.
- `install.sh` does **not** enable the service at boot; it only (re)starts it.
- Under the service: ZED open about 5-7 s, about 6 % of a core and 450 MB RAM. `systemctl stop/restart` now closes the camera cleanly (`stopping: closing the camera` in the log); before 9 Nov it was killed without `zed.close()`.
- `camera.self_calibration: false` (default): the ZED SDK otherwise re-tunes the rectification at every open from the scene; fx came out 724.7 / 725.6 / 725.2 px on three opens. Off = factory calibration, same intrinsics every flight.
- `/data/surveys` is written by root (the service) but readable by everyone since 13 Nov: open
  **`~/Desktop/surveys`** (a link `install.sh` makes) to view or copy the data without sudo. Deleting needs sudo.
- Field page `http://<jetson>:8080` (`/camera/status`, `/preview.jpg`). It has no capture button: a real TIFF needs a MAVLink trigger (the RC12 panel switch, or "Trigger Camera NOW").

## UART to the Pixhawk
`/dev/ttyTHS1` = `serial@3100000` (UART1) = 40-pin header **pin 8 TX, pin 10 RX** on L4T 36.5.2 (`readlink -f /sys/class/tty/ttyTHS1/device`). `root:dialout`, no getty on it (nvgetty disabled; the consoles are `ttyTCU0` and `ttyGS0`). Wiring and loopback test: `capture/README.md` §1.
- **RX DMA zeroes the start of each frame** (12 Nov, `docs/findings.md`): the first 16 bytes of every MAVLink frame read as `00`. **Fixed 12 Nov** with `sudo ./deploy/jetson/uart-rx-pio.sh && sudo reboot` adds an overlay (`/boot/survey-uart1-rx-pio.dtbo`) that renames the UART's `rx` and `tx` DMA channels, so `serial-tegra` uses PIO both ways (RX alone fixed receiving; sending still got no reply until TX followed). Works both ways since 12 Nov. A re-flash of the Jetson needs it again. It backs up `extlinux.conf` and adds a `backup` boot entry without the overlay. Check: `sudo journalctl -k -b | grep -i 'in PIO'` (RX and TX).

## Remote access
- **Tailscale:** `jetson`, `<jetson-tailscale-ip>`, `jetson.<tailnet>.ts.net` (new since the reflash; the old address is gone). Installed with `sudo tailscale up --ssh=false`: **Tailscale SSH must stay off** (`tailscale debug prefs | grep RunSSH` → false), otherwise it intercepts port 22 and the tailnet policy refuses logins.
- **SSH is key-only:** `/etc/ssh/sshd_config.d/10-no-password.conf` sets `PasswordAuthentication no` and `KbdInteractiveAuthentication no` (the drop-in directory was otherwise empty, and the first match wins). Verified: a password-only login gets `Permission denied (publickey)`.
- **Dev VM (`ros-vm`):** `~/.ssh/config` `Host jetson` → `<jetson-tailscale-ip>`, key `~/.ssh/id_ed25519_jetson`. VS Code: Remote-SSH → `jetson`. To add a machine, append its public key to `~jetson/.ssh/authorized_keys` from a working login.
- **Windows host (13 Nov):** same `Host jetson` entry in `%USERPROFILE%\.ssh\config` with its own key `id_ed25519_jetson`. That key was made 12 Nov but never added to the Jetson, so `ssh jetson` got `Permission denied (publickey)`. Added 13 Nov from the Jetson's own terminal; `authorized_keys` now holds 2 keys (ros-vm, Windows). The Windows host can't SSH into ros-vm (port 22 closed), so a new key goes in from ros-vm or from the Jetson's own terminal.
- **Repo:** `~/ms-survey-drone` (branch `main`; it was `phase2-jetson` until 11 Nov), cloned over SSH with a **read-only deploy key** `~/.ssh/id_ed25519_github`, titled "jetson (read-only) 2026-11-09" on GitHub (the 7 Nov key was deleted). `~/.ssh/config` on the Jetson maps `github.com` to that key; GitHub's ed25519 host key was checked against `SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU`. The Jetson can only pull: `cd ~/ms-survey-drone && git pull`.
- Other Jetson addresses (not reachable from the VM): `192.168.55.1` (USB device mode), `172.17.0.1` (Docker).
- **4G:** the Jetson has its own 4G module for internet. With Tailscale on the Jetson and on the
  laptop (which uses its own internet), the dashboard (`http://jetson:8000`), the field page (`:8080`)
  and SSH work from anywhere. The dashboard still can't arm or fly the drone. The module's model and
  setup aren't written down yet: add them here.
- **Wi-Fi hotspot:** the Jetson runs its own hotspot for the field (phone or laptop next to the drone).
  Keep its password out of git and share it with the crew directly.

## Survey dashboard (first-time setup, 11 Nov)
Runs as user `jetson` straight from the repo clone (no root, no copy in `/opt`). Repo on `main` (the clone was still on `phase2-jetson`; switched 11 Nov).
```bash
# Node 22.23.4 (only needed to build the UI), user-local, SHA256 checked against nodejs.org SHASUMS256.txt:
#   ~/.local/opt/node-v22.23.4-linux-arm64, symlinks node/npm/npx in ~/.local/bin (on PATH via ~/.profile)
cd ~/ms-survey-drone/dashboard/backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt     # fastapi 0.162, uvicorn 0.54, pymavlink 2.4.50
cd ../frontend && npm ci && npm test && npm run build                    # writes dist/, served by the backend
cp ../backend/config.example.yaml ~/surveydash.yaml && mkdir -p ~/surveydash-data
cd ../backend && .venv/bin/python -m surveydash -c ~/surveydash.yaml   # http://jetson:8000 (Tailscale <jetson-tailscale-ip>:8000)
```
- After every `git pull`: `npm ci && npm run build` in `frontend/` if the UI changed, `pip install -r requirements.txt` if the backend's requirements changed, then restart the dashboard.
- `data_dir` is `~/surveydash-data`, not `/data/surveydash`: `/data` is `root:root 700` (surveycam runs as root) and the dashboard should not run as root.
- Unit tests pass on the Jetson (71 backend incl. the devsim drill, ~120 s; 4 frontend).
- First launch: UI served, capture service seen (`camera_ok: true`), prompt "No telemetry from the autopilot", as expected until mavlink-router feeds UDP 14561.
- `/etc/surveydash.yaml`, the systemd unit and mavlink-router followed on 12 Nov (next section).

## Services: mavlink-router + dashboard at boot (prepared 11 Nov)
mavlink-router **v4** is built without root in `~/build/mavlink-router` (meson/ninja from a venv in `~/build/meson-venv`, no apt packages needed). Then, once, in a real terminal (sudo needs a TTY):
```bash
cd ~/ms-survey-drone && git pull && sudo ./deploy/jetson/setup-services.sh
```
It installs `/usr/local/bin/mavlink-routerd` and `/etc/mavlink-router/main.conf` (`/dev/ttyTHS1` @ 921600 → UDP 14560 capture + 14561 dashboard, no TCP server), switches `/etc/surveycam.yaml` to `udpin:127.0.0.1:14560` (backup `.bak-<time>`), links `/etc/surveydash.yaml` to `deploy/jetson/surveydash.yaml` in the repo (an existing file is kept as `.bak-<time>`), installs `surveydash.service` (runs as `jetson` from the repo clone), stops the hand-started dashboard, enables both services at boot, restarts surveycam and checks all three are up. Safe to re-run.
- **Updating after a `git pull`:** the capture service runs from a **copy** in `/opt/jetson-survey`
  (made by `capture/deploy/install.sh`), so a pull alone does not change it. Copy the code over and restart:
  `cd ~/ms-survey-drone && sudo cp -r capture/surveycam /opt/jetson-survey/ && sudo systemctl restart surveycam`.
  The dashboard runs straight from the repo: `sudo systemctl restart surveydash` (rebuild the UI first if it changed).
- Afterwards: the dashboard config is `deploy/jetson/surveydash.yaml` **in git**. Change it on the laptop and push; on the Jetson `git pull && sudo systemctl restart surveydash` (rebuild the UI first if it changed). Don't edit it on the Jetson: its deploy key is read-only, and a local edit blocks the next `git pull`. `~/surveydash.yaml` is no longer used.
- To go back to the capture service owning the UART: `sudo systemctl disable --now mavlink-router`, restore `/etc/surveycam.yaml.bak-*`, `sudo systemctl restart surveycam`.
- Logs: `journalctl -u mavlink-router -u surveycam -u surveydash -f`.

## Checked on the drone
- RC12 panel shot → real TIFF with EXIF GPS (bench A4/A5, 12–13 Nov).
- Running off the PM03D 12 V, current draw and a power pull with nothing lost (bench Part B and the
  13 Nov field test).
- Not backed up from the old JetPack 7 install: the old `~/` and `/etc/surveycam.yaml` (recreated from
  `config.example.yaml`). The calibration file re-downloads by itself.

## History: why not JetPack 7 (8 Nov)
JetPack 7.2.1 / L4T 39.2.1 with the only available Duo driver, built for **39.2.0**: the first `sl.Camera.open()` after boot worked, later opens failed (`CAMERA STREAM FAILED TO START`, Argus socket errors), and the kernel log showed the camera RTCPU panicking (`CAMRTC_HSP_PANIC`, `"vi5-irq" has been detected as OOB - halting execution`, `Camera RTCPU gone bad! restoring it`, `hsp-vm1 ... response timeout`). Once the service process died with `malloc_consolidate(): unaligned fastbin chunk detected`. Stereolabs had no 39.2.1 build as of 8 Nov (and the 1.4.4 JetPack 7.2 build is still `L4T39.2.0` only), so we went back to JetPack 6. NVIDIA's forum says the camera-RTCPU "gone bad" timer fix is in L4T 36.5. On 36.5.2 with the exact driver the problem is gone.
