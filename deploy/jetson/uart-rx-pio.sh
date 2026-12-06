#!/bin/bash
# Turn off DMA (receive and send) on /dev/ttyTHS1 (UART1, serial@3100000, header pins 8/10), the Pixhawk link.
# Run from the repo clone as the normal user, then reboot:
#
#     cd ~/ms-survey-drone && sudo ./deploy/jetson/uart-rx-pio.sh && sudo reboot
#
# Why: with RX DMA, the first 16 bytes of every MAVLink frame from the Pixhawk read as 00 (at 921600
# and at 115200), so no frame parses (docs/findings.md, 12 Nov). With RX in PIO the Pixhawk's frames
# arrived whole but it never answered anything we sent, so TX goes to PIO as well. serial-tegra uses
# PIO when the node has no DMA channel named "rx" / "tx"; an overlay cannot delete a property, so it
# renames them.
#
# What it does (safe to re-run):
#   1. builds /boot/survey-uart1-rx-pio.dtbo (installs device-tree-compiler if dtc is missing)
#   2. /boot/extlinux/extlinux.conf (backup .bak-<time>): adds the overlay to the default entry's
#      OVERLAYS line, and adds a "backup" entry without it, pickable from the boot menu
# Check after the reboot:  sudo journalctl -k -b | grep -i "in PIO"   (RX and TX)
# Undo: copy the .bak-<time> file back over extlinux.conf and reboot.
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
NODE=/proc/device-tree/bus@0/serial@3100000
TARGET=/bus@0/serial@3100000
DTBO=/boot/survey-uart1-rx-pio.dtbo
EXT=/boot/extlinux/extlinux.conf
STAMP=$(date +%Y%m%d-%H%M%S)

[ -d "$NODE" ] || { echo "no $NODE: not the device tree this was written for"; exit 1; }
[ -f "$EXT" ] || { echo "no $EXT"; exit 1; }
echo "== now: dma-names = $(tr '\0' ' ' < "$NODE/dma-names")"

echo "== 1. overlay $DTBO"
command -v dtc >/dev/null || apt-get install -y -q device-tree-compiler
COMPAT=$(tr '\0' '\n' < /proc/device-tree/compatible | sed '/^$/d; s/.*/"&"/' | paste -sd, -)
TMP=$(mktemp -d)
cat > "$TMP/o.dts" <<EOF
/dts-v1/;
/plugin/;
/ {
    overlay-name = "ttyTHS1 without DMA";
    compatible = $COMPAT;
    fragment@0 {
        target-path = "$TARGET";
        __overlay__ {
            dma-names = "rx-off", "tx-off";
        };
    };
};
EOF
dtc -q -@ -I dts -O dtb -o "$TMP/o.dtbo" "$TMP/o.dts"
install -m 644 "$TMP/o.dtbo" "$DTBO"
rm -rf "$TMP"

echo "== 2. $EXT"
cp -a "$EXT" "$EXT.bak-$STAMP"
python3 - "$EXT" "$DTBO" <<'PY'
import re, sys
path, dtbo = sys.argv[1], sys.argv[2]
lines = open(path).read().split("\n")
default = next((l.split(None, 1)[1].strip() for l in lines if l.strip().upper().startswith("DEFAULT ")), None)
labels = [i for i, l in enumerate(lines) if l.strip().upper().startswith("LABEL ")]
if not labels:
    sys.exit("no LABEL entries")
start = next((i for i in labels if lines[i].split(None, 1)[1].strip() == default), labels[0])
end = next((i for i in labels if i > start), len(lines))
while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
    end -= 1  # trailing blank and comment lines stay where they are, outside the entry
block = lines[start:end]
indent = re.match(r"\s*", block[1] if len(block) > 1 else "      ").group(0) or "      "

has_backup = any(lines[i].split(None, 1)[1].strip() == "backup" for i in labels)
backup = None
if not has_backup:
    backup = ["", "LABEL backup", indent + "MENU LABEL backup kernel (without the UART overlay)"]
    backup += [l for l in block[1:] if not l.strip().upper().startswith("MENU LABEL")]

new, done = [], False
for l in block:
    if l.strip().upper().startswith("OVERLAYS"):
        items = [x for x in l.strip().split(None, 1)[1].split(",") if x] if len(l.split()) > 1 else []
        if dtbo not in items:
            items.append(dtbo)
        l = indent + "OVERLAYS " + ",".join(items)
        done = True
    new.append(l)
if not done:
    at = next((i for i, l in enumerate(new) if l.strip().upper().startswith(("FDT ", "LINUX "))), len(new) - 1)
    new.insert(at + 1, indent + "OVERLAYS " + dtbo)
out = lines[:start] + new + (backup or []) + [""] + lines[end:]
open(path, "w").write(re.sub(r"\n{3,}", "\n\n", "\n".join(out)).rstrip("\n") + "\n")
print("default entry:", lines[start].strip(), "| backup entry", "added" if backup else "already there")
PY
diff -u "$EXT.bak-$STAMP" "$EXT" || true
echo
echo "Now: sudo reboot. Then check: sudo journalctl -k -b | grep -i 'in PIO'   (RX and TX)"
echo "                             tr '\\0' ' ' < $NODE/dma-names   (should say rx-off tx-off)"
echo "Undo: sudo cp $EXT.bak-$STAMP $EXT && sudo reboot"
