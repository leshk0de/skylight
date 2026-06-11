#!/usr/bin/env bash
# Deploy the Skylight working tree to the two-Pi setup:
#   1. rsync the repo to the RECEIVER Pi (server), then build + restart skylight-server
#   2. reload the kiosk on the DISPLAY Pi via Ctrl+R (fast — no reboot)
#
# Usage:   ./scripts/deploy.sh            # full deploy (rsync + build + restart + reload)
#          ./scripts/deploy.sh --reload   # just reload the display kiosk (no rebuild)
#
# Override hosts/paths via env:
#   PI4=flycatcher  DISP=flycatcher-display  APPDIR=/home/alex/skylight
set -euo pipefail

PI4="${PI4:-flycatcher}"               # receiver / server Pi
DISP="${DISP:-flycatcher-display}"     # projector / kiosk Pi
APPDIR="${APPDIR:-/home/alex/skylight}"
SSH="ssh -o ConnectTimeout=12 -o StrictHostKeyChecking=accept-new"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

reload_kiosk() {
  echo "==> reload kiosk on $DISP (Ctrl+R, no reboot)"
  # shellcheck disable=SC2029
  $SSH "$DISP" '
    export XDG_RUNTIME_DIR=/run/user/$(id -u) WAYLAND_DISPLAY=wayland-0
    if command -v wtype >/dev/null && pgrep -f "chromium.*--app" >/dev/null; then
      wtype -M ctrl -k r -m ctrl && echo "    sent Ctrl+R"
    else
      echo "    kiosk not running or wtype missing — run: sudo reboot   on $DISP to recover"
    fi
  ' || true
}

if [ "${1:-}" = "--reload" ]; then
  reload_kiosk
  echo "==> done (reload only)."
  exit 0
fi

echo "==> rsync  $REPO  ->  $PI4:$APPDIR"
rsync -az --delete \
  --exclude node_modules --exclude dist --exclude .git \
  --exclude server/data --exclude data --exclude docs/superpowers \
  -e "$SSH" "$REPO/" "$PI4:$APPDIR/"

echo "==> build + restart server on $PI4"
# shellcheck disable=SC2029
$SSH "$PI4" "
  set -e
  cd '$APPDIR'
  export CI=true COREPACK_ENABLE_DOWNLOAD_PROMPT=0
  pnpm install
  pnpm build
  sudo systemctl restart skylight-server
"

printf "==> waiting for server"
for _ in $(seq 1 25); do
  if $SSH "$PI4" 'curl -fsS http://localhost:3000/api/health >/dev/null 2>&1'; then printf " up\n"; break; fi
  printf "."; sleep 2
done

reload_kiosk

echo "==> done.  display http://$PI4:3000/  ·  health: run 'skylight-health' on $DISP"
