#!/bin/bash
# Run on the Jetson from the unpacked jetson-survey folder:  sudo ./deploy/install.sh
set -e
cd "$(dirname "$0")/.."

APP=/opt/jetson-survey
VENV=$APP/venv

echo "== packages"
# The service gets its own venv. On JetPack 6.2.3 (Ubuntu 22.04, Python 3.10) NVIDIA's OpenCV 4.8
# (libopencv-python) is built for numpy 1.21, but the ZED SDK installer puts numpy 2 in ~/.local, so
# system `import cv2` fails ("numpy.core.multiarray failed to import"). JetPack 7 / Ubuntu 24.04 had
# the same clash plus pip's "externally managed" refusal. See docs/findings.md.
apt-get update -q
apt-get install -y -q python3-venv libimage-exiftool-perl

echo "== Python venv ($VENV)"
mkdir -p "$APP"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q "numpy>=2,<3" opencv-python-headless pymavlink pyserial pyyaml requests

echo "== ZED Python API"
"$VENV/bin/python" -c "import pyzed.sl" 2>/dev/null && echo "pyzed ok" || \
  { echo "pyzed missing in the venv -> running the ZED SDK helper"; "$VENV/bin/python" /usr/local/zed/get_python_api.py --path "$(mktemp -d)"; }
"$VENV/bin/python" -c "import pyzed.sl, cv2, numpy, yaml, serial, pymavlink; print('imports ok: numpy', numpy.__version__, 'cv2', cv2.__version__)"

echo "== serial port"
if systemctl list-unit-files | grep -q '^nvgetty'; then systemctl disable --now nvgetty || true; fi
ls -l /dev/ttyTHS* || true

echo "== install to /opt/jetson-survey"
mkdir -p /data/surveys
# Readable (not writable) by everyone, so the crew can open and copy the data without sudo.
chmod 755 /data /data/surveys
# Desktop shortcut for the login user (sudo sets SUDO_USER).
U="${SUDO_USER:-}"
if [ -n "$U" ] && [ "$U" != root ]; then
  D="$(getent passwd "$U" | cut -d: -f6)/Desktop"
  if [ -d "$D" ] && [ ! -e "$D/surveys" ]; then
    ln -s /data/surveys "$D/surveys" && chown -h "$U:" "$D/surveys" && echo "Desktop link: $D/surveys"
  fi
fi
cp -r surveycam "$APP"/
[ -f /etc/surveycam.yaml ] || cp config.example.yaml /etc/surveycam.yaml
cp deploy/surveycam.service /etc/systemd/system/
systemctl daemon-reload
# Not enabled here: enable autostart by hand once the camera has run stable under the service
# (a boot-time crash loop reopening the camera is what we want to avoid).
systemctl restart surveycam
sleep 3
systemctl --no-pager status surveycam | head -15
echo
echo "Config:      /etc/surveycam.yaml (camera.type: fake | zed), then: systemctl restart surveycam"
echo "Autostart:   $(systemctl is-enabled surveycam 2>/dev/null)  (enable with: sudo systemctl enable surveycam)"
echo "Logs:        journalctl -u surveycam -f"
echo "Field page:  http://$(hostname -I | awk '{print $1}'):8080"
