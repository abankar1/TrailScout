#!/usr/bin/env bash
# One-time setup of TrailScout's public website on a Linux server with systemd, Python 3.12,
# git and Caddy. Run as root from this folder: sudo ./setup.sh
# Then put trailscout.caddy in Caddy's config, and the key for agent mode, if any, in
# /etc/trailscout/trailscout.env (docs/hosting.md, "Run on your own server").
set -euo pipefail
SRC=$(cd "$(dirname "$0")" && pwd)
APP=/opt/trailscout

id trailscout >/dev/null 2>&1 || useradd --system --home-dir $APP/data --no-create-home --shell /usr/sbin/nologin trailscout
install -d -o root -g trailscout -m 750 $APP
install -d -o trailscout -g trailscout -m 700 $APP/data $APP/data/cache
[ -d $APP/repo/.git ] || git clone -q --branch release --single-branch https://github.com/abankar1/TrailScout.git $APP/repo
[ -x $APP/venv/bin/python ] || python3.12 -m venv $APP/venv
$APP/venv/bin/pip install -q --disable-pip-version-check --upgrade pip
echo "Installing requirements (a few minutes on one core)..."
$APP/venv/bin/pip install -q --disable-pip-version-check -r $APP/repo/requirements.txt
$APP/venv/bin/python -m compileall -q $APP/repo/main.py $APP/repo/trailscout

install -d -o root -g root -m 755 /etc/trailscout
[ -f /etc/trailscout/trailscout.env ] || install -o root -g root -m 600 "$SRC/trailscout.env.example" /etc/trailscout/trailscout.env
install -o root -g root -m 700 "$SRC/deploy.sh" $APP/deploy.sh
install -o root -g root -m 644 "$SRC/trailscout.service" "$SRC/trailscout-deploy.service" "$SRC/trailscout-deploy.timer" /etc/systemd/system/
restorecon -R /etc/systemd/system/trailscout* /etc/trailscout $APP/deploy.sh 2>/dev/null || true
systemctl daemon-reload
systemctl enable --now trailscout.service
for _ in $(seq 1 45); do curl -fsS -o /dev/null http://127.0.0.1:8080/healthz && break; sleep 2; done
curl -fsS http://127.0.0.1:8080/healthz && echo
systemctl enable --now trailscout-deploy.timer
echo "TrailScout is running $(git -C $APP/repo log --oneline -1)"
