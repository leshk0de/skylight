# Display Pi (`flycatcher-display`) — ATC radio subsystem

The inside Pi (3B) runs the Chromium kiosk pointed at `http://flycatcher:3000`
**and** streams live KSFO ATC audio to the projector over HDMI. The kiosk is the
Skylight web app (deployed via the main `deploy.sh`); the files here are the ATC
audio subsystem, which lives only on the display Pi.

## Files

- `atc_radio.py` — LiveATC scraper + mpv player. Discovers feed URLs once at boot
  (browser headers; LiveATC 403s default agents), plays via mpv, switchable with
  the projector remote over HDMI-CEC. `show_osd()` posts the active feed to the
  Skylight server (`POST /api/config {"atcFeed": ...}`) so the projector shows it
  bottom-left.
- `atc-radio.service` — systemd **user** service (needs `loginctl enable-linger alex`).
- `skylight-health.sh` — on-Pi health check (HDMI/kiosk/server/radio/audio/temp).

## Deploy

From the repo root: `./scripts/deploy.sh --atc` — rsyncs these to the display Pi,
`daemon-reload`, restarts `atc-radio`, and prints the HDMI PCM status.

## Audio routing (the fix — 2026-06-10)

Two bugs made HDMI audio "flaky":

1. **Routing.** mpv was on `--audio-device=pipewire`, which fell back to the unused
   3.5 mm jack — PipeWire builds no HDMI sink because the projector's EDID
   handshakes late at boot (`vc4hdmi` comes up with no ELD). Fix: route mpv
   straight to ALSA, bypassing PipeWire:
   `--audio-device=alsa/plughw:CARD=vc4hdmi,DEV=0` (set in `atc-radio.service`).
2. **Stream never opened.** `--stream-lavf-o=reconnect=1:...:...` used colon
   separators; mpv wants commas. ffmpeg rejected it, mpv looped through the slow
   yt-dlp fallback and exited. Fix (in `atc_radio.py` `_spawn()`):
   `--stream-lavf-o=reconnect=1,reconnect_streamed=1,reconnect_delay_max=5`.

**Verify:** `cat /proc/asound/card0/pcm0p/sub0/status` → `RUNNING` (not `closed`),
and `pgrep mpv` stays one stable PID (no restart loop). Tone test:
`speaker-test -D plughw:0 -c 2 -t sine -f 440`.

Packages: `mpv cec-utils libnotify-bin mako-notifier python3-{requests,bs4,gpiozero,brotli}`.
