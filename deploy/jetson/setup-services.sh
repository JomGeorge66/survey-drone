#!/bin/bash
# One-time (and re-runnable) Jetson service setup. Run from the repo clone as the normal user:
#
#     cd ~/ms-survey-drone && sudo ./deploy/jetson/setup-services.sh
#
# What it does:
#   1. installs mavlink-router v4 (/usr/local/bin/mavlink-routerd), built beforehand without root
#      in ~/build/mavlink-router (it builds it there itself if that is missing)
#   2. /etc/mavlink-router/main.conf: /dev/ttyTHS1 @ 921600 -> UDP 14560 (capture) + 14561 (dashboard)
#   3. /etc/surveycam.yaml: the capture service reads MAVLink from the router (udpin:127.0.0.1:14560)
#      instead of opening the UART itself (old file kept as /etc/surveycam.yaml.bak-<time>)
#   4. /etc/surveydash.yaml: a symlink to deploy/jetson/surveydash.yaml in this repo (an existing
#      file is kept as /etc/surveydash.yaml.bak-<time> and its differences are printed)
#   5. surveydash.service (runs as the normal user from the repo clone), mavlink-router.service;
#      stops the hand-started dashboard, enables both at boot, restarts surveycam
#   6. checks that everything came up
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
USR=${SUDO_USER:-}
[ -n "$USR" ] && [ "$USR" != root ] || { echo "run with sudo from your normal user, not as root"; exit 1; }
HOME_DIR=$(getent passwd "$USR" | cut -d: -f6)
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
SRC=$HOME_DIR/build/mavlink-router
STAMP=$(date +%Y%m%d-%H%M%S)

echo "== user $USR, repo $REPO"
[ -x "$REPO/dashboard/backend/.venv/bin/python" ] || { echo "no dashboard venv: see docs/jetson-setup.md"; exit 1; }
[ -f "$REPO/dashboard/frontend/dist/index.html" ] || { echo "no dashboard UI build: npm ci && npm run build in dashboard/frontend"; exit 1; }

echo "== 1. mavlink-router v4"
if [ ! -x "$SRC/build/src/mavlink-routerd" ]; then
  echo "not built yet: building as $USR in $SRC"
  sudo -u "$USR" bash -euc "
    mkdir -p '$HOME_DIR/build' && cd '$HOME_DIR/build'
    [ -d mavlink-router ] || git clone -q --branch v4 --depth 1 --recurse-submodules --shallow-submodules \
        https://github.com/mavlink-router/mavlink-router.git
    [ -x meson-venv/bin/meson ] || { python3 -m venv meson-venv && meson-venv/bin/pip install -q 'meson>=0.57,<2' ninja; }
    cd mavlink-router && PATH='$HOME_DIR/build/meson-venv/bin':\$PATH
    [ -d build ] || meson setup build . --buildtype=release
    ninja -C build"
fi
install -m 755 "$SRC/build/src/mavlink-routerd" /usr/local/bin/mavlink-routerd
/usr/local/bin/mavlink-routerd --version | head -1

echo "== 2. /etc/mavlink-router/main.conf"
mkdir -p /etc/mavlink-router
[ -f /etc/mavlink-router/main.conf ] && ! cmp -s "$HERE/mavlink-router.conf" /etc/mavlink-router/main.conf \
  && cp /etc/mavlink-router/main.conf "/etc/mavlink-router/main.conf.bak-$STAMP"
install -m 644 "$HERE/mavlink-router.conf" /etc/mavlink-router/main.conf

echo "== 3. /etc/surveycam.yaml -> udpin:127.0.0.1:14560"
if grep -qE '^\s*connection:\s*udpin:127\.0\.0\.1:14560' /etc/surveycam.yaml; then
  echo "already on the router"
else
  cp /etc/surveycam.yaml "/etc/surveycam.yaml.bak-$STAMP"
  sed -i -E 's|^(\s*connection:\s*)\S+(.*)$|\1udpin:127.0.0.1:14560  # from mavlink-router (was the UART; setup-services.sh '"$STAMP"')|' /etc/surveycam.yaml
  grep -nE '^\s*connection:' /etc/surveycam.yaml
  [ "$(grep -cE '^\s*connection:\s*udpin:127\.0\.0\.1:14560' /etc/surveycam.yaml)" -eq 1 ] \
    || { echo "edit of /etc/surveycam.yaml failed; restoring"; cp "/etc/surveycam.yaml.bak-$STAMP" /etc/surveycam.yaml; exit 1; }
fi

echo "== 4. /etc/surveydash.yaml -> $HERE/surveydash.yaml (tracked in git)"
CONF="$HERE/surveydash.yaml"
[ -f "$CONF" ] || { echo "no $CONF"; exit 1; }
if [ -L /etc/surveydash.yaml ] && [ "$(readlink -f /etc/surveydash.yaml)" = "$(readlink -f "$CONF")" ]; then
  echo "already linked"
else
  if [ -e /etc/surveydash.yaml ]; then
    cp -aL /etc/surveydash.yaml "/etc/surveydash.yaml.bak-$STAMP"
    echo "old file kept as /etc/surveydash.yaml.bak-$STAMP; settings that differ (old -> repo):"
    diff -u -I '^\s*#' -I '^\s*$' "/etc/surveydash.yaml.bak-$STAMP" "$CONF" || true
  fi
  ln -sfn "$CONF" /etc/surveydash.yaml
  echo "linked; change the repo file from now on (push from the laptop, git pull here)"
fi
grep -qE '^\s*system_id:\s*255\b' /etc/surveydash.yaml && { echo "system_id 255 is Mission Planner's"; exit 1; }

echo "== 5. services"
install -m 644 "$HERE/mavlink-router.service" /etc/systemd/system/mavlink-router.service
sed -e "s|@USER@|$USR|g" -e "s|@REPO@|$REPO|g" "$HERE/surveydash.service" > /etc/systemd/system/surveydash.service
chmod 644 /etc/systemd/system/surveydash.service
systemctl daemon-reload
# a dashboard started by hand would hold port 8000 and UDP 14561
pkill -u "$USR" -f '[p]ython -m surveydash' && sleep 2 || true
systemctl enable --now mavlink-router.service
systemctl restart surveycam.service
systemctl enable --now surveydash.service

echo "== 6. checks"
sleep 8
ok=1
for s in mavlink-router surveycam surveydash; do
  st=$(systemctl is-active "$s" || true); en=$(systemctl is-enabled "$s" || true)
  echo "$s: $st, $en at boot"; [ "$st" = active ] || ok=0
done
ss -lunp | grep -E ':1456[01]\b' || { echo "nothing listening on UDP 14560/14561"; ok=0; }
curl -fsS -o /dev/null http://127.0.0.1:8000/ && echo "dashboard UI: ok on :8000" || { echo "dashboard UI not answering"; ok=0; }
curl -fsS http://127.0.0.1:8080/camera/status | grep -q '"survey_set"' && echo "capture API: ok on :8080" \
  || { echo "capture API not answering (or old version)"; ok=0; }
if [ $ok = 1 ]; then
  echo "ALL UP. Logs: journalctl -u mavlink-router -u surveycam -u surveydash -f"
  echo "Until TELEM2 is wired the dashboard says 'No telemetry from the autopilot': expected."
else
  echo "SOMETHING IS NOT UP: journalctl -u mavlink-router -u surveycam -u surveydash -n 50"
  exit 1
fi
