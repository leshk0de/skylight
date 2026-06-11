#!/usr/bin/env bash
# Skylight dashboard-Pi health check. Run on flycatcher-display:  ~/skylight-health.sh
# Checks the display kiosk, the data feed from the Pi 4 receiver, ATC audio, and system stats.

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"
PI4="${PI4:-flycatcher}"   # the receiver/server Pi

g="\033[32m"; r="\033[31m"; y="\033[33m"; b="\033[1m"; z="\033[0m"
ok()   { printf "  ${g}OK${z}   %s\n" "$1"; }
bad()  { printf "  ${r}FAIL${z} %s\n" "$1"; }
warn() { printf "  ${y}WARN${z} %s\n" "$1"; }
hdr()  { printf "\n${b}%s${z}\n" "$1"; }

printf "${b}== Skylight dashboard health ==${z}\n"
printf "host %s · up %s · %s\n" "$(hostname)" "$(uptime -p | sed 's/up //')" "$(date '+%a %H:%M:%S')"

hdr "Display / kiosk"
hdmi=""
for c in /sys/class/drm/card*/card*-HDMI-A-*/status; do
  [ "$(cat "$c" 2>/dev/null)" = connected ] && hdmi="$(echo "$c" | grep -oE 'HDMI-A-[0-9]')"
done
[ -n "$hdmi" ] && ok "HDMI connected ($hdmi)" || bad "no HDMI display connected"
pgrep -x labwc >/dev/null && ok "labwc compositor running" || bad "labwc compositor NOT running"
n=$(pgrep -fc chromium 2>/dev/null || echo 0)
url=$(pgrep -af chromium 2>/dev/null | grep -o 'app=http[^ ]*' | head -1)
if [ "${n:-0}" -ge 6 ]; then ok "kiosk Chromium running ($n procs)  ${url#app=}"
elif [ "${n:-0}" -gt 0 ]; then warn "Chromium starting/stuck ($n procs) — reboot if it won't paint"
else bad "kiosk Chromium NOT running"; fi
if command -v grim >/dev/null 2>&1; then
  grim /tmp/.health.png 2>/dev/null
  sz=$(wc -c < /tmp/.health.png 2>/dev/null || echo 0); rm -f /tmp/.health.png
  if   [ "$sz" -gt 1500000 ]; then warn "screen shows the DESKTOP, not the render (${sz}B) — kiosk not painting"
  elif [ "$sz" -gt 40000 ];   then ok   "screen shows the render (${sz}B)"
  elif [ "$sz" -gt 0 ];       then warn "screen looks blank/white (${sz}B)"
  else warn "could not capture the screen"; fi
fi

hdr "Data feed (Pi 4 = $PI4)"
code=$(curl -s -o /dev/null -w "%{http_code}" --connect-timeout 5 "http://$PI4:3000/api/health" 2>/dev/null)
if [ "$code" = 200 ]; then ok "server reachable  http://$PI4:3000"
else bad "server unreachable (http $code) — is the Pi 4 / network up?"; fi
msg=$(curl -s --connect-timeout 5 "http://$PI4:3000/api/status" 2>/dev/null | grep -o '"message":"[^"]*"' | sed 's/"message"://; s/"//g')
cnt=$(curl -s --connect-timeout 5 "http://$PI4:3000/api/status" 2>/dev/null | grep -o '"count":[0-9]*' | grep -o '[0-9]*')
[ -n "$msg$cnt" ] && ok "aircraft: ${cnt:-?}  (${msg:-?})"
rmsg=$(curl -s --connect-timeout 5 "http://$PI4:8080/data/aircraft.json" 2>/dev/null | grep -o '"messages" : [0-9]*' | grep -o '[0-9]*$')
[ -n "$rmsg" ] && ok "radio decoder up (:8080, messages=$rmsg)" || warn "radio decoder (:8080) not reachable"

hdr "ATC audio (deferred/flaky)"
a=$(systemctl --user is-active atc-radio 2>/dev/null)
[ "$a" = active ] && ok "atc-radio service active" || warn "atc-radio service: ${a:-inactive}"
pgrep -x mpv >/dev/null && ok "mpv player running" || warn "mpv not running"
if wpctl status 2>/dev/null | grep '\*' | grep -qi hdmi; then ok "default audio sink = HDMI"
else warn "default audio sink is NOT HDMI (audio likely silent — see fix task)"; fi
pgrep -x mako >/dev/null && ok "mako on-screen toasts running" || warn "mako not running"

hdr "System"
t=$(cat /sys/class/thermal/thermal_zone0/temp 2>/dev/null); t=$(( ${t:-0} / 1000 ))
printf "  CPU %s°C · mem %s · disk %s · load%s\n" \
  "$t" "$(free -h | awk '/Mem/{print $3"/"$2}')" "$(df -h / | awk 'NR==2{print $4" free ("$5" used)"}')" \
  "$(cut -d' ' -f1-3 /proc/loadavg | sed 's/^/ /')"
echo
