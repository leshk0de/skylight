#!/usr/bin/env python3
"""
atc_radio.py — Stream live KSFO (SFO) ATC audio to HDMI on a Raspberry Pi.

Discovery policy: LiveATC is scraped/resolved ONCE at startup (Resolver.refresh)
and the resulting stream URLs are cached. The player reconnects after a drop
using the cached URL — it never re-scrapes on its own. Re-scrape only on an
explicit trigger: SIGHUP, the keyboard 'r', or `echo refresh > /run/atc-radio.ctl`.

Controls: projector remote via HDMI-CEC (LEFT/RIGHT), GPIO buttons, control FIFO,
or keyboard. The active feed is shown on screen as a toast (needs mako).
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import random
import re
import select
import signal
import stat
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import requests
try:
    from bs4 import BeautifulSoup
except ImportError:                       # discovery falls back to known mounts
    BeautifulSoup = None

LOG = logging.getLogger("atc")

# --- rotating button/remote log ------------------------------------------------
# Every CEC key event (and feed switch) is logged here so remote behaviour can be
# inspected after the fact (the systemd user journal isn't persisted on this Pi).
BUTTON_LOG_PATH = os.path.expanduser(os.environ.get("ATC_BUTTON_LOG", "~/atc/buttons.log"))
BTN = logging.getLogger("atc.buttons")


def _init_button_log() -> None:
    BTN.setLevel(logging.INFO)
    BTN.propagate = False
    try:
        os.makedirs(os.path.dirname(BUTTON_LOG_PATH), exist_ok=True)
        h = logging.handlers.RotatingFileHandler(
            BUTTON_LOG_PATH, maxBytes=256 * 1024, backupCount=5)
        h.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        BTN.addHandler(h)
    except OSError as e:                       # fall back to main log if unwritable
        LOG.warning("button log unavailable (%s); using main log", e)
        BTN.addHandler(logging.StreamHandler())

# --- look like a real Chrome user (LiveATC 403s default agents) ---------------
CHROME = "137.0.0.0"
UA = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      f"(KHTML, like Gecko) Chrome/{CHROME} Safari/537.36")
BROWSER_HEADERS = {
    "User-Agent": UA,
    "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
               "image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7"),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",        # br needs python3-brotli
    "Sec-Ch-Ua": '"Google Chrome";v="137", "Chromium";v="137", "Not/A)Brand";v="24"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"Windows"',
    "Upgrade-Insecure-Requests": "1",
    "Connection": "keep-alive",
    "DNT": "1",
}

ICAO = "KSFO"
HOME_URL = "https://www.liveatc.net/"
SEARCH_URL = "https://www.liveatc.net/search/?icao={icao}"
PLAY_URL = "https://www.liveatc.net/play/{mount}.pls"
PLS_FILE_RE = re.compile(r"^File\d+\s*=\s*(.+)$", re.I)   # anchored .pls entry


@dataclass(frozen=True)
class Feed:
    key: str
    label: str
    keywords: tuple
    fallback_mount: str


FEEDS = (
    Feed("tower",    "SFO Tower",    ("tower", "twr"),                           "ksfo_twr"),
    Feed("ground",   "SFO Ground",   ("ground", "gnd"),                          "ksfo_gnd"),
    Feed("approach", "SFO Approach", ("approach", "norcal", "departure", "app"), "ksfo_app"),
)
DIGIT = {"1": FEEDS[0], "2": FEEDS[1], "3": FEEDS[2]}
BY_NAME = {f.key: f for f in FEEDS}


SKYLIGHT_URL = os.environ.get("SKYLIGHT_SERVER", "http://flycatcher:3000")


def _post_atc_feed(label: str) -> None:
    try:
        requests.post(f"{SKYLIGHT_URL}/api/config", json={"atcFeed": label}, timeout=2)
    except Exception:
        pass


def show_osd(feed: Feed) -> None:
    """Toast the active feed on screen (mako) AND push it to the Skylight server
    so the projector shows the active feed bottom-left.

    The server POST is fired on a daemon thread: it can take a couple of seconds,
    and show_osd runs inside the CEC reader thread — a synchronous POST would stall
    feed-switching and make the projector remote feel dead."""
    try:
        subprocess.run(["notify-send", "-t", "4000", "-u", "low", "-a", "ATC",
                        "ATC", feed.label],
                       check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass
    threading.Thread(target=_post_atc_feed, args=(feed.label,), daemon=True).start()


class Resolver:
    """
    Resolves live stream URLs by scraping LiveATC like a real browser.
    Call refresh() to (re)scrape; cached_url() returns the last resolved URL with
    NO network access — that's what the player uses on every (re)connect.
    """

    def __init__(self, icao: str = ICAO):
        self.icao = icao
        self._mounts: dict[str, str] = {}     # feed.key -> mount (from discovery)
        self._urls: dict[str, str] = {}       # feed.key -> resolved stream URL (cache)
        self._warmed = False
        self._sess = requests.Session()
        self._sess.headers.update(BROWSER_HEADERS)

    # --- public API ----------------------------------------------------------
    def refresh(self) -> int:
        """Scrape + resolve every feed once. Returns how many resolved."""
        self._discover()
        for feed in FEEDS:
            mount = self._mounts.get(feed.key, feed.fallback_mount)
            url = self._resolve_pls(mount)
            if url:
                self._urls[feed.key] = url
        LOG.info("refresh: resolved %d/%d feeds %s",
                 len(self._urls), len(FEEDS), self._urls)
        return len(self._urls)

    def cached_url(self, feed: Feed) -> Optional[str]:
        return self._urls.get(feed.key)

    def have_any(self) -> bool:
        return bool(self._urls)

    # --- browser-like fetching ----------------------------------------------
    def _get(self, url: str, referer: Optional[str] = None, dest: str = "document"):
        h = {
            "Sec-Fetch-Dest": dest,
            "Sec-Fetch-Mode": "navigate" if dest == "document" else "no-cors",
            "Sec-Fetch-Site": "same-origin" if referer else "none",
        }
        if referer:
            h["Referer"] = referer
        else:
            h["Sec-Fetch-User"] = "?1"
        r = self._sess.get(url, headers=h, timeout=15)   # raises on network failure
        time.sleep(random.uniform(0.3, 1.1))             # human pacing — only after a real response
        return r

    def _warmup(self) -> None:
        if self._warmed:
            return
        try:
            self._get(HOME_URL)                       # first visit sets cookies
            self._warmed = True
        except Exception as e:
            LOG.debug("warmup failed: %s", e)

    def _discover(self) -> None:
        if BeautifulSoup is None:
            return
        self._warmup()
        search = SEARCH_URL.format(icao=self.icao)
        try:
            r = self._get(search, referer=HOME_URL)
            r.raise_for_status()
        except Exception as e:
            LOG.warning("discovery failed (%s) — using fallback mounts", e)
            return
        soup = BeautifulSoup(r.text, "html.parser")
        found: dict[str, str] = {}
        for a in soup.find_all("a", href=True):
            m = re.search(r"/play/([a-z0-9_]+)\.pls", a["href"], re.I)
            if not m:
                continue
            mount = m.group(1).lower()
            row = a.find_parent("tr") or a.find_parent("table") or a.parent
            ctx = ((row.get_text(" ", strip=True) if row else "") + " " + mount).lower()
            for feed in FEEDS:
                if feed.key not in found and any(k in ctx for k in feed.keywords):
                    found[feed.key] = mount
                    break
        if found:
            self._mounts.update(found)
            LOG.info("discovered mounts: %s", self._mounts)

    def _resolve_pls(self, mount: str) -> Optional[str]:
        url = PLAY_URL.format(mount=mount)
        try:
            r = self._get(url, referer=SEARCH_URL.format(icao=self.icao), dest="empty")
            r.raise_for_status()
        except Exception as e:
            LOG.error("playlist fetch failed %s: %s", url, e)
            return None
        for line in r.text.splitlines():
            line = line.strip()
            m = PLS_FILE_RE.match(line)               # .pls: FileN=<url> (anchored)
            if m:
                return m.group(1).strip()
            if line.startswith("http"):               # .m3u: bare url line
                return line
        LOG.error("no stream url in %s", url)
        return None


class Player:
    """
    mpv-backed player; a supervisor thread reconnects using the CACHED url (no
    scraping). All access to _feed/_proc is serialized under _lock; _wake nudges
    the supervisor so switches are prompt.
    """

    def __init__(self, resolver: Resolver, audio_device: Optional[str] = None,
                 osd: Callable[[Feed], None] = show_osd):
        self.resolver = resolver
        self.audio_device = audio_device
        self.osd = osd
        self._feed: Optional[Feed] = None
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._supervise, daemon=True).start()

    def play(self, feed: Feed) -> None:
        with self._lock:
            self._feed = feed
            self._kill_locked()
        self.osd(feed)
        self._wake.set()

    def replay(self) -> None:
        """Reconnect the current feed (e.g. after a refresh picked a new mirror)."""
        with self._lock:
            self._kill_locked()
        self._wake.set()

    def _spawn(self, url: str) -> subprocess.Popen:
        cmd = ["mpv", "--no-video", "--no-terminal", "--really-quiet", "--cache=yes",
               "--stream-lavf-o=reconnect=1,reconnect_streamed=1,reconnect_delay_max=5"]
        if self.audio_device:
            cmd.append(f"--audio-device={self.audio_device}")
        cmd.append(url)
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _kill_locked(self) -> None:
        """Terminate the current mpv. Caller MUST hold self._lock."""
        p, self._proc = self._proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()

    def _supervise(self) -> None:
        backoff = 2
        while not self._stop.is_set():
            with self._lock:
                feed = self._feed
                alive = self._proc is not None and self._proc.poll() is None
            if feed is None or alive:
                self._wake.wait(0.5)
                self._wake.clear()
                continue
            url = self.resolver.cached_url(feed)         # cache only — never scrapes
            if not url:
                LOG.warning("feed %s not resolved; trigger a refresh (SIGHUP) to scrape",
                            feed.label)
                self._wake.wait(3)
                self._wake.clear()
                continue
            started = None
            with self._lock:                             # spawn + adopt atomically
                if self._feed is feed and not (self._proc and self._proc.poll() is None):
                    try:
                        self._proc = self._spawn(url)
                        started = self._proc
                    except FileNotFoundError:
                        LOG.error("mpv missing — sudo apt install -y mpv")
                        self._stop.set()
                        break
            if started is None:                          # feed changed mid-flight; re-loop
                continue
            LOG.info("playing %s: %s", feed.label, url)
            time.sleep(1.0)                              # let it come up
            with self._lock:
                died = self._proc is started and started.poll() is not None
            if died:                                     # stale mirror / network issue
                LOG.warning("stream %s ended quickly, retry in %ss", feed.label, backoff)
                self._wake.wait(backoff)
                self._wake.clear()
                backoff = min(backoff * 2, 30)
            else:
                backoff = 2
        with self._lock:
            self._kill_locked()

    def shutdown(self) -> None:
        self._stop.set()
        self._wake.set()
        with self._lock:
            self._kill_locked()


# --- control front-ends (all cooperatively stop on the shared `stop` event) ---

class CecController:
    """Projector remote over HDMI-CEC: LEFT = previous feed, RIGHT = next."""
    def __init__(self, on_select, on_quit, on_refresh=None, stop=None,
                 feeds=FEEDS, debounce_s=0.4):
        self.on_select, self.on_quit, self.on_refresh = on_select, on_quit, on_refresh
        self.stop = stop or threading.Event()
        self.feeds = list(feeds)
        self.idx = 0
        self.debounce_s = debounce_s
        self._last = 0.0

    def _step(self, delta: int) -> None:
        now = time.monotonic()
        if now - self._last < self.debounce_s:        # ignore key-repeat bursts
            BTN.info("%s ignored (debounce %.2fs)", "RIGHT" if delta > 0 else "LEFT",
                     self.debounce_s)
            return
        self._last = now
        self.idx = (self.idx + delta) % len(self.feeds)
        feed = self.feeds[self.idx]
        BTN.info("SWITCH %s -> %s", "RIGHT" if delta > 0 else "LEFT", feed.label)
        self.on_select(feed)

    def run(self) -> None:
        proc = subprocess.Popen(["cec-client", "-d", "8", "-t", "p"],
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, bufsize=1)
        LOG.info("CEC ready — LEFT/RIGHT on the projector remote switch feeds")
        BTN.info("CEC reader started (LEFT/RIGHT switch feeds)")
        try:
            while not self.stop.is_set():
                r, _, _ = select.select([proc.stdout], [], [], 0.5)
                if not r:
                    if proc.poll() is not None:       # cec-client died
                        BTN.info("cec-client exited (code %s)", proc.poll())
                        break
                    continue
                line = proc.stdout.readline()
                if not line:
                    break
                low = line.lower()
                # Log every key / user-control event the projector actually sends,
                # so we can see what (if anything) the remote delivers over CEC.
                if any(t in low for t in ("key pressed", "key released", ":44:", ":45:")):
                    BTN.info("cec| %s", line.strip())
                if "key pressed: left" in low or ":44:03" in low:
                    self._step(-1)
                elif "key pressed: right" in low or ":44:04" in low:
                    self._step(+1)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        self.on_quit()


class KeyboardController:
    """Interactive (needs a TTY): 1/2/3 switch, r refresh, q quits."""
    def __init__(self, on_select, on_quit, on_refresh=None, stop=None):
        self.on_select, self.on_quit, self.on_refresh = on_select, on_quit, on_refresh
        self.stop = stop or threading.Event()

    def run(self) -> None:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        print("Controls:  [1] Tower  [2] Ground  [3] Approach  [r] Refresh  [q] Quit")
        try:
            tty.setcbreak(fd)
            while not self.stop.is_set():
                r, _, _ = select.select([sys.stdin], [], [], 0.5)
                if not r:
                    continue
                ch = sys.stdin.read(1)
                if ch in DIGIT:
                    self.on_select(DIGIT[ch])
                elif ch == "r" and self.on_refresh:
                    self.on_refresh()
                elif ch in ("q", "\x03", "\x04"):
                    break
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        self.on_quit()


class GpioController:
    """Physical buttons via gpiozero. Wire each button BCM pin -> GND."""
    PIN_MAP = {17: "tower", 27: "ground", 22: "approach"}
    REFRESH_PIN = 23                                  # optional refresh button

    def __init__(self, on_select, on_quit, on_refresh=None, stop=None):
        self.on_select, self.on_quit, self.on_refresh = on_select, on_quit, on_refresh
        self.stop = stop or threading.Event()
        self._buttons = []

    def run(self) -> None:
        from gpiozero import Button
        for pin, name in self.PIN_MAP.items():
            b = Button(pin, pull_up=True, bounce_time=0.05)
            b.when_pressed = (lambda f=BY_NAME[name]: self.on_select(f))
            self._buttons.append(b)
        if self.on_refresh:
            rb = Button(self.REFRESH_PIN, pull_up=True, bounce_time=0.05)
            rb.when_pressed = self.on_refresh
            self._buttons.append(rb)
        LOG.info("GPIO ready: %s refresh=%s", self.PIN_MAP, self.REFRESH_PIN)
        self.stop.wait()                              # returns only when shutdown() fires
        self.on_quit()


class FifoController:
    """Headless: echo tower|ground|approach|refresh|quit > /run/atc-radio.ctl"""
    PATH = "/run/atc-radio.ctl"

    def __init__(self, on_select, on_quit, on_refresh=None, stop=None):
        self.on_select, self.on_quit, self.on_refresh = on_select, on_quit, on_refresh
        self.stop = stop or threading.Event()

    def run(self) -> None:
        if os.path.exists(self.PATH) and not stat.S_ISFIFO(os.stat(self.PATH).st_mode):
            os.unlink(self.PATH)                      # stale regular file -> remove
        if not os.path.exists(self.PATH):
            os.mkfifo(self.PATH, 0o666)
        LOG.info("FIFO ready: echo tower|ground|approach|refresh > %s", self.PATH)
        fd = os.open(self.PATH, os.O_RDWR)            # O_RDWR keeps a writer -> reads block, no EOF spin
        try:
            while not self.stop.is_set():
                r, _, _ = select.select([fd], [], [], 0.5)
                if not r:
                    continue
                for cmd in os.read(fd, 4096).decode(errors="ignore").split():
                    cmd = cmd.strip().lower()
                    if cmd in BY_NAME:
                        self.on_select(BY_NAME[cmd])
                    elif cmd == "refresh" and self.on_refresh:
                        self.on_refresh()
                    elif cmd in ("quit", "stop"):
                        self.stop.set()
        finally:
            os.close(fd)
            try:
                os.unlink(self.PATH)
            except OSError:
                pass
        self.on_quit()


CONTROLLERS = {"cec": CecController, "keyboard": KeyboardController,
               "gpio": GpioController, "fifo": FifoController}


def main() -> None:
    ap = argparse.ArgumentParser(description="Stream KSFO ATC audio to HDMI")
    ap.add_argument("--control", choices=CONTROLLERS, default="cec")
    ap.add_argument("--feed", choices=[f.key for f in FEEDS], default="tower")
    ap.add_argument("--audio-device", default=os.environ.get("ATC_AUDIO_DEVICE"),
                    help="mpv --audio-device; omit to use the default sink (set it to HDMI)")
    ap.add_argument("--no-osd", action="store_true")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    _init_button_log()
    BTN.info("=== atc_radio start (control=%s, feed=%s) ===", args.control, args.feed)

    resolver = Resolver()
    player = Player(resolver, audio_device=args.audio_device,
                    osd=(lambda _f: None) if args.no_osd else show_osd)

    # --- scrape ONCE at boot, retrying while the network comes up ------------
    for attempt in range(1, 21):
        if resolver.refresh():
            break
        wait = min(3 * attempt, 20)
        LOG.warning("no feeds resolved (attempt %d) — network warming up? retry %ss",
                    attempt, wait)
        time.sleep(wait)
    else:
        # Exhausted retries with nothing resolved: exit non-zero so systemd
        # restarts the unit once the network is actually up (Restart=always).
        LOG.error("could not resolve any feed after 20 attempts — exiting for restart")
        sys.exit(1)

    player.play(BY_NAME[args.feed])

    stop = threading.Event()

    def shutdown(*_):
        LOG.info("shutting down")
        stop.set()
        player.shutdown()

    def trigger_refresh(*_):
        LOG.info("refresh triggered")
        resolver.refresh()
        player.replay()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGHUP, trigger_refresh)    # explicit re-scrape trigger

    controller = CONTROLLERS[args.control](
        on_select=player.play, on_quit=shutdown, on_refresh=trigger_refresh, stop=stop)
    try:
        controller.run()
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()


if __name__ == "__main__":
    main()
