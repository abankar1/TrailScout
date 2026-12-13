#!/usr/bin/env bash
# Deploy TrailScout's release branch on the server: fetch it, install requirements,
# restart the app and check its health. If the new version doesn't come up, go back
# to the commit that was running.
#
#   sudo /opt/trailscout/deploy.sh               deploy now
#   sudo /opt/trailscout/deploy.sh --if-changed  only if release moved (the timer)
#
# Install as /opt/trailscout/deploy.sh, owned by root, mode 700.
set -euo pipefail

APP=/opt/trailscout
VENV=$APP/venv
HEALTH=http://127.0.0.1:8080/healthz

cd "$APP/repo"
git fetch -q origin release
current=$(git rev-parse HEAD)
target=$(git rev-parse origin/release)
if [[ "${1:-}" == "--if-changed" && "$current" == "$target" ]]; then
  exit 0
fi

install_and_restart() {
  git reset -q --hard "$1"
  "$VENV/bin/pip" install -q --disable-pip-version-check -r requirements.txt
  "$VENV/bin/python" -m compileall -q main.py trailscout   # the app can't write its own .pyc
  systemctl restart trailscout
}

healthy() {
  for _ in $(seq 1 45); do
    curl -fsS -o /dev/null "$HEALTH" && return 0
    sleep 2
  done
  return 1
}

install_and_restart "$target"
if healthy; then
  echo "TrailScout is running $(git log --oneline -1)"
  exit 0
fi
echo "$(git log --oneline -1) failed its health check; going back to ${current:0:7}" >&2
install_and_restart "$current"
healthy && echo "Back on $(git log --oneline -1)" >&2
exit 1
