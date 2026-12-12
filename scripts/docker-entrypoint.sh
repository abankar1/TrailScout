#!/bin/sh
# Starts the site in the container as the unprivileged "scout" user. A mounted volume
# (Fly's /data) comes up owned by root, so give scout its cache folder first.
set -e
if [ "$(id -u)" = "0" ]; then
  mkdir -p "${TRAIL_SCOUT_CACHE_DIR:-/data/cache}"
  chown -R scout:scout "$(dirname "${TRAIL_SCOUT_CACHE_DIR:-/data/cache}")"
  # setpriv keeps root's HOME; CrewAI writes a small data folder under $HOME at import.
  export HOME=/home/scout
  exec setpriv --reuid=scout --regid=scout --init-groups "$@"
fi
exec "$@"
