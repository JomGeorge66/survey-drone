# Jetson reflash: JetPack 7 back to JetPack 6, from a VMware Ubuntu host

Used on 9 Nov 2026 to recover the Jetson (see "What we actually did" at the end). You only need it to
recover the board or to change the JetPack major version. The Jetson as it runs now, and the steps after
the flash (apt upgrade to L4T 36.5.2, ZED driver, SDK, services), are in `jetson-setup.md`.

## 0. What's wrong, in one paragraph

The board's **QSPI flash chip** (soldered on the module) holds the UEFI/bootloader firmware. Yours is on **BIOS 39.2.1** (the JetPack 7 / r39 line). Your SD card holds **JetPack 6** (kernel `5.15.148-tegra`, Jetson Linux r36.4.x). Firmware and OS must come from the same release. They don't here, so the JetPack 6 camera driver crashes when it talks to the r39 camera firmware (`camrtc_hsp_get_fw_hash` oops) and the board reboots.

**Fix:** flash only the QSPI firmware, using the JetPack 6 package, from your Ubuntu VM over USB in recovery mode. Then boot the SD card as normal. Nothing on the SD card needs to change.

```
[Ubuntu VM]  --USB-C cable-->  [Jetson in Force Recovery]  : write r36 firmware to QSPI
then
[Jetson + SD card]  : normal boot, BIOS now shows 36.x, first-time setup runs
```

---

## 1. Find the exact JetPack 6 version on your SD card

The firmware version you flash **must match** the SD card image version.

**Option A: the image filename.** The SD card image you downloaded is named like `jp62-...-orin-nano-sd-card-image.zip` (JetPack 6.2) or `jp621-...` (6.2.1).

**Option B: read it from the card (more reliable).**
1. Put the SD card in your USB card reader and plug it into the PC.
2. In VMware: **VM → Removable Devices → (your card reader) → Connect (Disconnect from host)**.
3. In the VM terminal:
   ```bash
   lsblk                                   # find the card, e.g. sdb, with partition sdb1 (~20+ GB)
   sudo mkdir -p /mnt/sd
   sudo mount /dev/sdb1 /mnt/sd            # use YOUR device name
   cat /mnt/sd/etc/nv_tegra_release
   sudo umount /mnt/sd
   ```
   Output looks like `# R36 (release), REVISION: 4.4, ...` → that's **r36.4.4**.

| `nv_tegra_release` | Jetson Linux | JetPack |
|---|---|---|
| R36, REVISION 4.3 | 36.4.3 | 6.2 |
| R36, REVISION 4.4 | 36.4.4 | 6.2.1 |
| anything else | look it up on the archive page below | |

Write it down: **r36.4.__**

---

## 2. Check the VM

```bash
lsb_release -a        # needs Ubuntu 20.04 or 22.04 (22.04 is best for JetPack 6)
uname -m              # must be x86_64
df -h ~               # need at least 20 GB free
```

If the disk is too small: power off the VM → **VM Settings → Hard Disk → Expand**, then grow the partition inside Ubuntu (e.g. with GParted).

Install the basics:
```bash
sudo apt update
sudo apt install -y qemu-user-static python3 libxml2-utils lbzip2 wget usbutils
```

---

## 3. Download the matching Jetson Linux BSP

1. In the VM browser, open the **Jetson Linux Archive**: https://developer.nvidia.com/embedded/jetson-linux-archive
2. Click **your exact release** (e.g. "Jetson Linux 36.4.4").
3. Under *Jetson Orin Modules and Developer Kit*, download both:
   - **Driver Package (BSP)** → `Jetson_Linux_R36.4.x_aarch64.tbz2`
   - **Sample Root Filesystem** → `Tegra_Linux_Sample-Root-Filesystem_R36.4.x_aarch64.tbz2`
4. Move both files into one folder:
   ```bash
   mkdir -p ~/jetson && cd ~/jetson
   mv ~/Downloads/Jetson_Linux_R36.4.*_aarch64.tbz2 ~/Downloads/Tegra_Linux_Sample-Root-Filesystem_R36.4.*_aarch64.tbz2 .
   ls -lh
   ```

---

## 4. Extract and prepare `Linux_for_Tegra`

Run these one at a time. The `sudo` ones ask for your password.

```bash
cd ~/jetson
tar xf Jetson_Linux_R36.4.*_aarch64.tbz2
sudo tar xpf Tegra_Linux_Sample-Root-Filesystem_R36.4.*_aarch64.tbz2 -C Linux_for_Tegra/rootfs/
cd Linux_for_Tegra
sudo ./tools/l4t_flash_prerequisites.sh
sudo ./apply_binaries.sh
```

- `apply_binaries.sh` takes a few minutes and should end with **"Success!"**.
- A QSPI-only flash doesn't strictly need the rootfs, but this is NVIDIA's standard setup and it avoids "missing file" errors from `flash.sh`.

Check which board configs exist:
```bash
ls *.conf | grep -i orin-nano
```
Use **`jetson-orin-nano-devkit-super`** if it's listed (it is in 36.4.3+). Your board reports "Developer Kit Super", so this keeps the Super power modes. Otherwise use `jetson-orin-nano-devkit`.

---

## 5. Set up VMware USB passthrough (most important step for a VM)

The Jetson has to reach the VM, not Windows/macOS. During flashing it can **disconnect and reconnect**. If VMware doesn't grab it again automatically, the flash fails partway.

### 5a. USB controller
Power the VM **off** → **VM → Settings → USB Controller**:
- USB compatibility: **USB 3.1** (or 3.0)
- ✅ "Automatically connect new USB devices" (if shown)

### 5b. Auto-connect rule for the Jetson (recommended)
With the VM **off**, open the VM's `.vmx` file in a text editor (on the Windows side, in the VM's folder, e.g. `Documents\Virtual Machines\Ubuntu\Ubuntu.vmx`) and add:
```
usb.autoConnect.device0 = "0x0955:0x7523"
usb.autoConnect.device1 = "0x0955:0x7623"
usb.autoConnect.device2 = "0x0955:0x7035"
```
(`7523` = Orin Nano 8 GB in recovery, `7623` = Orin Nano 4 GB, `7035` = the Jetson in USB device mode during some flash stages.)

### 5c. VMware preferences (Workstation)
**Edit → Preferences → USB** → when a new device is connected: **Connect to the foreground virtual machine**.

Keep the VM window **in focus** while flashing.

---

## 6. Put the Jetson into Force Recovery Mode

1. **Unplug power.** **Remove the SD card.**
2. Find the **12-pin button header (J14)** on the carrier board, at the edge underneath the module. Short **pin 9 (FC REC)** to **pin 10 (GND)** with a jumper cap or female-female jumper wire. The labels are printed on the board.
3. Connect the Jetson's **USB-C port** to a USB port **directly on the PC** (no hub). Use a cable you know carries **data**; many USB-C cables are charge-only.
4. Plug in power. The monitor stays **black**. That's correct, because a board in recovery mode doesn't boot.
5. In the VM:
   ```bash
   lsusb | grep -i 0955
   ```
   You want: `ID 0955:7523 NVIDIA Corp. APX` (or `7623`).
   - Nothing shown? Use **VM → Removable Devices → NVIDIA Corp. APX → Connect**, then check again.
   - Still nothing? See Troubleshooting.

---

## 7. Flash only the QSPI firmware

```bash
cd ~/jetson/Linux_for_Tegra
sudo ./flash.sh --no-systemimg -c bootloader/generic/cfg/flash_t234_qspi.xml jetson-orin-nano-devkit-super internal
```
(Use `jetson-orin-nano-devkit` if the `-super` config doesn't exist.)

- This takes **about 5–10 minutes**. Don't touch the cable, the VM or the board.
- Success looks like a final line saying **the target has been flashed successfully**.
- If it fails, keep the full terminal output (`... 2>&1 | tee ~/jetson/flash.log` saves it) and see Troubleshooting.

---

## 8. Boot the SD card

1. Unplug power. **Remove the recovery jumper.** Unplug the USB-C cable.
2. Insert the SD card. You can reuse it as is, since the earlier crash didn't harm it. For a clean start, re-write it with Balena Etcher.
3. Plug in power. In the boot logo / UEFI text, the firmware version should now be **36.x**, not 39.2.1.
4. Wait a few minutes. The **first-time setup** should appear (license, language, keyboard, user, partition size: accept the max).
5. After login, verify:
   ```bash
   cat /etc/nv_tegra_release      # R36 ... REVISION 4.x
   sudo nvpmodel -q               # power mode (MAXN SUPER available with the -super config)
   ```
6. Optional: install the full JetPack 6 stack (CUDA, cuDNN, TensorRT):
   ```bash
   sudo apt update && sudo apt install -y nvidia-jetpack
   ```

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `lsusb` shows no `0955:` device | Jumper not on pins 9–10, or applied after power-on (jumper first, then power). Charge-only cable. Using a USB-A port on the Jetson (only the **USB-C** port does recovery). VMware gave the device to the host: use Removable Devices → Connect. |
| Device appears, then flash fails with USB/timeout errors partway | Device re-enumerated and VMware didn't pass it through. Recheck 5b and 5c, use a different PC USB port (try USB 2.0), no hub, keep the VM focused. |
| `flash.sh` complains about missing files | Rerun step 4 completely (`l4t_flash_prerequisites.sh` + `apply_binaries.sh`) and check you're inside `Linux_for_Tegra`. |
| Still fails in VMware after all that | VMs aren't officially supported for flashing. Most reliable fallback: boot the PC from an **Ubuntu 22.04 live USB**, repeat steps 3, 4, 6 and 7 there (only needs ~5 GB, RAM is enough if you skip the rootfs). Or use NVIDIA **SDK Manager** on native Ubuntu. |
| After flashing, boot still shows BIOS 39.x | The flash didn't complete. Repeat steps 6–7 and read the end of the log. |
| Boots, but black screen at the end | Display/adapter issue, not firmware. Use a direct DisplayPort cable or an **active** DP adapter. |
| Same `camrtc` oops after flashing | Firmware version still doesn't match the SD image. Recheck step 1 and that you downloaded the same r36.4.x. |

### Handy commands while debugging
```bash
lsusb | grep -i 0955           # is the Jetson visible?
sudo dmesg -w                  # watch USB connect/disconnect live (Ctrl+C to stop)
```
---

## What we actually did (9 Nov 2026)

Steps 1–7 as above with R36.4.4. Instead of booting the SD card (step 8), we installed JetPack 6.2.1 straight onto the **NVMe** from the VM, with the board in recovery mode and no SD card:

```bash
cd ~/jetson/Linux_for_Tegra
# Create the user in the image. Without this the first boot sat on a black screen with only a mouse pointer.
sudo ./tools/l4t_create_default_user.sh -u jetson -p <temporary-password> -n jetson --accept-license
sudo ./tools/kernel_flash/l4t_initrd_flash.sh --external-device nvme0n1p1 \
  -c tools/kernel_flash/flash_l4t_t234_nvme.xml \
  -p "-c bootloader/generic/cfg/flash_t234_qspi.xml" \
  --showlogs --network usb0 jetson-orin-nano-devkit-super internal
```

- Partway through, the Jetson re-enumerates as `0955:7035` (USB network). VMware must hand it to the VM.
- `Error: The backup GPT table is corrupt` in the log is harmless; the tool fixes the GPT at the end ("Flash is successful").
- It wipes the NVMe and takes about 10 minutes once the image is built. Then: jumper off, power on, log in, change the password with `passwd`.
- Result: `R36 ... REVISION: 4.4`, `nvme0n1p1` 930 GB on `/`.
