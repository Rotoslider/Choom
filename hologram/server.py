#!/usr/bin/env python3
"""Local server for the Portrait hologram pages.

Serves the pages, the device calibration and a /log sink for page telemetry. It also:
- reads the Portrait's own buttons straight from their input device and claims them
  exclusively, so GNOME stops treating them as media keys;
- follows the Choom app's hologram feed on the Mac (who is talking, her reply as sentences);
- proxies speech requests to the Choom app's /api/tts, so the page gets each Choom's voice.
Buttons and Choom activity reach the page over /events.
"""
import argparse
import base64
import collections
import fcntl
import json
import os
import posixpath
import queue
import socket
import re
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import base64
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "tools"))
import closet  # noqa: E402

PORTRAITS = HERE / "portraits"
def find_calibration():
    """The Portrait's calibration, copied from its own USB drive into calibration/ as <serial>_visual.json
    (one Portrait; with several, HOLOGRAM_CALIBRATION names the file)."""
    named = os.environ.get("HOLOGRAM_CALIBRATION")
    if named:
        return Path(named)
    found = sorted((HERE / "calibration").glob("*_visual.json")) or sorted((HERE / "calibration").glob("*.json"))
    return found[0] if found else HERE / "calibration" / "visual.json"


CALIBRATION = find_calibration()
LOG = HERE / "telemetry.log"
LOG_MAX_BYTES = 50_000_000
log_lock = threading.Lock()
latest = {}
received_at = {}  # kind -> when the page last posted it
heartbeat_now = threading.Event()  # set when the page's voice flips, to send the heartbeat at once
CHOOM_URL = os.environ.get("CHOOM_URL", "http://donnys-mac-studio-3.local:3000")
# Home Assistant access for presence, kept outside the repo: ha_url (e.g. http://homeassistant:8123),
# ha_token (a long-lived access token) and optionally presence.json.
HA_CONFIG = Path(os.environ.get("HOLOGRAM_CONFIG", Path.home() / ".config" / "choom-hologram"))

# --- Portrait buttons --------------------------------------------------------------------
DEVICE_NAME = "Looking Glass Looking Glass Portrait Consumer Control"
BUTTONS = {165: "top", 163: "middle", 164: "bottom"}  # KEY_PREVIOUSSONG, KEY_NEXTSONG, KEY_PLAYPAUSE
EV_KEY = 1
EVIOCGRAB = 0x40044590
INPUT_EVENT = struct.Struct("llHHi")  # struct input_event on 64-bit Linux

clients = set()
clients_lock = threading.Lock()
buttons = {"state": "starting"}


_last_wake = 0.0


def gnome(dest, path, method, *args):
    """One call to GNOME over D-Bus: its answer as text, "" if it didn't answer."""
    try:
        return subprocess.run(["gdbus", "call", "--session", "--dest", dest, "--object-path", path,
                               "--method", method, *args], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return ""


def screens_dark():
    """True while GNOME's screen shield is up (the screens blanked), None if GNOME didn't answer."""
    out = gnome("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver.GetActive")
    return "true" in out if out else None


def wake_screen(why):
    """GNOME blanks every monitor after idle, the Portrait included. Only Donny wakes them: the camera
    seeing him (screen_watch), "OK Eve" at the tower, or a Portrait button press (GNOME never sees those
    presses: we claim the device). A Choom starting to talk used to wake them too, and a room the girls opened at 2:47 am lit
    the desk until morning (2026-10-15)."""
    global _last_wake
    if time.time() - _last_wake < 10:
        return
    _last_wake = time.time()
    dark = screens_dark()
    gnome("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver.SetActive", "false")
    off = not dark and monitors_off()
    if off:
        subprocess.run(["xset", "dpms", "force", "on"], capture_output=True, timeout=5)
    if dark or off:
        log_entry({"kind": "screens", "on": True, "why": why, **({"dpms": True} if off else {})})


def monitors_off():
    """True if the monitors are powered down with GNOME's shield down (it went dark that way at night)."""
    try:
        state = subprocess.run(["xset", "q"], capture_output=True, text=True, timeout=5).stdout
        return "DPMS is Enabled" in state and "Monitor is On" not in state
    except Exception:
        return False


CLIENT_BACKLOG_MAX = 5000  # events waiting for one page; past this it isn't reading (see page_watch)
deaf_test_until = [0.0]    # /control {"deafTest": s}: the page's feed held until then (testing page_watch)


def broadcast(event):
    data = json.dumps(event)
    with clients_lock:
        for q in list(clients):
            if q.qsize() < CLIENT_BACKLOG_MAX:  # a page that stopped reading doesn't grow without end
                q.put(data)


def find_button_device():
    for name_file in Path("/sys/class/input").glob("event*/device/name"):
        try:
            if name_file.read_text().strip() == DEVICE_NAME:
                return Path("/dev/input") / name_file.parent.parent.name
        except OSError:
            continue
    return None


def read_buttons():
    """Retry forever, so unplugging the Portrait or adding the udev rule later just works."""
    while True:
        device = find_button_device()
        if device is None:
            buttons.update(state="not found", device=None)
            time.sleep(5)
            continue
        try:
            fd = os.open(device, os.O_RDONLY)
        except PermissionError:
            buttons.update(state="no permission (udev rule not installed)", device=str(device))
            time.sleep(5)
            continue
        try:
            try:
                fcntl.ioctl(fd, EVIOCGRAB, 1)
                buttons.update(state="claimed", device=str(device))
            except OSError:
                buttons.update(state="reading (not exclusive)", device=str(device))
            while True:
                data = os.read(fd, INPUT_EVENT.size * 16)
                for offset in range(0, len(data) - INPUT_EVENT.size + 1, INPUT_EVENT.size):
                    _sec, _usec, etype, code, value = INPUT_EVENT.unpack_from(data, offset)
                    if etype == EV_KEY and code in BUTTONS and value in (0, 1):
                        if value == 1:
                            wake_screen("button")
                        broadcast({"type": "button", "button": BUTTONS[code],
                                   "action": "press" if value else "release"})
        except OSError:
            buttons.update(state="lost")
        finally:
            os.close(fd)
        time.sleep(2)


# --- Choom app feed -------------------------------------------------------------------------
choom_feed = {"state": "starting", "url": CHOOM_URL}
app_mute = {}  # the Choom app's mute as last heard: {"muted": bool}, replayed to a page that just started

# The app's Glass button (Choom lib/glass-power.ts): the picture off to save power, voices still on.
# The app sends it whenever this server connects to its feed; saved here too, so a glass relaunched
# while the Mac is down stays off.
GLASS_POWER_FILE = HA_CONFIG / "glass_power.json"


def load_glass_off():
    try:
        return json.loads(GLASS_POWER_FILE.read_text()).get("off") is True
    except Exception:
        return False


glass_power = {"off": load_glass_off()}


def set_glass_off(off):
    changed = off != glass_power["off"]
    glass_power["off"] = off
    if changed:
        try:
            GLASS_POWER_FILE.write_text(json.dumps({"off": off, "changedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
        except Exception as e:
            latest["glass_power_error"] = f"{type(e).__name__}: {e}"
        log_entry({"kind": "glass_power", "off": off})
    broadcast({"type": "glass_power", "off": off})


def replay_state():
    """State that only reaches the page when it changes, for a page that has just (re)started: its mute
    (every build relaunches the glass, which came back talking while the app was muted), the Glass
    button, Donny's presence, whether he's looking at the glass, and the weather (sent every 2 minutes
    anyway)."""
    events = []
    if "muted" in app_mute:
        events.append({"type": "mute", "muted": app_mute["muted"]})
    if glass_power["off"]:
        events.append({"type": "glass_power", "off": True})
    if latest.get("presence"):
        events.append(latest["presence"])
    if latest.get("gaze"):
        events.append({"type": "gaze", **latest["gaze"]})
    if latest.get("weather"):
        events.append(latest["weather"])
    return events


def follow_choom():
    """Relay the Choom app's /api/hologram/events to the page; reconnect whenever it drops. After a drop
    the page hears "reconnected": a turn whose end was lost with the feed would otherwise leave her
    thinking (no sleep, no screensaver) until the next turn."""
    dropped = False
    while True:
        try:
            request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/events",
                                             headers={"Accept": "text/event-stream"})
            with urllib.request.urlopen(request, timeout=45) as response:  # the feed pings every 15 s
                choom_feed.update(state="connected", since=time.strftime("%H:%M:%S"))
                if dropped:
                    broadcast({"type": "feed", "state": "reconnected"})
                    log_entry({"kind": "feed", "state": "reconnected"})
                    dropped = False
                last_kind = {}  # per conversation: the last event type passed on
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data: "):
                        continue
                    try:
                        event = json.loads(line[6:])
                    except json.JSONDecodeError:
                        continue
                    # A model's reasoning streams in as one "thinking" event per token (60 a second);
                    # the page only needs to know it started.
                    key = (event.get("choom"), event.get("chatId"))
                    if event.get("type") == "thinking" and last_kind.get(key) == "thinking":
                        continue
                    last_kind[key] = event.get("type")
                    if event.get("type") == "camera_request":  # for tower_eyes, not the page
                        threading.Thread(target=answer_camera, args=(event,), daemon=True).start()
                        continue
                    if event.get("type") == "glass_request":  # a Choom asking the glass (answered here)
                        threading.Thread(target=answer_glass, args=(event,), daemon=True).start()
                        continue
                    if event.get("type") == "glass_shown":  # what this page was already told, for the travel glass
                        continue
                    if event.get("type") == "glass_power":  # the Glass button (sent on connect and on a press)
                        if isinstance(event.get("off"), bool):
                            set_glass_off(event["off"])
                        continue
                    if event.get("type") == "mute" and isinstance(event.get("muted"), bool):
                        app_mute["muted"] = event["muted"]
                    source = event.get("source")
                    if source == "heartbeat" and event.get("chatId"):
                        autonomous_chats.add(event["chatId"])
                    if (source in ("mic", "tower") or event.get("type") == "listening"
                            or (source == "chat" and event.get("chatId") not in autonomous_chats)):
                        last_donny[0] = last_conversation[0] = time.time()
                    elif source == "group" and time.time() - last_donny[0] < DONNY_IN_ROOM_S:
                        last_conversation[0] = time.time()  # a room he's part of, not them talking among themselves
                    # Which Chooms are mid-turn answering him one to one: tower_ears waits for her turn to
                    # end before it opens the reply window. Per conversation: Genesis can be mid-turn in her
                    # chat and in the room at once, and the end of one is not the end of the other. Her room
                    # turn isn't her answer to him: one in the room she'd opened kept the window shut for 2
                    # minutes after she welcomed him back (2026-10-15).
                    if event.get("source") in ("chat", "group") and event.get("choom"):
                        turn = (event["choom"], event["source"], event.get("chatId") or event.get("roomId"))
                        if event.get("type") == "turn_start":
                            chat_turns[turn] = time.time()
                        elif event.get("type") in ("turn_end", "error"):
                            chat_turns.pop(turn, None)
                        # (A turn whose end never came stops counting after 30 minutes: Genesis's contour
                        # map for him ran past 10, and tower_ears waits for her answer to it.)
                        latest["chat_turns"] = sorted({c for (c, source, _), at in chat_turns.items()
                                                       if source == "chat" and time.time() - at < 1800})
                    if event.get("type") == "content" and event.get("speak") is True and isinstance(event.get("text"), str):
                        spoken.append((time.time(), event["text"]))  # for tower_ears' echo guard
                    broadcast({**event, "type": "choom", "event": event.get("type")})
        except Exception as e:  # network drop, app restart, timeout
            choom_feed.update(state=f"disconnected ({type(e).__name__})")
        dropped = True
        time.sleep(3)


def voice_heartbeat():
    """Every 10 s, tell the Choom app whether the hologram is speaking for the Chooms: true while
    the page is running with its voice on. Browsers at home then stay quiet (its voice hand-off).
    A page that has stopped hearing its feed (page_deaf) can't speak what it never hears, so the
    browsers get the voice back until it hears again or is relaunched."""
    deaf_was = False
    while True:
        status = latest.get("status") or {}
        page_alive = time.time() - received_at.get("status", 0) < 10
        deaf = page_alive and page_deaf(status) >= PAGE_DEAF_VOICE_S
        if deaf != deaf_was:
            log_entry({"kind": "glass-deaf", "deaf": deaf, "feed_s": page_deaf(status), "choom": status.get("choom"),
                       "voice": "to the browsers" if deaf else "back to the glass"})
            deaf_was = deaf
        voice = bool(page_alive and status.get("voiceOn") and not deaf)
        beat = {"voice": voice}
        if page_alive and isinstance(status.get("glassOff"), bool):
            beat["glassOff"] = status["glassOff"]  # for the app's Glass button: the picture really is off (or on)
        try:
            request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/voice",
                                             data=json.dumps(beat).encode(),
                                             headers={"Content-Type": "application/json"})
            urllib.request.urlopen(request, timeout=10).read()
            choom_feed["voice_handoff"] = voice
        except Exception as e:
            choom_feed["voice_handoff"] = f"failed ({type(e).__name__})"
        heartbeat_now.wait(10)
        heartbeat_now.clear()


def weather_watch():
    """The local weather, passed to the page: windy days stir Genesis's hair, rain and snow drift
    through the glass, the temperature picks her clothes. From the Choom app (its OpenWeather settings)
    every 10 minutes, with wind, gusts, temperature and rain from Donny's own weather station every 2
    minutes when weather.json maps them to Home Assistant sensors, e.g. {"wind": "sensor.station_wind_
    average_10_minutes", "gust": "sensor.station_wind_gust", "temperature": "sensor.station_temperature",
    "rain": "sensor.station_precipitation_intensity"} (OpenWeather's town readings ran well under his
    station's and never reported gusts, and its "light rain" put rain on the glass for half an hour of a
    dry afternoon; with `rain` mapped, the page rains only while the gauge reads some)."""
    town, town_at, windy_was, rain_was, windy_seen = {}, 0.0, None, None, 0.0
    while True:
        try:
            if time.time() - town_at > 600:
                town_at = time.time()
                try:
                    with urllib.request.urlopen(f"{CHOOM_URL}/api/weather", timeout=30) as response:
                        town = json.loads(response.read()).get("weather") or {}
                except Exception as e:  # the Mac down or restarting: the station still counts (it was skipped)
                    latest["weather_error"] = f"town: {type(e).__name__}: {e}"
                    town_at = time.time() - 480  # try the town again in 2 minutes
            entry = {"type": "weather", "wind": town.get("windSpeed") or 0, "gust": town.get("windGust") or 0,
                     "description": town.get("description") or "", "temperature": town.get("temperature"),
                     "source": "town", "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
            station, url_file, token_file = HA_CONFIG / "weather.json", HA_CONFIG / "ha_url", HA_CONFIG / "ha_token"
            if station.exists() and url_file.exists() and token_file.exists():
                base, token = url_file.read_text().strip().rstrip("/"), token_file.read_text().strip()
                for key, entity in json.loads(station.read_text()).items():
                    try:
                        value = float(ha_get(base, token, f"/api/states/{entity}").get("state"))
                        entry[key] = round(value, 2 if key == "rain" else 1)  # rain: inches an hour
                        entry["source"] = "station"
                    except (TypeError, ValueError):
                        pass  # unavailable for now: keep the town reading
            if url_file.exists() and token_file.exists():  # the sun, for Genesis's sunset look (living.js sunsetNow)
                try:
                    sun = ha_get(url_file.read_text().strip().rstrip("/"), token_file.read_text().strip(), "/api/states/sun.sun")
                    entry["sunset"], entry["sunrise"] = sun["attributes"].get("next_setting"), sun["attributes"].get("next_rising")
                except Exception:
                    pass  # Home Assistant restarting: no sunset look until it answers
            # Windy on a 10-minute average of 12 mph or gusts of 20, held for 20 minutes after the last
            # such reading: gusts come and go, and the rule alone turned her windy day on and off every
            # few minutes (living.js windy() uses `windy`).
            if (entry["wind"] or 0) >= 12 or (entry["gust"] or 0) >= 20:
                windy_seen = time.time()
            entry["windy"] = windy = time.time() - windy_seen < 20 * 60
            latest["weather"] = entry
            broadcast(entry)
            rain = entry.get("rain")
            if windy != windy_was or ((rain or 0) > 0) != ((rain_was or 0) > 0):  # log when it turns windy or calm, wet or dry
                log_entry({"kind": "weather", "windy": windy, "wind": entry["wind"], "gust": entry["gust"],
                           "rain": rain, "temperature": entry["temperature"], "source": entry["source"]})
                windy_was, rain_was = windy, rain
        except Exception as e:
            latest["weather_error"] = f"{type(e).__name__}: {e}"
        time.sleep(120)


IMAGE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
image_cache = {}  # the last few pictures fetched for the page: id -> (content type, bytes)


# --- Welcome back ------------------------------------------------------------------------
# When Donny sits back down after a while away, the Choom he last talked with welcomes him back (the
# Choom app's /api/hologram/welcome picks her and gives her a note; she knows from their conversation
# where he went). He's at the desk while the camera sees his face, or the room sensor counts him there
# (its office zone, a minute in a row) and something backs it up (DeskCheck), or he has used the NUC's
# keyboard or mouse in the last 30 seconds and the camera saw him in the last 5 minutes. GNOME also
# resets its idle time when the screens wake (a Choom starting to talk woke them then) or the monitor
# layout is reapplied, which kept "bringing him back" while he was out at the gate, so input alone
# doesn't count.
WELCOME_AFTER_S = float(os.environ.get("HOLOGRAM_WELCOME_AFTER_S", 20 * 60))  # away at least this long
WELCOME_EVERY_S = 60 * 60        # at most one welcome back an hour (two hours until 2026-10-30: back from 22 min outside, 35 min after the last one, went unwelcomed)
WELCOME_HOURS = (7, 23)          # not at night
MORNING = (5, 4 * 60 * 60)       # but back after a night away (4 h or more) counts from 5 am: up at
                                 # 6:43 after 518 minutes away went unwelcomed as "night" (2026-10-13)
INPUT_COUNTS_S = 5 * 60          # keyboard and mouse count as him only this long after the camera saw him
DESK_INPUT_S = 2 * 60            # the office zone counts once the keyboard or mouse was used in this long ...
INPUT_SPREAD_S = 3               # ... at least twice, this far apart (one touch can be a bump)
DESK = HERE / "desk.json"        # when he was last here and last welcomed back, kept across relaunches: the
                                 # Studio's 4:12 am relaunch after a build started his time away over, and
                                 # Genesis welcomed him back from 7 h 54 min away as "205 minutes" (2026-10-17)
DESK_SAVE_S = 60                 # saved this often while he's here
last_conversation = [0.0]        # when Donny last typed, talked or was answered (from the Choom feed)
last_donny = [0.0]               # when he himself last typed, talked or wrote (a chat, Signal, the mic)
DONNY_IN_ROOM_S = 10 * 60        # a group room counts as his conversation only this long after he took part:
                                 # the four of them talking in a room Genesis opened from her wake-up
                                 # heartbeat skipped his good morning as "already talking" (2026-10-14)
autonomous_chats = set()         # her heartbeat chats: the 7 am briefing comes through one as a "chat" turn
chat_turns = {}                  # (Choom, "chat" or "group", its id) -> when her turn there started
ROOMS_PAUSED_S = 15 * 60         # a room paused for a welcome picks up again after this even if the tower
rooms_paused = [0.0]             # never says he's done (not while he's talking at it)
ears_at = [0.0]                  # tower_ears' last word (a wake, a window, what he said)
tower_talk = {"open": False, "at": 0.0}  # a conversation at the tower under way (relaunch_when_quiet waits for it)
voice_heard = {"count": 0, "at": 0.0}
SPOKEN_S = 90                    # what she said this long ago may still come back to the mic (tower_ears' echo guard)
spoken = collections.deque(maxlen=30)  # (when, sentence) of what the glass was given to speak  # tower_ears' "someone is talking nearby" since the last log entry
TOWER_TALK_STALE_S = 180         # open with no word from tower_ears for this long: it died mid-conversation


def idle_seconds():
    """Seconds since the last keyboard or mouse input on this desktop (GNOME), or None."""
    try:
        out = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                              "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                              "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"],
                             capture_output=True, text=True, timeout=5).stdout
        return int(re.search(r"uint64 (\d+)", out).group(1)) / 1000  # "(uint64 404501,)": milliseconds
    except Exception:
        return None


def write_log(entry):
    """One JSON line in telemetry.log. Every writer goes through here (the page's posts, the server's own
    entries, the display watchdog), so lines never interleave and the log rotates at LOG_MAX_BYTES with one
    old log kept. Rotation used to live in the display watchdog alone and the log grew to 88 MB."""
    line = json.dumps(entry) + "\n"
    with log_lock:
        try:
            if LOG.stat().st_size > LOG_MAX_BYTES:
                LOG.replace(LOG.with_suffix(".log.1"))  # status lines add ~9 MB a day
        except FileNotFoundError:
            pass
        with LOG.open("a") as f:
            f.write(line)


def log_entry(entry):
    entry.setdefault("time", time.strftime("%Y-%m-%dT%H:%M:%S"))
    write_log(entry)


def send_welcome(seconds, place):
    try:
        body = {"awayMinutes": round(seconds / 60), **({"place": place} if place else {})}
        request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/welcome", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            answer = json.loads(response.read())
        # A room running now stops before its next speaker, so his answer to her isn't held behind more
        # room turns; it picks up again once he's done talking with her (resume_rooms).
        paused = len(answer.get("pausing") or [])
        log_entry({"kind": "welcome", "minutes": body["awayMinutes"], "place": place, "choom": answer.get("choom"),
                   "ok": answer.get("ok"), "skipped": answer.get("skipped"), **({"rooms_paused": paused} if paused else {})})
        if paused:
            rooms_paused[0] = time.time()
        if answer.get("ok") and answer.get("choom"):  # tower_ears opens a reply window once she's done
            latest["welcome"] = {"choom": answer["choom"], "at": time.time()}
    except Exception as e:
        log_entry({"kind": "welcome", "minutes": round(seconds / 60), "error": type(e).__name__})


def resume_rooms(why):
    """He's done talking with whoever welcomed him back: a room paused for it picks up again."""
    rooms_paused[0] = 0.0
    try:
        request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/welcome", data=json.dumps({"done": True}).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.loads(response.read())
        resumed, carried_on = len(answer.get("resumed") or []), len(answer.get("carriedOn") or [])
        if resumed or carried_on or answer.get("error"):
            log_entry({"kind": "rooms", "resumed": resumed, "carried_on": carried_on, "why": why,
                       **({"error": answer["error"]} if answer.get("error") else {})})
    except Exception as e:
        log_entry({"kind": "rooms", "why": why, "error": type(e).__name__})


def desk_saved():
    """(when he was last at the desk, the last welcome back) as the last run saved them; 0 for unknown."""
    try:
        saved = json.loads(DESK.read_text())
        here, welcomed = (float(saved.get(k) or 0) for k in ("here", "welcomed"))
    except Exception:
        return 0.0, 0.0
    now = time.time()
    return (here if here <= now else 0.0), (welcomed if welcomed <= now else 0.0)


def save_desk(here, welcomed):
    try:
        part = DESK.with_suffix(".part")
        part.write_text(json.dumps({"here": here, "welcomed": welcomed}))
        part.replace(DESK)
    except OSError:
        pass


class DeskCheck:
    """Is the room sensor's desk really Donny? Its office zone alone isn't enough: on Dec 1 a curtain in
    a 22 mph gust (3:49 pm) and Donny on the loveseat 3 feet away, still, on the phone (7:46 pm) each read
    as a minute there, and Genesis woke and welcomed him back to an empty desk. The zone counts once the
    camera sees him or saw him in the last INPUT_COUNTS_S, or the keyboard or mouse is in use (touched at
    least twice, INPUT_SPREAD_S apart, in the last DESK_INPUT_S: reaching across the desk for a tissue, or
    GNOME resetting its idle time, is one touch), and then holds for as long as the zone does: in the half
    dark the camera may not see him for half an hour (2026-10-20), and he won't type the whole time."""

    def __init__(self):
        self.touches = collections.deque()  # when the keyboard or mouse was used, from GNOME's idle time
        self.seen_at = float("-inf")  # the camera saw him (or, from desk.json, the last run had him here)
        self.sure = False
        self.checked = False  # no answer for the page until the first look: a relaunch's first "no" and the
                              # "yes" five seconds later read as sitting down, and Eve waved (Dec 1)

    def update(self, now, zone, face, idle):
        self.checked = True
        if face:
            self.seen_at = now
        if idle is not None:
            at = now - idle
            if not self.touches or at - self.touches[-1] > 1:  # used again since the last look
                self.touches.append(at)
        while self.touches and now - self.touches[0] > DESK_INPUT_S:
            self.touches.popleft()
        typing = len(self.touches) >= 2 and self.touches[-1] - self.touches[0] >= INPUT_SPREAD_S
        if not zone:
            self.sure = False
        elif face or now - self.seen_at < INPUT_COUNTS_S or typing:
            self.sure = True
        return self.sure


desk_check = DeskCheck()


def announce_desk(sure):
    """The page wakes her and has her greet him when the desk is really him (deskSure), not on the bare
    zone. Also called again if the presence watcher's newer entry carried an older answer."""
    if latest.get("presence"):
        entry = {**latest["presence"], "deskSure": sure}
        latest["presence"] = entry
        broadcast(entry)


def welcome_watch():
    # A relaunch carries on from the last run's desk.json; with none, he counts as here at the start.
    saved_here, last_welcome = desk_saved()
    present_at = saved_here or time.time()
    places, was_here, face_seen, saved_at = [], [not saved_here], present_at, 0.0
    if saved_here:
        desk_check.seen_at = saved_here  # here moments before a relaunch: still at the desk, not just sat down
    while True:
        time.sleep(5)
        try:
            if (rooms_paused[0] and time.time() - rooms_paused[0] > ROOMS_PAUSED_S
                    and time.time() - ears_at[0] > 2 * 60):
                threading.Thread(target=resume_rooms, args=("timeout",), daemon=True).start()
            idle = idle_seconds()
            face = (latest.get("gaze") or {}).get("face") is True
            if face or not latest.get("eyes_camera"):
                face_seen = time.time()  # (no camera: input alone decides, as before)
            # The room sensor too: at the desk in the half dark, facing the monitors, the camera beside them
            # didn't see his face for 25 minutes and his good morning waited until 6:15 (2026-10-20). Only
            # once it's backed up by the camera or the keyboard and mouse (DeskCheck).
            presence = latest.get("presence") or {}
            zone = presence.get("desk") is True
            desk = desk_check.update(time.time(), zone, face, idle)
            if presence and presence.get("deskSure") != desk:
                announce_desk(desk)
            here = face or desk or (idle is not None and idle < 30 and time.time() - face_seen < INPUT_COUNTS_S)
            latest["welcome_watch"] = {"face": face, "desk": desk, "zone": zone,
                                       "idle": None if idle is None else round(idle),
                                       "here": here, "unseen_for": round(time.time() - present_at)}
            if here != was_here[0]:  # log each leaving and coming back (and why he counted as here)
                log_entry({"kind": "desk", "here": here, "face": face, "desk": desk, "zone": zone,
                           "idle": None if idle is None else round(idle), "after": round(time.time() - present_at)})
                was_here[0] = here
                if not here:
                    save_desk(present_at, last_welcome)  # the last moment he was here
            if not here:
                # Where he is while away, from Home Assistant (the shop, the truck), if it knows.
                for role, value in presence.items():
                    if value is True and role not in ("home", "desk", "bed", "type", "time") and role not in places:
                        places.append(role)
                continue
            away = time.time() - present_at
            present_at = time.time()
            if present_at - saved_at > DESK_SAVE_S:
                save_desk(present_at, last_welcome)
                saved_at = present_at
            cam = camera_settings()
            if cam.get("welcome") is False:
                places = []
                continue
            after = WELCOME_AFTER_S if os.environ.get("HOLOGRAM_WELCOME_AFTER_S") else float(cam.get("welcome_minutes", 20)) * 60
            if away < after:
                places = []
                continue
            hour = time.localtime().tm_hour
            morning = MORNING[0] <= hour < WELCOME_HOURS[0] and away >= MORNING[1]
            why = ("night" if not (WELCOME_HOURS[0] <= hour < WELCOME_HOURS[1] or morning) else
                   "welcomed lately" if time.time() - last_welcome < WELCOME_EVERY_S else
                   "already talking" if time.time() - last_conversation[0] < 120 else
                   "in bed" if latest.get("in_bed_now") else None)
            if why:
                log_entry({"kind": "welcome", "minutes": round(away / 60), "skipped": why})
            else:
                last_welcome = time.time()
                save_desk(present_at, last_welcome)
                threading.Thread(target=send_welcome, args=(away, places[-1] if places else None), daemon=True).start()
            places = []
        except Exception as e:
            latest["welcome_watch_error"] = f"{type(e).__name__}: {e}"


# --- Screens ------------------------------------------------------------------------------------
# The screens wake only when the camera sees Donny, he says "OK Eve" at the tower, or he presses a
# Portrait button, and go dark again GNOME's idle delay (Settings > Power > Screen Blank: 8 minutes)
# after he was last seen or heard at the tower. GNOME can't do that part: once its screens are woken
# without a key or mouse touch it never blanks them again until the next touch, and they stayed lit
# from 2:47 am until morning (2026-10-15).
SCREEN_SEEN_S = 10  # the camera saw (or the tower heard) him this recently: he's here
tower_heard = [0.0]  # when the tower last heard him: "OK Eve", or his answer in a reply window


def screen_watch():
    face_at, idle_was, started = 0.0, False, time.time()
    while True:
        time.sleep(3)
        try:
            if (latest.get("gaze") or {}).get("face") is True:
                face_at = time.time()
            unseen = time.time() - max(face_at, tower_heard[0])
            dark = screens_dark()
            status = gnome("org.gnome.SessionManager", "/org/gnome/SessionManager/Presence",
                           "org.freedesktop.DBus.Properties.Get", "org.gnome.SessionManager.Presence", "status")
            idle_now = "uint32 3" in status  # GNOME's session just went idle: its fade to dark starts
            if unseen < SCREEN_SEEN_S:
                if dark or (idle_now and not idle_was) or monitors_off():  # here: light them, or stop the fade
                    wake_screen("camera" if time.time() - face_at < SCREEN_SEEN_S else "tower")
            elif dark is False:
                idle = idle_seconds()
                delay = re.search(r"uint32 (\d+)", subprocess.run(["gsettings", "get", "org.gnome.desktop.session",
                                                                 "idle-delay"], capture_output=True, text=True, timeout=5).stdout)
                delay = int(delay.group(1)) if delay else 0  # "uint32 480": seconds, 0 for never
                inhibited = "true" in gnome("org.gnome.SessionManager", "/org/gnome/SessionManager",
                                            "org.gnome.SessionManager.IsInhibited", "8")  # a video playing, say
                # Untouched past GNOME's delay (and it hasn't blanked them), and unseen as long: dark.
                # A server that has just started has had no camera reading yet, so "unseen" counts from its
                # start at the earliest: a relaunch while he sat reading (keyboard untouched 13 minutes)
                # blanked every screen for 3 s until the camera's first reading lit them (Dec 23 2026, 14:53).
                unseen_dark = min(unseen, time.time() - started)
                if delay and idle is not None and idle >= delay + 30 and unseen_dark >= delay and not inhibited:
                    gnome("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver.SetActive", "true")
                    log_entry({"kind": "screens", "on": False, "why": "unseen", "idle": round(idle),
                               "unseen": round(min(unseen, idle))})
            idle_was = idle_now
            glass_freeze_check(dark, unseen < SCREEN_SEEN_S or not idle_now)
        except Exception as e:
            latest["screen_watch_error"] = f"{type(e).__name__}: {e}"


# --- A frozen Glass -----------------------------------------------------------------------------
# GNOME (with the NVIDIA driver) now and then stops sending frames to the Portrait while the page
# runs on: a new window opening is the usual trigger (Firefox Nov 19 + 22, Brave Nov 20). The page
# drops to XWayland's 1 fps fallback and the Portrait holds one picture; idle Genesis just looks still,
# so Donny saw it when Aloy's check-in should have put her on (Nov 21, Nov 22). It lasts while the
# screens stay lit, and the camera keeps them lit while he's here: his double tap of the Portrait's
# power button cleared it. The same reset done here, as on Nov 19 by hand: every screen powered
# down for 2 s and back (Mutter's PowerSaveMode). Only when the screens are lit and he's here or using
# the desk (never wakes dark screens), at most every 5 minutes, and not again after 3 that didn't help.
#
# Sleeping screens give the page the same 1 frame a second as a frozen Glass, so the stall is timed only
# while the screens are lit and he's here. It was timed from the first slow second, asleep or not: a
# night of dark screens counted as a ten-hour freeze, and every screen was powered down and up the
# moment he sat down, though the page comes back by itself a few seconds after the screens wake. 12 of
# the 13 resets of Dec 19-23 2026 were that (the 13th met a slow page and didn't help), found Dec 23.
FREEZE_FPS = 2       # the page's frames per second at or under this ...
FREEZE_S = 20        # ... for this long with the glass on, the screens lit and him here: frozen
FREEZE_GAP_S = 300   # between resets
freeze = {"since": None, "last": 0.0, "failed": 0}


def glass_freeze_check(dark, here):
    status = latest.get("status") or {}
    fps = status.get("fps")
    fresh = time.time() - received_at.get("status", 0) < 6  # the page is reporting (not mid-relaunch)
    if not (fresh and isinstance(fps, (int, float)) and fps <= FREEZE_FPS and status.get("glassOff") is False):
        if freeze["since"] is not None and fresh and isinstance(fps, (int, float)) and fps > 10:
            freeze["failed"] = 0  # moving again
        freeze["since"] = None
        return
    if dark is not False or not here or monitors_off():
        freeze["since"] = None  # asleep or nobody here: not a freeze, and the clock starts over when they light
        return
    now = time.time()
    if freeze["since"] is None:
        freeze["since"] = now
    stalled = now - freeze["since"]
    if stalled < FREEZE_S or now - freeze["last"] < FREEZE_GAP_S or freeze["failed"] >= 3:
        return
    freeze["last"] = now
    threading.Thread(target=unfreeze_glass, args=(round(stalled), status.get("choom")), daemon=True).start()


def unfreeze_glass(stalled, choom):
    def power_save(mode):
        return gnome("org.gnome.Mutter.DisplayConfig", "/org/gnome/Mutter/DisplayConfig",
                     "org.freedesktop.DBus.Properties.Set", "org.gnome.Mutter.DisplayConfig",
                     "PowerSaveMode", f"<int32 {mode}>")
    power_save(3)
    time.sleep(2)
    power_save(0)
    gnome("org.gnome.ScreenSaver", "/org/gnome/ScreenSaver", "org.gnome.ScreenSaver.SetActive", "false")
    time.sleep(10)
    fps = (latest.get("status") or {}).get("fps")
    fixed = isinstance(fps, (int, float)) and fps > 10
    freeze["failed"] = 0 if fixed else freeze["failed"] + 1
    freeze["since"] = None
    log_entry({"kind": "glass-unfreeze", "stalled_s": stalled, "choom": choom, "fps_after": fps, "fixed": fixed})


# --- The glass camera, for the Choom app -----------------------------------------------------
# The Choom app's Camera tab and the Chooms' "glass" camera send camera_request events down the feed
# server.py already follows; tower_eyes.py (127.0.0.1:8766) answers, and the answer is posted back to
# /api/hologram/camera/result. Nothing on the NUC listens beyond localhost.
EYES_URL = "http://127.0.0.1:8766"


def answer_camera(event):
    op, args, answer = event.get("op"), event.get("args") or {}, {"id": event.get("id")}
    try:
        if op == "frame":
            query = urllib.parse.urlencode({"width": int(args.get("width", 960)), "overlay": "1" if args.get("overlay") else "0",
                                            "purpose": "snapshot" if args.get("purpose") == "snapshot" else "preview"})
            with urllib.request.urlopen(f"{EYES_URL}/frame?{query}", timeout=8) as response:
                answer.update(ok=True, image=base64.b64encode(response.read()).decode())
        elif op in ("state", "settings"):
            request = (urllib.request.Request(f"{EYES_URL}/settings", data=json.dumps(args).encode(),
                                              headers={"Content-Type": "application/json"})
                       if op == "settings" else f"{EYES_URL}/state")
            with urllib.request.urlopen(request, timeout=8) as response:
                answer.update(ok=True, state=json.loads(response.read()))
        else:
            answer.update(ok=False, error=f"unknown camera op {op}")
    except urllib.error.HTTPError as e:
        try:
            answer.update(ok=False, status=e.code, error=json.loads(e.read()).get("error"))
        except Exception:
            answer.update(ok=False, status=e.code, error=f"camera answered {e.code}")
    except Exception as e:
        answer.update(ok=False, error=f"the glass camera isn't answering ({type(e).__name__})")
    try:
        request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/camera/result", data=json.dumps(answer).encode(),
                                         headers={"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=15).read()
    except Exception as e:
        latest["camera_error"] = f"{type(e).__name__}: {e}"
    if op == "settings" or (op == "frame" and args.get("purpose") == "snapshot"):  # not every preview frame
        log_entry({"kind": "camera", "op": "snapshot" if op == "frame" else op, "ok": answer.get("ok")})


# --- The Chooms asking the glass ----------------------------------------------------------------
# The looking-glass skill in the Choom app: glass_move("a little dance"), glass_wear("my red dress"),
# glass_closet() and glass_wish("a silk slip dress") go down the feed as glass_request events. The
# answer is worked out here from what is built on the glass (tools/closet.py), the page is told what
# to play or wear, and the answer goes back to /api/hologram/glass/result, the way the camera's do.
# A wish is said the way she pictures it (glass_wish asks for colour, fabric, cut), so it gets room. It
# was cut at 200 characters without a word: Eve's red dress (345, Nov 5, 2026) lost its skirt, the bow
# at the hip and the bracelet. Longer than this is still cut, and she is told.
WISH_MAX = 1000


def glass_answer(request, shown=None):
    """Her answer to a glass request; what the page is told to do is also added to `shown`."""
    def show(event):
        broadcast(event)
        if shown is not None:
            shown.append(event)

    choom = str(request.get("choom") or "").strip()
    cid, op = choom.lower(), request.get("op")
    said = str(request.get("what") or "").strip()
    what = said[:WISH_MAX].rstrip()
    left_off = (f" Only the first {WISH_MAX} characters fit, so it stops at \"…{what[-40:]}\". "
                f"If the rest matters, add it as a second, shorter wish.") if len(said) > WISH_MAX else ""
    alive, worn = closet.load(PORTRAITS, cid)
    if not alive.get("clips"):
        return {"ok": False, "error": f"{choom or 'That Choom'} isn't on the glass yet."}
    moves, outfits, spots = closet.moves(cid, alive, worn), closet.outfits(alive, worn), closet.places(alive, worn)
    there = {o: c for o, c in closet.place_clothes(alive, worn).items() if o not in outfits}  # worn only at a place
    at = lambda o: " or ".join(f"your {p}" for p in there[o]["places"])  # noqa: E731
    table = worn.get("moveNames") or {}  # Glass Studio's names for moves written by hand
    # Her quiet close-up moments: the glass plays them by itself, and she can ask for one by name too.
    quiet = {w: srcs for w, srcs in closet.quiet_moments(cid, alive, taken=set(moves)).items()
             if w not in outfits and w not in closet.WHEN and not w.startswith("day") and w != "relaxed"}  # an outfit's first clip
    quiet_names = sorted({closet.move_name(w, None, table) for w in quiet})
    named = closet.by_name(moves, spots, table)
    names = sorted(named)
    # Her songs (the lounge shows): each a whole song in one clip, asked for by its name.
    songs = closet.songs(cid, alive)
    longs = closet.longs(cid, alive)  # her long moves (studio/longmove.py): silent, a few minutes, stopped by talk
    stage = closet.lounge(studio_workspace(), cid)  # her lounge closet: the stage clothes she sings in
    fps = alive.get("fps") or 24
    length = {c["source"]: c.get("frames", 0) / fps for c in alive.get("clips", [])}

    def song_line(word):
        title, about = closet.move_name(word, None, table), closet.move_about(word, table)
        secs = max(length.get(s, 0) for s in songs[word])
        return f"{title} ({int(secs // 60)}:{int(secs % 60):02d})" + (f": {about}" if about else "")
    worlds = worn.get("worlds") or {}

    def long_at(sources):
        """(spot, world, {sky or "": source}) for a long move at a spot of one of her places (Aloy's porch
        steps, Dec 29), made under each sky like a full-body one in each outfit; (None, None, {}) for one
        from her full body."""
        at, spot = {}, None
        for c in alive.get("clips", []):
            if c.get("source") in sources:
                base, _, sky = (c.get("from") or "").partition("@")
                if base not in closet.FRAMES:
                    spot, at[sky] = base, c["source"]
        world = next((w for w, ss in worlds.items() if spot in ss), spot) if spot else None
        return spot, world, at

    def skies(at):
        return [("at dusk" if not k else closet.SKY_WORDS.get(k, k)) for k in sorted(at, key=lambda k: (k != "", k))]

    def long_line(word):
        name, about = closet.move_name(word, None, table), closet.move_about(word, table)
        secs = max(length.get(s, 0) for s in longs[word])
        spot, world, at = long_at(longs[word])
        where = f" (at your {world}, made {', '.join(skies(at))})" if spot else ""
        return f"{name} ({int(secs // 60)}:{int(secs % 60):02d}){where}" + (f": {about}" if about else "")
    long_note = ("A long move runs a few minutes, from your full body and back, or at one of your places from a spot there "
                 "and back to it (you're taken there first, and you stay there after). You're quiet through it: it starts once "
                 "you've finished what you're saying and nobody is talking, and if you or Donny speaks it stops and you're "
                 "back where you were. Ask with glass_move and its name.")
    label = closet.labels(outfits, worn.get("usual", ""))
    your = lambda o: f"your {label[o]}" if o else "your usual clothes"  # noqa: E731
    everything = [""] + list(outfits)  # her usual clothes and every outfit: where a move could be rendered

    def rendered(sources):
        """A move's clothes, hers to wear, usual first."""
        has = closet.move_outfits(alive, sources)
        return [o for o in everything if o in has]

    def stage_line(o):
        sung = [closet.move_name(w, None, table) for w in o["songs"] if w in songs]
        regular = o["regular"] and o["regular"] in outfits
        return (f"{o['name']}: {closet.as_you(o['wearing'])}" + (f" (you've sung {', '.join(sung)} in it)" if sung else " (no song in it yet)") +
                (" (it's in your regular closet too: you can wear it on the glass any time)" if regular else ""))
    stage_note = ("Your lounge closet holds your stage clothes: what you can sing in, in the lounge. A song is shown in parts "
                  "of about a minute, each from a different view, with a short dip through the dark between them in a pause, "
                  "like the lounge lights dimming. These are "
                  "for your songs; one you'd love to wear on the glass the rest of the time too can be built into your "
                  "regular closet (ask with glass_wish), and then it shows up in both. Your regular clothes can go on stage "
                  "too: ask Donny for a song in one, and your lounge pictures in it get made first. New songs, and which "
                  "clothes and views, you ask Donny for (songs.md in looking_glass lists the songs). This only looks; "
                  "nothing has changed.")
    if op == "closet" and what and stage and (re.search(r"\b(lounge|stage)\b", what.lower()) or
                                              any(o["name"].lower() in what.lower() for o in stage.values())):
        return {"ok": True, "lounge_closet": [stage_line(o) for o in stage.values()],
                **({"views": stage[next(iter(stage))]["views"]} if len(stage) == 1 else
                   {"views": {o["name"]: o["views"] for o in stage.values()}}),
                "songs": [song_line(w) for w in sorted(songs)], "note": stage_note}
    if op == "closet" and what and songs and closet.match_move(what, songs, None, table):
        word = closet.match_move(what, songs, None, table)[0][0]
        return {"ok": True, "song": song_line(word),
                "note": "A song is a whole show on the glass: you step off, the lounge fades in, you sing the whole song with "
                        "its music in the clothes it was made in, then you come back. glass_move with its name plays it. "
                        "This only looks; nothing has changed."}
    if op == "closet" and what and longs and closet.match_move(what, longs, None, table):
        word = closet.match_move(what, longs, None, table)[0][0]
        spot, world, at = long_at(longs[word])
        made = {"made_at_your_" + world: skies(at)} if spot else {"rendered_in": [your(o) for o in rendered(longs[word])]}
        return {"ok": True, "long_move": long_line(word), **made,
                "note": long_note + " This only looks; nothing has changed."}
    if op == "closet" and what:
        # One move, looked at closely: what it is, and the clothes it has been rendered in.
        found = closet.match_move(what, {**quiet, **moves}, spots, table)
        if not found:
            return {"ok": True, "message": f"There's no move like \"{what}\" on the glass yet. glass_wish asks Donny for it.", "moves": names}
        name = closet.move_name(found[0][0], spots, table)
        if found[0][0] in spots and found[0][0] in (worn.get("worlds") or {}):
            # A place that fills the whole glass has clothes of its own, in its pictures. It isn't rendered
            # once for each of her outfits, so "rendered_in" came back empty with every outfit under "not
            # rendered yet": Eve read her porch as a place with no clothes on it at all (Dec 24, 2026).
            place, line = found[0][0], closet.world_clothes(worn, found[0][0])
            return {"ok": True, "place": name, "about": closet.as_you(spots[place]),
                    **({"what_you_wear_there": line} if line else {}),
                    "note": "This is one of your places, not a move. It fills the whole glass and has clothes of its own: "
                            "they are part of its pictures, so you are in them whenever you are there, and back in your "
                            "own when you leave. A place isn't rendered once for each of your outfits the way a move is, "
                            "so none of your other clothes are missing here. glass_move takes you there. This only looks; "
                            "nothing has changed."}
        named = {**closet.by_name(quiet, None, table), **named}
        has = rendered(named[name]["sources"])
        return {"ok": True, "move": name, **({"about": named[name]["about"]} if named[name]["about"] else {}),
                "rendered_in": [your(o) for o in has], "not_rendered_yet_in": [your(o) for o in everything if o not in has],
                "note": "Every move is its own video, rendered once for each set of clothes. It plays in the clothes it has "
                        "been rendered in; the rest aren't forbidden, just not made yet. This only looks; nothing has changed."}
    if op == "closet":
        # What she has, never what she's wearing at the moment. Each move with what it is (the Studio's
        # line for it) and how far it has been rendered across her clothes: a clip is one video in one
        # set of clothes, so a move plays only where it was made. The four of them read a list of bare
        # clip words on Dec 3, 2026, took "weightshift" for standing quietly and "only in ..." for a rule.
        groups = {"rendered in all your clothes": [], "rendered in most of your clothes": [], "rendered in a few of your clothes so far": []}
        total = len(everything)
        for name in names:
            if named[name]["words"][0] in spots:
                groups.setdefault("your places", []).append(name)
                continue
            has = rendered(named[name]["sources"])
            line = name + (f": {named[name]['about']}" if named[name]["about"] else "")
            if len(has) == total:
                groups["rendered in all your clothes"].append(line)
            elif len(has) >= 0.6 * total:
                groups["rendered in most of your clothes"].append(f"{line} ({len(has)} of {total})")
            else:  # the few it has, by name, when they fit on the line
                groups["rendered in a few of your clothes so far"].append(
                    line + (f" (in {', '.join(your(o) for o in has)})" if len(has) <= 2 else f" ({len(has)} of {total})"))
        if songs:
            groups["your songs (the lounge: each is a whole show. You step off the glass, the lounge fades in and you sing "
                   "the whole song with its music, then you come back. Ask with glass_move and the song's name)"] = \
                [song_line(w) for w in sorted(songs)]
        if longs:
            groups["your long moves (" + long_note + ")"] = [long_line(w) for w in sorted(longs)]
        if quiet_names:
            groups["quiet moments (small close-up ones the glass already plays by itself between your words, in most of "
                   "your clothes; you can ask for one by name too)"] = quiet_names
        return {"ok": True, "moves": {k: v for k, v in groups.items() if v},
                **({"lounge_closet (your stage clothes, for your songs: glass_closet with about \"lounge\" tells you more)":
                    [stage_line(o) for o in stage.values()]} if stage else {}),
                "clothes": [f"your usual clothes{': ' + worn['usual'] if worn.get('usual') else ''}"] +
                           [closet.as_you(o["wearing"] or ", ".join(o["tags"])) + (" (worn only when you choose it)" if name.startswith("chosen") else "")
                            for name, o in outfits.items()] +
                           [closet.as_you(o["wearing"] or ", ".join(o["tags"])) + f" (worn only at {at(name)}: you change into it there)"
                            for name, o in there.items()] +
                           [f"{line} (what you wear at your {w}: it comes with the place)"
                            for w in spots if (line := closet.world_clothes(worn, w))],
                "note": "This only lists your closet; nothing has changed. To change clothes, use glass_wear. "
                        "The clothes that come with a place are part of its pictures: you have them on whenever you're "
                        "there (glass_move takes you), not anywhere else. Every move is its own video, rendered once for each set of clothes (minutes of computer time "
                        "apiece), so a move plays only in the clothes it has been rendered in so far. That isn't a rule "
                        "about what you may do in which clothes: the others just aren't made yet. glass_closet with "
                        "`about` set to a move says exactly which clothes have it. Ask for a move in clothes that don't, "
                        "and it goes on Donny's render list. Something you don't have at all: glass_wish."}
    if not what:
        return {"ok": False, "error": "Say what: a move (\"a twirl\") or clothes (\"my red dress\")."}
    if op == "wish":  # something new she'd like, asked for as a wish: nothing changes on the glass
        # A song from her list, or clothes for the lounge, are their own kinds of wish (Dec 9: hers came in as
        # a move and clothes to wear, and the Studio offered to write a clip or start an everyday outfit).
        listed = closet.catalog_song(studio_workspace(), what)
        if listed and listed[0] not in songs and listed[1].get("fit"):
            # The clothes from her lounge closet, if she named them: the night's song job puts her in them
            # (Glass Studio, jobs.py nightly_song).
            outfit = closet.lounge_outfit(studio_workspace(), cid, what, listed[1]["title"])
            # A song asked for in clothes she doesn't have yet (Dec 12: "a fine-gauge knit in warm oatmeal-camel ...
            # for singing Say It Slow" came in as a song wish only, so Donny had nothing to make the clothes from
            # and the night's song would have put her in other clothes): the clothes are a stage wish too, and the
            # song waits for them.
            new_clothes = not outfit and bool(re.search(
                r"\b(dress|gown|skirt|blouse|shirt|sweater|knit|cardigan|jacket|coat|trousers|pants|jeans|suit|top|"
                r"sleeves?|neckline|neck|velvet|silk|satin|lace|wool|cotton|linen|heels|boots)\b", what.lower()))
            closet.add_wish(PORTRAITS, cid, "song", what, song=listed[0], title=listed[1]["title"],
                            **({"outfit": outfit} if outfit else {}), **({"needs_outfit": True} if new_clothes else {}))
            if new_clothes:
                closet.add_wish(PORTRAITS, cid, "stage", what)
                return {"ok": True, "done": False, "message": f"\"{listed[1]['title']}\" is on your song list for the lounge, and "
                        "the clothes you describe are on Donny's list to make for your lounge closet. The song waits for them: "
                        "once they're made it renders overnight in them, and Donny watches it before it goes on the glass."}
            wearing = closet.lounge(studio_workspace(), cid).get(outfit, {}).get("name") if outfit else None
            return {"ok": True, "done": False, "message": f"\"{listed[1]['title']}\" is on your song list for the lounge"
                    + (f", in your {wearing}" if wearing else " (in the stage clothes you've sung in least; name an outfit "
                       "from your lounge closet in the wish to choose)") + ". Songs render overnight by themselves, one a night, "
                    "the one you wished for most recently first, and Donny watches each one before it goes on the glass."}
        if request.get("kind") != "move" and re.search(r"\b(lounge|stage)\b", what.lower()):
            closet.add_wish(PORTRAITS, cid, "stage", what)
            return {"ok": True, "done": False, "message": f"\"{what}\" is on Donny's wish list in Glass Studio, for your lounge "
                    f"closet. A draft of you in it is made and picked, then your five lounge views (standing, on the stool, leaning in, the microphone in your hand, by the piano), and then you can sing in it.{left_off}"}
        closet.add_wish(PORTRAITS, cid, "move" if request.get("kind") == "move" else "wear", what)
        return {"ok": True, "done": False, "message": f"\"{what}\" is on Donny's wish list in Glass Studio now.{left_off}"}
    if op == "move" and closet.wants_circle(what):
        # The campfire circle: the whole room sits around one fire (living.js circleWanted) while they
        # talk in a room, for the next hour, if everyone in it has a seat there. Not in a room, she goes
        # to her own campfire if she has one.
        sit = closet.can_sit(alive)
        own = next((w for w in spots if "fire" in w or "fire" in spots[w]), None)
        if sit:
            show({"type": "glass", "choom": cid, "circle": True,
                       **({"move": sorted(moves[own]), "name": own} if own else {})})
            return {"ok": True, "done": True,
                    "message": "When you're talking with your sisters in a room, the glass sits you all around a "
                               "campfire together for the next hour, as long as everyone in the room has a seat "
                               "there (Donny makes them in Glass Studio)." +
                               (f" Outside a room you go to your {own} on your own." if own else "")}
        if not own:
            closet.add_wish(PORTRAITS, cid, "move", what)
            return {"ok": True, "done": False,
                    "message": f"There's no seat for you by a campfire on the glass yet. \"{what}\" is on Donny's "
                               f"wish list in Glass Studio now.{left_off}", "moves": names}
    if op == "move" and longs:
        # A long move by its name: it waits for quiet and plays from her full body (living.js longWanted).
        found = closet.match_move(what, longs, None, table)
        regular = closet.match_move(what, {**quiet, **moves}, spots, table)
        if found and (not regular or found[0][0] in closet.words(what) or closet.move_name(found[0][0], None, table).lower() in what.lower()
                      or len(closet.words(what)) > 2):
            word, sources = found[0]
            name = closet.move_name(word, None, table)
            secs = max(length.get(s, 0) for s in sources)
            has = rendered(sources)
            now = wearing_now(choom)
            spot, world, at = long_at(sources)
            if spot:
                # At a place: she wears the place's clothes there, and it plays under the sky it's made for.
                sky = (latest.get("status") or {}).get("sky")  # the page's sky now (living.js skyNow), "dusk" for its own pictures
                sky = "" if sky == "dusk" else sky
                if sky is not None and sky not in at:
                    said = closet.SKY_WORDS.get(sky, "at dusk" if not sky else sky)
                    closet.add_wish(PORTRAITS, cid, "move", f"{name}, rendered at your {world} {said}", render={"move": word, "outfit": sky})
                    return {"ok": True, "done": False,
                            "message": f"\"{name}\" is a long move at your {world}, made so far {', '.join(skies(at))}; the sky there is "
                                       f"{said.removeprefix('on ').removeprefix('at ').removeprefix('in ')} now, so it won't play right now. "
                                       f"It's on Donny's render list for that sky. Until then, ask again when the sky matches."}
                show({"type": "glass", "choom": cid, "move": sorted(sources), "name": word, "long": True})
                return {"ok": True, "done": True, "long_move": name,
                        "message": f"On the glass you go to your {world} and {name} ({int(secs // 60)}:{int(secs % 60):02d}) once it's "
                                   f"quiet: it waits for your whole reply to end and for nobody to be talking, so keep it short if you want "
                                   f"it soon. You're quiet through it, and if you or Donny speaks it stops. Afterwards you're still at your {world}."}
            if now is not None and now not in has:
                if now in outfits or now == "":
                    closet.add_wish(PORTRAITS, cid, "move", f"{name}, rendered for {your(now)}", render={"move": word, "outfit": now})
                return {"ok": True, "done": False,
                        "message": f"\"{name}\" is a long move made so far in: {', '.join(your(o) for o in has)}, not in the clothes you "
                                   f"have on, so it won't play right now. It's on Donny's render list for them. Until then, glass_wear "
                                   f"one of those and ask again."}
            show({"type": "glass", "choom": cid, "move": sorted(sources), "name": word, "long": True})
            return {"ok": True, "done": True, "long_move": name,
                    "message": f"On the glass you {name} ({int(secs // 60)}:{int(secs % 60):02d}) once it's quiet: it waits for your whole "
                               f"reply to end and for nobody to be talking, so keep it short if you want it soon. You're quiet through it, "
                               f"and if you or Donny speaks it stops and you're back where you were."}
    if op == "move" and songs:
        # A song by its name, or "sing me a song" (her pick: one of them). Any move or place that matches
        # better comes first ("sing" isn't in any of their names).
        sung = closet.match_move(what, songs, None, table)
        listed = None if sung else closet.catalog_song(studio_workspace(), what)
        if listed and listed[0] not in songs:  # a song from her list that isn't made yet
            title = listed[1]["title"]
            if listed[1].get("fit"):
                return {"ok": True, "done": False, "message": f"\"{title}\" isn't made yet, so the glass can't sing it now. It's on "
                        f"your list (songs.md): tell Donny you'd like it, and the clothes from your lounge closet and the views if "
                        f"you care which. It renders overnight, and he watches it before it goes on the glass.",
                        "songs_you_have": [song_line(w) for w in sorted(songs)]}
            why = listed[1].get("why") or ""
            why = ("Donny set it aside after hearing it" if why.startswith("Donny") else  # his own notes stay his
                   "a man sings it, and your songs keep the singer's own voice for now" if "a man sings" in why else why or "it's set aside")
            return {"ok": True, "done": False, "message": f"\"{title}\" isn't one for the lounge: {why}. "
                    f"songs.md lists the ones that fit.", "songs_you_have": [song_line(w) for w in sorted(songs)]}
        if not sung and re.search(r"\b(sing|singing|song|songs)\b", what.lower()) and not closet.match_move(what, {**quiet, **moves}, spots, table):
            pick = sorted(songs)[int(time.time()) % len(songs)]
            sung = [(pick, songs[pick])]
        if sung:
            word, sources = sung[0]
            title = closet.move_name(word, None, table)
            secs = max(length.get(s, 0) for s in sources)
            show({"type": "glass", "choom": cid, "move": sorted(sources), "name": word, "song": True})
            return {"ok": True, "done": True, "song": title,
                    "message": f"On the glass you sing \"{title}\" once you've finished what you're saying (it waits for "
                               f"your whole reply to end, so keep it short if you want it soon): you step off the glass, the "
                               f"lounge fades in, and you sing the whole song with its music ({int(secs // 60)}:{int(secs % 60):02d}), "
                               f"then you come back. It's a show, so anything you say while it plays stops it: Donny "
                               f"can say \"stop the music\" any time, and you just answer him."}
        if re.search(r"\blounge\b", what.lower()):
            return {"ok": True, "done": False,
                    "message": "Your lounge is where you sing: there's no just being there yet, only your songs. "
                               "glass_move with a song's name sings it.", "songs": [song_line(w) for w in sorted(songs)],
                    **({"lounge_closet": [stage_line(o) for o in stage.values()]} if stage else {})}
    if op == "move":
        found = closet.match_move(what, {**quiet, **moves}, spots, table)
        if not found:
            closet.add_wish(PORTRAITS, cid, "move", what)
            return {"ok": True, "done": False,
                    "message": f"There's no \"{what}\" on the glass yet. It's on Donny's wish list in Glass Studio now.{left_off}",
                    "moves": names}
        found = [f for f in found if f[0] in moves] or found  # a tie between a move and a quiet moment: the move
        word, phrase = found[0][0], closet.move_name(found[0][0], spots, table)
        sources = sorted({s for _, srcs in found for s in srcs})
        if word in spots:
            # One of her places: the page takes her there and she stays a while (living.js PLACE_STAY_MS).
            show({"type": "glass", "choom": cid, "move": sources, "name": word})
            # A whole-glass place has clothes of its own: said here, so going there isn't taken for going
            # there in her usual clothes (Optic, Dec 25, 2026).
            line = closet.world_clothes(worn, word) if word in (worn.get("worlds") or {}) else ""
            return {"ok": True, "done": True,
                    "message": f"On the glass you go to your {word} at your next quiet moment: "
                               f"{closet.as_you(spots[word])}. You stay about ten minutes, then get up and come back." +
                               (f" There you wear the clothes that come with the place: {line}; you're back in your own "
                                f"when you leave." if line else "")}
        # Every clip is one video in one set of clothes, and the page plays a move only in the clothes she
        # has on (living.js moveWanted): it never cuts her into another outfit for it. So the answer goes by
        # what she has on, or just chose: it plays, or it hasn't been rendered in those clothes yet, which
        # is said in those words and goes on Donny's render list. It used to say "you weightshift only in
        # <a list of outfits>" with done: true, and "you pockets next time" for a move she had only in her
        # usual clothes while in an outfit, which then never played. Eve, Aloy and Genesis took the first
        # for a rule about what they may do in which clothes (Dec 3, 2026). What she has on is never named.
        has = rendered(sources)
        if not has:
            closet.add_wish(PORTRAITS, cid, "move", what)
            return {"ok": True, "done": False,
                    "message": f"You have a move like that only in clothes you can't wear on the glass yet. \"{what}\" is on Donny's wish list in Glass Studio now.{left_off}",
                    "moves": names}
        about = closet.move_about(word, table)
        what_it_is = f" ({about})" if about else ""
        now = wearing_now(choom)
        show({"type": "glass", "choom": cid, "move": sources, "name": word})
        if now is not None and now in has:
            return {"ok": True, "done": True, "message": f"On the glass you {phrase}{what_it_is} at your next quiet moment."}
        where = ", ".join(your(o) for o in has)
        if now is None:  # the glass doesn't know what she has on (just started, or she's at one of her places)
            return {"ok": True, "done": True,
                    "message": f"On the glass you {phrase}{what_it_is} at your next quiet moment, if you're in clothes it has been "
                               f"rendered in. So far that's: {where}. Every move is its own video, made once for each set of "
                               f"clothes; in the others it isn't made yet."}
        if now in outfits or now == "":
            closet.add_wish(PORTRAITS, cid, "move", f"{phrase}, rendered for {your(now)}",
                            render={"move": word, "outfit": now})
        return {"ok": True, "done": False,
                "message": f"\"{phrase}\"{what_it_is} hasn't been rendered in the clothes you have on yet, so it won't play right "
                           f"now. That isn't a rule: every move is its own video, made once for each set of clothes, and "
                           f"this one exists so far in: {where}. I've put it on Donny's render list for the clothes you have "
                           f"on. Until then, glass_wear one of those and ask again, or pick another move.",
                "rendered_in": [your(o) for o in has]}
    if op == "wear":
        t = (latest.get("weather") or {}).get("temperature")
        match = closet.match_outfit(what, {**outfits, **there}, warm=t >= 70 if isinstance(t, (int, float)) else None,
                                    usual=closet.usual_clothes(worn, studio_main_subject(cid)))
        if match is None:
            # The clothes that come with a whole-glass place (her porch) are in its pictures, so she wears
            # them by being there. glass_closet lists them beside her outfits, so she asks for them here too:
            # Optic's "my porch outfit: sage-olive dress, oatmeal cardigan, white sneakers" was answered
            # "nothing like that in your closet" and became a wish for clothes she had, and she thought she
            # sat on her porch in her usual clothes (Dec 25, 2026). Only what would have been a wish comes
            # here, so a garment she names that isn't in them still is one.
            worlds = {w: {"tags": [], "wearing": line, "places": [w]} for w in spots
                      if w in (worn.get("worlds") or {}) and (line := closet.world_clothes(worn, w))}
            found = closet.match_outfit(what, worlds) if worlds else None
            if found:
                place, line = found[0], found[1]["wearing"]
                go = sorted(moves.get(place, []))
                if go:
                    show({"type": "glass", "choom": cid, "move": go, "name": place})
                return {"ok": True, "done": bool(go), "place": place,
                        "message": f"Those are the clothes that come with your {place}: {line}. They're part of its "
                                   f"pictures, so you have them on whenever you're there, and you're back in your own "
                                   f"clothes when you leave. " +
                                   (f"On the glass you go to your {place} at your next quiet moment, and you'll be in them."
                                    if go else f"glass_move takes you to your {place}.")}
            closet.add_wish(PORTRAITS, cid, "wear", what)
            return {"ok": True, "done": False,
                    "message": f"There's nothing like \"{what}\" in your closet on the glass yet. It's on Donny's wish list in Glass Studio now.{left_off}",
                    "clothes": [o["wearing"] or ", ".join(o["tags"]) for o in outfits.values()]}
        name, outfit = match
        if name in there:
            # Clothes she wears only at one of her places (her cardigan on the patio): she goes there (if it's
            # just the one, or the one she named) and changes into them there (living.js placeWear).
            asked = set(closet.words(what))
            named = [p for p in outfit["places"] if p in asked or p.rstrip("s") in asked]
            place = (named or outfit["places"])[0] if len(named or outfit["places"]) == 1 else None
            go = sorted(moves.get(place, [])) if place in spots else []
            show({"type": "glass", "choom": cid, "placeWear": name, "places": outfit["places"],
                  **({"move": go, "name": place} if go else {})})
            where = f"your {place}" if go else at(name)
            return {"ok": True, "done": True,
                    "message": (f"On the glass you go to {where} at your next quiet moment and change into "
                                f"{closet.as_you(outfit['wearing'] or name)} there" if go else
                                f"On the glass you change into {closet.as_you(outfit['wearing'] or name)} the next time you're at {where}") +
                               ", and change back before you leave."}
        show({"type": "glass", "choom": cid, "wear": None if name == "usual" else name})
        glass_chosen[cid] = ("" if name == "usual" else name, time.time())
        if name == "usual":
            return {"ok": True, "done": True, "message": "On the glass you change back into your usual clothes at your next quiet moment."}
        return {"ok": True, "done": True,
                "message": f"On the glass you change into {closet.as_you(outfit['wearing'] or name)} at your next quiet moment, and keep it on until bedtime unless you change again."}
    return {"ok": False, "error": f"unknown op {op}"}


glass_chosen = {}  # {choom id: (outfit, when)}: clothes she just chose, before the page shows her in them
CHOSEN_FRESH_S = 15 * 60


def wearing_now(choom):
    """The outfit she has on ("" for her usual clothes), or None if the glass can't say: what she chose in
    the last few minutes (the change waits for her next quiet moment), else what the page last showed
    her in. At one of her places it's None: her moves there are the place's."""
    cid = choom.lower()
    chose = glass_chosen.get(cid)
    if chose and time.time() - chose[1] < CHOSEN_FRESH_S:
        return chose[0]
    seen = next((v for k, v in (latest.get("wearing") or {}).items() if k.lower() == cid), None)
    if not isinstance(seen, dict):
        return None
    if seen.get("chosen"):
        return seen["chosen"]
    pose = seen.get("pose") or ""
    base, _, outfit = pose.partition("@")
    return outfit if base in closet.FRAMES else None


def studio_main_subject(cid):
    """Her main look's subject line from her Glass Studio project, or "" (no Studio, no project)."""
    try:
        cfg = json.loads((HA_CONFIG / "studio.json").read_text())
        workspace = Path(os.path.expanduser(cfg.get("workspace", "~/choom-studio")))
        project = json.loads((workspace / "studio" / f"{cid}.json").read_text())
        return str(project.get("looks", {}).get("main", {}).get("subject", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def answer_glass(event):
    shown = []  # what the page here was told: the app passes it on to the travel glass (glass_shown)
    try:
        answer = glass_answer(event, shown)
    except Exception as e:  # a broken closet file must not leave her waiting
        answer = {"ok": False, "error": f"the glass couldn't answer ({type(e).__name__})"}
    try:
        request = urllib.request.Request(f"{CHOOM_URL}/api/hologram/glass/result",
                                         data=json.dumps({**answer, "id": event.get("id"), "page": shown}).encode(),
                                         headers={"Content-Type": "application/json"})
        urllib.request.urlopen(request, timeout=15).read()
    except Exception as e:
        latest["glass_error"] = f"{type(e).__name__}: {e}"
    log_entry({"kind": "glass", "choom": event.get("choom"), "op": event.get("op"), "what": event.get("what"),
               "done": answer.get("done"), "ok": answer.get("ok")})


def camera_settings():
    """camera.json (written by tower_eyes.py from the Choom app's Camera tab), or {}."""
    try:
        return json.loads((HA_CONFIG / "camera.json").read_text())
    except (OSError, ValueError):
        return {}


def choom_image(image_id):
    """A picture from the Choom app's gallery as plain image bytes, so the page can draw it (the app
    keeps images as base64 data URIs, and its pages send no CORS headers)."""
    if image_id not in image_cache:
        with urllib.request.urlopen(f"{CHOOM_URL}/api/images/{image_id}", timeout=30) as response:
            record = json.loads(response.read())
        url = record.get("imageUrl") or (record.get("image") or {}).get("imageUrl") or ""
        match = re.match(r"data:(image/[\w.+-]+);base64,(.*)", url, re.S)
        if match:
            image_cache[image_id] = (match.group(1), base64.b64decode(match.group(2)))
        elif url:
            with urllib.request.urlopen(urllib.parse.urljoin(CHOOM_URL, url), timeout=30) as response:
                image_cache[image_id] = (response.headers.get_content_type(), response.read())
        else:
            raise ValueError("no image in the record")
        while len(image_cache) > 6:
            image_cache.pop(next(iter(image_cache)))
    return image_cache[image_id]


def ha_get(base, token, path):
    request = urllib.request.Request(f"{base}{path}", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read())


PRESENT_STATES = ("home", "on", "detected", "occupied", "true")
AWAY_GRACE_S = 120  # gone only after two minutes of absence: phones drop Wi-Fi now and then
ZONE_GAP_S = 25     # a radar zone blinks off between readings: a gap this short doesn't end a stretch
ZONE_SOLID_S = 45   # a stretch this long in a zone is him; a ghost reading (the radar's echo of him
                    # moving in bed, shown in another zone) lasted 15 to 35 s on 2026-10-18
PRESENCE_SAVED = HERE / "presence_state.json"  # where he is as last worked out, kept across relaunches
PRESENCE_KEEP_S = 10 * 60  # a saved state this recent carries on; an older one is read afresh
PRESENCE_SAVE_S = 60       # saved this often, and whenever what the page is told changes


class Presence:
    """Home Assistant's readings, debounced into what the page is told, role by role.
    - Any role: arriving counts after "after" seconds present (at once by default), leaving after
      "away_after" seconds absent (two minutes: phones drop Wi-Fi now and then).
    - A relaunch (every build) carries on from the state the last server saved (presence_state.json,
      if it's under PRESENCE_KEEP_S old). Read afresh, the zones' readings at that moment told the
      page where he was at once: a still sleeper reads empty, so the bed was lost (2026-10-19, 0:38
      and 2:32 am), and a bed zone that blinked on as he shifted in the desk chair beside it put the
      glass to sleep with him at the desk, until he got up (2026-10-25, 6:00 pm). With nothing saved,
      what it reads counts at once, except a bed reading while another zone reads him too.
    - A zone of a room sensor ("zone": true) is where he is in the room. A radar blinks, so a gap
      under ZONE_GAP_S doesn't break a stretch, unless another zone read him meanwhile (turning over
      at the edge of the bed, office and bed blinked by turns), and "after" is one stretch. Settling
      in another zone (it starts to count) ends it at once.
    - A zone that "stays" (the bed) is different, because a tracking radar loses someone lying still:
      the bed zone blinked on for 15 to 90 s whenever he moved and read empty in between, all night.
      It counts once it has been the last place he was seen for "after" seconds (no other zone read
      him since), and it ends only when he settles in another zone or leaves home."""

    KEPT = ("shown", "on_since", "last_on", "absent_since", "place", "place_at")

    def __init__(self):
        self.shown, self.on_since, self.last_on, self.absent_since = {}, {}, {}, {}
        self.place, self.place_at = None, 0.0  # the last place he was seen, and since when
        self.saved_at, self.saved_as = 0.0, None

    def carry_on(self, path, t):
        """Pick up the last server's state, if it's recent. True if it did."""
        try:
            saved = json.loads(path.read_text())
            if not 0 <= t - float(saved["time"]) < PRESENCE_KEEP_S:
                return False
            for key in self.KEPT:
                setattr(self, key, saved[key])
        except (OSError, ValueError, KeyError, TypeError):
            self.__init__()
            return False
        return True

    def save(self, path, t):
        """Kept for the next server: whenever what the page is told or the last place changes, else every
        PRESENCE_SAVE_S."""
        if (self.shown, self.place) == self.saved_as and t - self.saved_at < PRESENCE_SAVE_S:
            return
        try:
            part = path.with_suffix(".part")
            part.write_text(json.dumps({"time": t, **{key: getattr(self, key) for key in self.KEPT}}))
            part.replace(path)
            self.saved_at, self.saved_as = t, (dict(self.shown), self.place)
        except OSError:
            pass

    def update(self, t, seen, entities):
        """seen: role -> True/False/None (unknown) as read at time t. Returns what to tell the page."""
        option = lambda role, key, default: (entities[role].get(key, default)
                                             if isinstance(entities.get(role), dict) else default)
        zones = [role for role in seen if option(role, "zone", False)]
        stays = [role for role in zones if option(role, "stays", False)]
        for role, value in seen.items():
            if value:
                self.on_since.setdefault(role, t)
                self.last_on[role] = t
            elif role in self.on_since and (role not in zones or t - self.last_on[role] >= ZONE_GAP_S
                                            or any(seen.get(other) for other in zones if other != role)):
                del self.on_since[role]
        # A stretch runs from its first reading to its last (a gap only counts once it's bridged).
        stretch = lambda role: self.last_on[role] - self.on_since[role] if role in self.on_since else -1.0
        solid = [role for role in zones if role not in stays and stretch(role) >= ZONE_SOLID_S]
        # The bed is the last place only until another zone reads him, even for a moment. A brush of the
        # bed (walking out past it; up from the desk chair, which touches it; tossing a backpack on it)
        # reads 15-30 s, and then the office and kitchen read him only in short bits, since standing or
        # sitting still the radar loses him: the bed counted with him outside (2026-10-18, 9:16 am) and
        # with him up and about (2026-10-19, 4:17 and 4:26 pm). Back into bed at night is one blip and
        # then nothing (00:49, 02:50), and once the bed counts, ghosts elsewhere don't end it.
        others = [role for role in zones if role not in stays]
        place = (max(solid, key=lambda role: self.on_since[role]) if solid
                 else next((role for role in stays + others if seen.get(role)), self.place))
        if place != self.place:
            self.place, self.place_at = place, t
        now = {}
        for role, value in seen.items():
            was = self.shown.get(role)
            if value is None or was is None:  # unknown, or a server with nothing saved: as it reads, but
                # the bed with another zone reading him too is the chair beside it (2026-10-25, 6:00 pm)
                now[role] = value and not (role in stays and any(seen.get(other) for other in zones if other != role))
            elif was:
                now[role] = True  # leaving is decided below
            elif role in stays:
                now[role] = self.place == role and t - self.place_at >= option(role, "after", 0)
            else:
                now[role] = stretch(role) >= option(role, "after", 0)
        settled = {role for role in zones if now[role] and self.shown.get(role) is False}
        for role, value in seen.items():
            if not (self.shown.get(role) and now[role]):
                self.absent_since.pop(role, None)
            elif role in zones and settled - {role}:
                now[role] = False  # he's settled in another zone
            elif role in stays:
                now[role] = now.get("home") is not False
            elif value:
                self.absent_since.pop(role, None)
            else:
                self.absent_since.setdefault(role, t)
                now[role] = t - self.absent_since[role] < option(role, "away_after", AWAY_GRACE_S)
        # Not home, the bed doesn't count at all. Leaving home ends it (above), but it counted again on the
        # next reading, so it blinked every 5 s: Genesis fell asleep and woke by turns for five minutes
        # (2026-10-27, 9:54 pm, his phone off the home Wi-Fi since the morning).
        if now.get("home") is False:
            for role in stays:
                now[role] = False
        self.shown = dict(now)
        # In bed this moment, for the welcome back: no other zone reads him (getting up into the office,
        # the bed zone still reads him for a few seconds), and the bed does, or still counts him.
        self.in_bed_now = (not any(seen.get(role) for role in zones if role != "bed")
                           and (seen.get("bed") is True or now.get("bed") is True))
        return now


def presence_watch():
    """Donny's presence from Home Assistant, passed to the page when it changes: home (a person
    entity, or the phone's Wi-Fi), and at the desk or in bed (zones of a presence sensor).
    presence.json maps roles to entities, e.g. {"home": {"entity": "sensor.phone_wi_fi_connection",
    "equals": "<home network>"}, "desk": "binary_sensor.desk_zone", "bed": "binary_sensor.bed_zone"}.
    A role can also say {"entity": ..., "after": 60, "away_after": 300}, and "zone": true (one zone of a
    room sensor) and "stays": true (the bed): see Presence.
    Without a "home" role, "home" is the person entity named by "person" (e.g. "person.donny"), else the
    only person in Home Assistant, else one named like HOLOGRAM_OWNER (default "donny"). Checks every 5 s.
    Waits quietly (and picks the files up without a restart) until ha_url and ha_token exist. ha_url should
    be an address that doesn't change: a hostname, or an IP the router always gives Home Assistant (a DHCP
    reservation), since presence and the weather station stop when it moves."""
    last, entities, resolved_at = None, {}, 0.0
    debounce = Presence()
    carried = debounce.carry_on(PRESENCE_SAVED, time.time())
    log_entry({"kind": "presence-start", "carried": carried, **({"shown": debounce.shown, "place": debounce.place} if carried else {})})
    while True:
        try:
            url_file, token_file, map_file = HA_CONFIG / "ha_url", HA_CONFIG / "ha_token", HA_CONFIG / "presence.json"
            missing = [str(f) for f in (url_file, token_file) if not f.exists()]
            if missing:
                latest["presence_state"] = f"waiting for {' and '.join(missing)}"
                time.sleep(60)
                continue
            base, token = url_file.read_text().strip().rstrip("/"), token_file.read_text().strip()
            if time.time() - resolved_at > 600:  # re-read the mapping every 10 minutes
                entities = json.loads(map_file.read_text()) if map_file.exists() else {}
                person = entities.pop("person", None)  # {"person": "person.someone"}: whose home it is
                if "home" not in entities:
                    if person:
                        entities["home"] = person
                    else:  # the only person in Home Assistant, or one named like the owner (Donny here)
                        people = [e for e in ha_get(base, token, "/api/states") if e["entity_id"].startswith("person.")]
                        owner = os.environ.get("HOLOGRAM_OWNER", "donny").lower()
                        named = [e for e in people if owner in (e["entity_id"] + str(e["attributes"].get("friendly_name", ""))).lower()]
                        if named or len(people) == 1:
                            entities["home"] = (named or people)[0]["entity_id"]
                resolved_at = time.time()
            now, gone = {}, []
            for role, spec in entities.items():
                # A role is an entity id (present when it reads home/on/detected/occupied), or
                # {"entity": ..., "equals": value} (present when it reads exactly that, e.g. the
                # phone's Wi-Fi network at home).
                entity = spec["entity"] if isinstance(spec, dict) else spec
                try:
                    raw = str(ha_get(base, token, f"/api/states/{entity}").get("state", ""))
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                    raw = ""  # renamed or removed in Home Assistant: that role is unknown, the others go on
                    gone.append(entity)
                if raw.lower() in ("unavailable", "unknown", ""):
                    now[role] = None
                elif isinstance(spec, dict) and "equals" in spec:
                    now[role] = raw == spec["equals"]
                else:
                    now[role] = raw.lower() in PRESENT_STATES
            latest["zones_now"] = {role: now.get(role) for role in ("kitchen", "bed", "desk") if role in now}  # raw, for kitchen.html
            now = debounce.update(time.time(), now, entities)
            debounce.save(PRESENCE_SAVED, time.time())
            latest["in_bed_now"] = debounce.in_bed_now
            latest["presence_state"] = "watching " + ", ".join(
                f"{role}: {spec['entity'] if isinstance(spec, dict) else spec}" for role, spec in entities.items()) + (
                f"; not found in Home Assistant: {', '.join(gone)}" if gone else "")
            if now != last:
                entry = {"type": "presence", **now, "time": time.strftime("%Y-%m-%dT%H:%M:%S")}
                if desk_check.checked:
                    entry["deskSure"] = desk_check.sure and now.get("desk") is True
                latest["presence"] = entry
                broadcast(entry)
                last = now
        except Exception as e:  # HA restarting, a network drop
            latest["presence_state"] = f"error: {type(e).__name__}: {e}"
            time.sleep(30)
            continue
        time.sleep(5)


# --- Crash recovery -------------------------------------------------------------------------------
# The page posts its status every 2 s, also with the screens dark. When none has come for PAGE_SILENT_S
# (Chrome crashed, the page froze, its graphics were lost for good), launch.sh relaunches everything; it
# stops this server too, so it runs in a session of its own. Not while this launch is still starting, not
# while launch.sh is running anyway, and at most once per PAGE_RELAUNCH_EVERY_S (kept in recovery.log,
# since each relaunch starts a new server). Only the living page is watched: first-light is a test scene.
STARTED_AT = time.time()
PAGE_SILENT_S = 60
PAGE_RELAUNCH_EVERY_S = 10 * 60
STARTING_S = 120
RECOVERY_LOG = HERE / "recovery.log"
# The tower's helpers, kept running one of each: (script, the variable that turns it off in launch.sh).
HELPERS = (("tower_ears.py", "HOLOGRAM_EARS", "ears.log"), ("tower_eyes.py", "HOLOGRAM_EYES", "eyes.log"))
HELPER_RESTARTS = 3              # at most this many restarts of one helper ...
HELPER_WINDOW_S = 10 * 60        # ... in this long; then it's left down (and logged)
# A deaf page (2026-11-24): it went on posting its status and moving, but stopped hearing /events at 09:59,
# so the Choom app's turns, presence and gaze never reached it. It missed three of Genesis's turns while
# the voice hand-off still said the glass speaks: Brave kept quiet, she was never heard, and the quiet-turn
# rotation left Aloy on. Restart the glass cured it. Now the server ticks every 15 s, the page reports
# feedS (seconds since it last heard anything) and reopens its feed itself at 40 s; at PAGE_DEAF_VOICE_S
# the browsers get the voice back (voice_heartbeat), at PAGE_DEAF_S it's relaunched like a silent page,
# and no more than PAGE_DEAF_RELAUNCHES times in an hour (one that doesn't cure it isn't repeated all day).
PAGE_DEAF_VOICE_S = 45
PAGE_DEAF_S = 90
PAGE_DEAF_RELAUNCHES = 3


def page_deaf(status):
    """Seconds since the page last heard its feed, from its status (0 if it doesn't say: an older page)."""
    seconds = status.get("feedS")
    return seconds if isinstance(seconds, (int, float)) else 0


def deaf_relaunches(now):
    """Relaunches for a deaf page in the last hour (recovery.log)."""
    count = 0
    try:
        for line in RECOVERY_LOG.read_text().splitlines():
            entry = json.loads(line)
            if entry.get("action") == "page relaunch" and "deaf_s" in entry and \
                    now - time.mktime(time.strptime(entry["time"], "%Y-%m-%dT%H:%M:%S")) < 3600:
                count += 1
    except (OSError, ValueError, KeyError):
        pass
    return count


def recovery_note(entry):
    """A line in recovery.log (what was done and when) and in telemetry.log."""
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **entry}
    with open(RECOVERY_LOG, "a") as f:
        f.write(json.dumps(entry) + "\n")
    write_log({"kind": "recovery", **entry})


def last_page_relaunch():
    try:
        for line in reversed(RECOVERY_LOG.read_text().splitlines()):
            entry = json.loads(line)
            if entry.get("action") == "page relaunch":
                return time.mktime(time.strptime(entry["time"], "%Y-%m-%dT%H:%M:%S"))
    except (OSError, ValueError, KeyError):
        pass
    return 0.0


def pids_of(script):
    out = subprocess.run(["pgrep", "-f", "--", str(HERE / script)], capture_output=True, text=True).stdout
    return [int(p) for p in out.split() if int(p) != os.getpid()]


def page_watch():
    while True:
        time.sleep(10)
        try:
            now = time.time()
            if now - STARTED_AT < STARTING_S:
                continue
            page = ((latest.get("start") or {}).get("page")) or "living"
            silent = now - received_at.get("status", STARTED_AT)
            status = latest.get("status") or {}
            deaf = page_deaf(status) if silent < 10 else 0  # reporting, but not hearing its feed
            if page != "living" or (silent < PAGE_SILENT_S and deaf < PAGE_DEAF_S):
                continue
            if now - last_page_relaunch() < PAGE_RELAUNCH_EVERY_S:
                continue
            if silent < PAGE_SILENT_S and deaf_relaunches(now) >= PAGE_DEAF_RELAUNCHES:
                latest["page_watch_error"] = f"deaf for {round(deaf)} s; {PAGE_DEAF_RELAUNCHES} relaunches this hour, left as is"
                continue
            if subprocess.run(["pgrep", "-f", "--", r"launch\.sh( |$)"], capture_output=True).returncode == 0:
                continue  # a relaunch is under way (also "./launch.sh living" from relaunch_when_quiet.sh)
            recovery_note({"action": "page relaunch", **({"silent_s": round(silent)} if silent >= PAGE_SILENT_S
                                                          else {"deaf_s": round(deaf), "choom": status.get("choom")})})
            subprocess.Popen([str(HERE / "launch.sh"), "living"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)
        except Exception as e:
            latest["page_watch_error"] = f"{type(e).__name__}: {e}"


def helper_watch():
    """Exactly one tower_ears and one tower_eyes: a dead one is started again (logs appended), a second one
    is stopped (the newer). launch.sh starts them; this keeps them up between relaunches."""
    restarts = {}
    python = HERE / ".venv-ears" / "bin" / "python"
    while True:
        time.sleep(30)
        try:
            if time.time() - STARTED_AT < STARTING_S or not python.exists():
                continue
            for script, switch, log_name in HELPERS:
                if os.environ.get(switch, "1") == "0":
                    continue
                pids = pids_of(script)
                if len(pids) > 1:
                    ages = {p: float((Path("/proc") / str(p) / "stat").read_text().split()[21]) for p in pids}
                    for extra in sorted(pids, key=lambda p: ages[p])[1:]:  # keep the one started first
                        os.kill(extra, 15)
                        recovery_note({"action": "stopped a second", "helper": script, "pid": extra})
                elif not pids:
                    recent = [t for t in restarts.get(script, []) if time.time() - t < HELPER_WINDOW_S]
                    if len(recent) >= HELPER_RESTARTS:
                        latest[f"{script}_down"] = f"died {len(recent)} times in {HELPER_WINDOW_S // 60} min; left down"
                        continue
                    restarts[script] = recent + [time.time()]
                    with open(HERE / log_name, "a") as log:
                        log.write(f"\n== {time.strftime('%Y-%m-%d %H:%M:%S')} restarted by server.py ==\n")
                        log.flush()
                        subprocess.Popen([str(python), str(HERE / script)], stdin=subprocess.DEVNULL, stdout=log,
                                         stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
                    recovery_note({"action": "restarted", "helper": script})
        except Exception as e:
            latest["helper_watch_error"] = f"{type(e).__name__}: {e}"


def synthesize(text, voice):
    """WAV bytes for `text` in `voice`, via the Choom app (which cleans text and calls Chatterbox)."""
    body = json.dumps({"text": text, "voice": voice}).encode()
    request = urllib.request.Request(f"{CHOOM_URL}/api/tts", data=body,
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as response:
        result = json.loads(response.read())
    if not result.get("success") or not result.get("audio"):
        raise RuntimeError(result.get("error") or "no audio")
    return base64.b64decode(result["audio"])


# --- The kitchen screen -----------------------------------------------------------------------
# kitchen.html runs on the 2560 x 720 touch bar standing upright on the tower's kitchen side ("Tower
# Spine", Donny, Nov 19 2026). Core is a cutaway of the tower (the fan controller's air readings, the GPU,
# who's on the glass from /status); Kitchen has the weather, timers, the kitchen speaker and lights; The
# girls shows each Choom in what she has on. Read here only while the page asks, and only what the scene
# on screen needs, so a dark kitchen screen costs nothing.
# kitchen.json (beside ha_url) names Home Assistant's entities, e.g. {"weather": "weather.home",
# "music": "media_player.kitchen", "lights": [["light.kitchen_lights", "Kitchen"], ...]}; the page can switch
# only the lights listed there.
KITCHEN_FAN = (("rpm", "rpm"), ("intake", "intake_temp"), ("exhaust", "exhaust_temp"), ("delta", "delta"),
               ("command", "command"), ("fault", "fault"))  # tower-fan.yaml's sensors, found by name in HA
KITCHEN_SCENES = ("core", "kitchen", "girls")
kitchen_cache = {"ha_at": 0.0, "fan_ids": {}, "sun": {}, "forecast": [], "forecast_at": 0.0}
kitchen_scene_cache = {}  # scene -> (when, data)


def kitchen_config():
    try:
        return json.loads((HA_CONFIG / "kitchen.json").read_text())
    except (OSError, ValueError):
        return {}


def ha_login():
    url_file, token_file = HA_CONFIG / "ha_url", HA_CONFIG / "ha_token"
    if not (url_file.exists() and token_file.exists()):
        return None, None
    return url_file.read_text().strip().rstrip("/"), token_file.read_text().strip()


def ha_post(base, token, path, body):
    request = urllib.request.Request(f"{base}{path}", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as response:
        text = response.read()
        return json.loads(text) if text else {}


def kitchen_gpu():
    out = subprocess.run(["nvidia-smi", "--query-gpu=power.draw,power.limit,temperature.gpu,memory.used,"
                          "memory.total,utilization.gpu,fan.speed", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=5).stdout.strip().splitlines()[0]
    watts, limit, temp, used, total, util, fan = [v.strip() for v in out.split(",")]
    return {"watts": round(float(watts)), "limit": round(float(limit)), "temp": int(temp), "mem_used": int(used),
            "mem_total": int(total), "util": int(util), "fan": int(fan) if fan.isdigit() else None}


def kitchen_state(scene):
    scene = scene if scene in KITCHEN_SCENES else "core"
    now = time.time()
    when, cached = kitchen_scene_cache.get(scene, (0.0, None))
    if cached is not None and now - when < 2.5:
        return cached
    data = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "scene": scene, "zones_now": latest.get("zones_now") or {}}
    if scene == "core":
        try:
            data["gpu"] = kitchen_gpu()
        except Exception as e:
            data["gpu_error"] = f"{type(e).__name__}: {e}"
    base, token = ha_login()
    cfg = kitchen_config()
    if base:
        try:
            if now - kitchen_cache["ha_at"] > 600:  # look the fan controller and the sun up every 10 minutes
                kitchen_cache["ha_at"] = now
                states = ha_get(base, token, "/api/states")
                ids = {}
                for st in states:
                    eid = st["entity_id"]
                    if not eid.startswith(("sensor.", "binary_sensor.")) or "tower" not in eid or "camera" in eid:
                        continue
                    for key, word in KITCHEN_FAN:
                        if word in eid and key not in ids:
                            ids[key] = eid
                kitchen_cache["fan_ids"] = ids
                sun = next((st for st in states if st["entity_id"] == "sun.sun"), None)
                kitchen_cache["sun"] = {k: sun["attributes"].get(k) for k in ("next_setting", "next_rising")} if sun else {}
            data["sun"] = kitchen_cache["sun"]
            if scene == "core":
                fan = {}
                for key, eid in kitchen_cache["fan_ids"].items():
                    st = ha_get(base, token, f"/api/states/{eid}")
                    raw = st.get("state")
                    try:
                        fan[key] = float(raw)
                    except (TypeError, ValueError):
                        fan[key] = raw
                    # Kept in °C here, like the firmware's thresholds; kitchen.js shows them in °F.
                    # HA has the DHT22s in the house's °F, and the board sends ΔT in °F since Nov 22
                    # (a difference: x 1.8, no 32° offset)
                    if isinstance(fan[key], float) and (st.get("attributes") or {}).get("unit_of_measurement") == "°F":
                        if key in ("intake", "exhaust"):
                            fan[key] = round((fan[key] - 32) * 5 / 9, 2)
                        elif key == "delta":
                            fan[key] = round(fan[key] / 1.8, 2)
                data["fan"] = fan or None  # None until the fan controller is in Home Assistant
            if scene == "kitchen":
                data.update(kitchen_home(base, token, cfg, now))
        except Exception as e:
            data["ha_error"] = f"{type(e).__name__}: {e}"
    if scene == "girls":
        data["girls"] = kitchen_girls()
        data["studio"] = studio_now()
    kitchen_scene_cache[scene] = (now, data)
    return data


def kitchen_home(base, token, cfg, now):
    """The Kitchen scene's Home Assistant part: the forecast (every 15 minutes), the speaker, the lights."""
    out = {}
    weather = cfg.get("weather")
    if weather and now - kitchen_cache["forecast_at"] > 900:
        kitchen_cache["forecast_at"] = now
        answer = ha_post(base, token, "/api/services/weather/get_forecasts?return_response",
                         {"entity_id": weather, "type": "hourly"})
        hours = (answer.get("service_response") or {}).get(weather, {}).get("forecast") or []
        kitchen_cache["forecast"] = [{k: h.get(k) for k in ("datetime", "condition", "temperature", "precipitation_probability",
                                                             "wind_speed", "wind_gust_speed", "wind_bearing", "is_daytime")}
                                     for h in hours[:13]]
    out["forecast"] = kitchen_cache["forecast"]
    if weather:
        w = ha_get(base, token, f"/api/states/{weather}")
        out["weather_now"] = {"condition": w.get("state"), "temperature": w["attributes"].get("temperature")}
    if cfg.get("music"):
        m = ha_get(base, token, f"/api/states/{cfg['music']}")
        a = m.get("attributes", {})
        art = a.get("entity_picture") or ""
        out["music"] = {"state": m.get("state"), "title": a.get("media_title"), "artist": a.get("media_artist"),
                        "volume": a.get("volume_level"), "position": a.get("media_position"),
                        "duration": a.get("media_duration"), "updated": a.get("media_position_updated_at"),
                        "art": art if art.startswith("http") else None, "name": a.get("friendly_name")}
    lights = []
    for entity, name in cfg.get("lights") or []:
        try:
            lights.append({"entity": entity, "name": name, "on": ha_get(base, token, f"/api/states/{entity}").get("state") == "on"})
        except urllib.error.HTTPError:
            lights.append({"entity": entity, "name": name, "on": None})
    out["lights"] = lights
    return out


def kitchen_action(entry):
    """A tap on the Kitchen scene: a light listed in kitchen.json switched, or the speaker played, paused,
    skipped or turned up or down. Returns (answer, HTTP status)."""
    base, token = ha_login()
    cfg = kitchen_config()
    if not base:
        return {"error": "Home Assistant isn't set up here"}, 503
    try:
        if entry.get("do") == "light":
            entity = entry.get("entity")
            if entity not in [e for e, _ in cfg.get("lights") or []]:
                return {"error": "not one of the kitchen lights"}, 400
            ha_post(base, token, f"/api/services/{entity.split('.')[0]}/toggle", {"entity_id": entity})
        elif entry.get("do") == "music" and cfg.get("music"):
            service = {"play_pause": "media_play_pause", "next": "media_next_track", "previous": "media_previous_track",
                       "volume": "volume_set"}.get(entry.get("cmd"))
            if not service:
                return {"error": "unknown speaker command"}, 400
            body = {"entity_id": cfg["music"]}
            if service == "volume_set":
                body["volume_level"] = max(0.0, min(1.0, float(entry.get("value", 0))))
            ha_post(base, token, f"/api/services/media_player/{service}", body)
        else:
            return {"error": "unknown action"}, 400
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}, 502
    kitchen_scene_cache.pop("kitchen", None)  # the next look shows the change
    log_entry({"kind": "kitchen-action", **{k: entry.get(k) for k in ("do", "entity", "cmd")}})
    return {"ok": True}, 200


# A kitchen timer's chime, from the tower speaker (the NUC's own sound out). The page used to play it itself,
# which was the tower speaker while it ran on the NUC; since Dec 30 2026 it runs on the Spine's own Pi, which
# has no speaker, so it asks for it here. The same three notes the page played (880, 1175, 1568 Hz, 0.28 s
# apart), made once into .kitchen-cache/chime.wav. At most one every 2 s, whoever asks.
kitchen_chime_at = [0.0]


def kitchen_chime():
    now = time.time()
    if now - kitchen_chime_at[0] < 2:
        return
    kitchen_chime_at[0] = now
    path = KITCHEN_CACHE_DIR / "chime.wav"
    if not path.exists():
        import array, math, wave
        rate = 48000
        samples = [0.0] * int(rate * 1.15)
        for at, freq in ((0.0, 880), (0.28, 1175), (0.56, 1568)):
            start = int(at * rate)
            for i in range(int(0.5 * rate)):
                t = i / rate
                level = 0.0001 * 3500 ** (t / 0.02) if t < 0.02 else 0.35 * (0.0001 / 0.35) ** ((t - 0.02) / 0.48)
                samples[start + i] += level * math.sin(2 * math.pi * freq * t)
        KITCHEN_CACHE_DIR.mkdir(exist_ok=True)
        with wave.open(str(path.with_suffix(".tmp")), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(array.array("h", (max(-32767, min(32767, int(v * 32767))) for v in samples)).tobytes())
        path.with_suffix(".tmp").replace(path)
    try:
        subprocess.Popen(["pw-play", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as e:
        log_entry({"kind": "error", "message": f"kitchen chime: {e}"})


# The girls: each Choom in what she has on. The glass page reports it in its status (living.js wearingNow:
# the one on the glass in the clip she's in, the others as last seen there or in clothes they chose since);
# her picture and the words for it come from her Glass Studio project. Clothes she wears only when she
# chooses them (chosen…) show her usual picture here, since anyone in the kitchen can see this screen.
KITCHEN_CACHE_DIR = HERE / ".kitchen-cache"
girls_cache = {"at": 0.0, "projects": {}, "clips": {}}
WAIST_UP = ("main", "relaxed")
NOT_PLACES = ("main", "relaxed", "full", "asleep", "gone", "circle", "circleside", "campfire")


def studio_workspace():
    try:
        cfg = json.loads((HA_CONFIG / "studio.json").read_text())
        return Path(os.path.expanduser(cfg.get("workspace", "~/choom-studio")))
    except (OSError, ValueError):
        return None


def girl_look(project, pose, chosen):
    """The look whose picture shows her as she is: her waist-up look in those clothes."""
    looks = project.get("looks", {})
    usual = "main" if "main" in looks else next(iter(looks), "main")
    pose = pose or usual
    base, _, outfit = pose.partition("@")
    if chosen:
        outfit = chosen
    if outfit.startswith("chosen"):
        return usual, True
    if base not in NOT_PLACES and pose in looks:  # at a place, in its own clothes or clothes for it
        return pose, False
    if base == "campfire" and "campfire" in looks:
        return "campfire", False
    if not outfit:
        return usual, False
    for home in ("relaxed", "main") if f"relaxed@{outfit}" in looks else ("main", "relaxed"):
        if f"{home}@{outfit}" in looks and looks[f"{home}@{outfit}"].get("picture"):
            return f"{home}@{outfit}", False
    return usual, False


def garment(text, usual=""):
    """Her clothes in a few words (tools/closet.py short_wear): "light denim jacket"."""
    return closet.short_wear(text, usual)


def look_wear(look):
    """A Studio look's own words for what she wears in it ("" for her usual look)."""
    return str(look.get("wearing") or "")


def kitchen_girls():
    now = time.time()
    workspace = studio_workspace()
    for cid in ("aloy", "optic", "genesis", "eve") if workspace else ():  # her project, re-read when the Studio writes it
        try:
            path = workspace / "studio" / f"{cid}.json"
            stamp = path.stat().st_mtime
            if (girls_cache["projects"].get(cid) or {}).get("stamp") != stamp:
                project = json.loads(path.read_text())
                clips = project.get("clips", {})
                girls_cache["projects"][cid] = {
                    "stamp": stamp, "looks": {k: {"picture": v.get("picture"), "wearing": look_wear(v)} for k, v in project.get("looks", {}).items()},
                    "planned": sum(1 for c in clips.values() if c.get("status") == "planned"),
                    "queued": {n: c.get("queue") for n, c in clips.items() if c.get("status") == "queued"}}  # clip -> its render queue
        except (OSError, ValueError):
            pass
    if now - girls_cache["at"] > 120 and workspace:  # clip counts and closets, every two minutes
        girls_cache["at"] = now
        for cid in ("aloy", "optic", "genesis", "eve"):
            try:
                girls_cache["clips"][cid] = len(json.loads((HERE / "portraits" / cid / "alive.json").read_text()).get("clips", []))
            except (OSError, ValueError):
                pass
            try:  # the glass's closet: what she wears in each outfit, in the words the girls see too
                girls_cache.setdefault("closets", {})[cid] = json.loads((HERE / "portraits" / cid / "closet.json").read_text())
            except (OSError, ValueError):
                pass
    status = latest.get("status") or {}
    wearing, on_glass = latest.get("wearing") or {}, status.get("choom")
    names = (latest.get("start") or {}).get("chooms") or ["Aloy", "Optic", "Genesis", "Eve"]
    girls = []
    for name in names:
        cid = name.lower()
        project = girls_cache["projects"].get(cid)
        if not project:
            continue
        seen = wearing.get(name) or {}
        pose = seen.get("pose") if isinstance(seen, dict) else None
        look, chose_privately = girl_look(project, pose, seen.get("chosen") if isinstance(seen, dict) else None)
        base = (pose or "main").split("@")[0]
        closet = girls_cache.get("closets", {}).get(cid) or {}
        outfit = look.split("@", 1)[1] if "@" in look else ""
        described = (closet.get("looks", {}).get(outfit) or {}).get("wearing") if outfit else closet.get("usual")
        words = garment(described or project["looks"].get(look, {}).get("wearing"), closet.get("usual", ""))
        if chose_privately or not words:
            words = "her usual clothes"
        if name == on_glass and not status.get("glassOff"):
            mood = status.get("mood")
            state = "talking at the glass" if mood == "speaking" else "thinking" if mood == "thinking" else \
                "listening" if status.get("listening") else "on the glass"
        elif base == "asleep":
            state = "asleep"
        elif base not in NOT_PLACES or base == "campfire":
            state = f"at her {base}"
        else:
            state = "off the glass for now"
        girls.append({"name": name, "id": cid, "look": look, "wearing": words, "state": state,
                      "onGlass": name == on_glass, "clips": girls_cache["clips"].get(cid),
                      "planned": project.get("planned", 0),
                      "picture": f"/kitchen-picture/{cid}/{urllib.parse.quote(look)}"})
    return girls


STUDIO_URL = "http://127.0.0.1:8767"


def studio_now():
    """What Glass Studio is doing now, for the bottom of The girls: a clip rendering (whose, which, how far,
    the time left), a build, a picture being drawn for a Choom, and what waits after them. None if the
    Studio isn't answering."""
    try:
        with urllib.request.urlopen(f"{STUDIO_URL}/api/jobs", timeout=3) as response:
            jobs = json.loads(response.read()).get("jobs", [])
    except Exception:
        return None
    queues = {}
    for cid, project in girls_cache["projects"].items():
        for clip, queue in (project.get("queued") or {}).items():
            queues.setdefault(queue, []).append({"choom": cid.capitalize(), "clip": clip.split("_", 1)[1] if "_" in clip else clip})
    out = []
    for job in jobs:
        if job.get("status") not in ("running", "waiting", "paused"):
            continue
        kind, args, progress = job.get("kind"), job.get("args") or {}, job.get("progress") or {}
        item = {"kind": kind, "status": job["status"], "step": progress.get("step"), "left": progress.get("left"),
                "done": progress.get("done"), "total": progress.get("total")}
        if kind == "render":
            item["clips"] = queues.get(args.get("queue"), [])
        elif kind in ("build", "review", "relaunch"):
            item["choom"] = (args.get("choom") or ",".join(args.get("chooms") or [])).capitalize()
        elif kind == "selfie":
            item["label"] = args.get("label")
        else:
            continue
        out.append(item)
    return out


def kitchen_picture(cid, look):
    """Her look's picture made small for the kitchen screen (330 x 440, 3:4), kept in .kitchen-cache."""
    project = girls_cache["projects"].get(cid) or {}
    picture = (project.get("looks", {}).get(look) or {}).get("picture")
    workspace = studio_workspace()
    if not picture or not workspace:
        return None
    source = workspace / "clean" / picture
    stamp = int(source.stat().st_mtime)
    KITCHEN_CACHE_DIR.mkdir(exist_ok=True)
    small = KITCHEN_CACHE_DIR / f"{cid}_{re.sub(r'[^a-z0-9@_-]', '_', look)}_{stamp}.jpg"
    if not small.exists():
        from PIL import Image
        im = Image.open(source).convert("RGB")
        w, h = im.size
        if w / h > 0.75:
            nw = round(h * 0.75)
            im = im.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
        else:
            nh = round(w / 0.75)
            im = im.crop((0, 0, w, nh))  # keep her face: crop from the bottom
        im.resize((330, 440), Image.LANCZOS).save(small, quality=85)
    return small.read_bytes()


# --- HTTP ----------------------------------------------------------------------------------
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(HERE), **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/living.html")
            self.end_headers()
            return
        if self.path == "/calibration.json":
            return self._send_json(json.loads(CALIBRATION.read_text()))
        if self.path.split("?")[0] == "/status":  # kitchen.js adds ?lit=0/1 (for the kitchen door)
            talking = tower_talk["open"] and time.time() - max(tower_talk["at"], ears_at[0]) < TOWER_TALK_STALE_S
            return self._send_json({**latest, "buttons": buttons, "choom_feed": choom_feed,
                                    "tower_conversation": {"open": talking},
                                    "spoken": [text for at, text in list(spoken) if time.time() - at < SPOKEN_S]})
        if self.path == "/events":
            return self._stream_events()
        if self.path.startswith("/kitchen-state"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            return self._send_json(kitchen_state((query.get("scene") or ["core"])[0]))
        if self.path.startswith("/kitchen-picture/"):
            parts = self.path.split("/")
            data = kitchen_picture(parts[2], urllib.parse.unquote(parts[3])) if len(parts) == 4 and parts[2].isalpha() else None
            if not data:
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if self.path.startswith("/choom-image/"):
            image_id = self.path[len("/choom-image/"):]
            if not IMAGE_ID.fullmatch(image_id):
                return self.send_error(400)
            try:
                content_type, data = choom_image(image_id)
            except Exception as e:
                self._log({"kind": "error", "message": f"picture {image_id}: {type(e).__name__}"})
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        return super().do_GET()

    def do_POST(self):
        if self.path not in ("/log", "/control", "/speak", "/simulate", "/ears", "/eyes", "/glass", "/kitchen-action",
                             "/kitchen-chime"):
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        try:
            entry = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self.send_error(400)
            return
        if self.path == "/speak":
            text = str(entry.get("text", ""))
            started = time.time()
            try:
                audio = synthesize(text, entry.get("voice") or "sophie")
            except (urllib.error.URLError, RuntimeError, ValueError, OSError) as e:
                self._log({"kind": "speak", "chars": len(text), "ms": round((time.time() - started) * 1000), "error": str(e)})
                return self._send_json({"error": str(e)}, status=502)
            self._log({"kind": "speak", "chars": len(text), "ms": round((time.time() - started) * 1000)})
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(audio)))
            self.end_headers()
            self.wfile.write(audio)
            return
        if self.path == "/kitchen-action":
            # Only from the kitchen page itself: another web page open on this machine can't switch his lights.
            if self.headers.get("Origin") not in (None, f"http://127.0.0.1:{self.server.server_port}"):
                return self._send_json({"error": "not from the kitchen screen"}, status=403)
            answer, code = kitchen_action(entry)
            return self._send_json(answer, status=code)
        if self.path == "/kitchen-chime":
            kitchen_chime()
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/glass":
            # Test hook: a Choom's glass request without the Choom app, e.g. {"choom": "genesis", "op": "move",
            # "what": "twirl"}; answered here instead of to the Mac.
            return self._send_json(glass_answer(entry))
        if self.path == "/simulate":
            # Test hook: inject a Choom-app event, e.g. {"event": "content", "choom": "aloy", ...}
            broadcast({**entry, "type": "choom"})
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/ears":
            # tower_ears.py: "OK Eve" heard at the tower. The page shows her listening (and brings her
            # to the glass); the screens wake. Only events are logged, never what was said.
            event, choom = entry.get("event"), entry.get("choom")
            if event in ("wake", "heard"):  # Donny himself talking at the tower keeps the screens lit
                tower_heard[0] = time.time()
            if event == "wake":
                wake_screen("tower")
            if event != "voice":
                ears_at[0] = time.time()
            if event in ("wake", "window", "invited") or (event == "listen" and entry.get("listening") is True):
                tower_talk.update(open=True, at=time.time())
            elif event in ("window_closed", "invited_done") or (event == "listen" and entry.get("listening") is False):
                tower_talk.update(open=False, at=time.time())
            if event == "invited_done":  # his conversation with whoever welcomed him back is over
                threading.Thread(target=resume_rooms, args=("tower",), daemon=True).start()
            if event in ("window", "window_closed"):  # the reply window opening, or closing unheard
                broadcast({"type": "control", "chime": "open" if event == "window" else "close"})
            if event == "voice":  # someone is talking near the tower: no screensaver turn now
                broadcast({"type": "control", "activity": True})
                # Counted, and logged at most every 5 minutes: how often the tower thinks it hears
                # talking (a build's fans, him turning over in bed at night?).
                voice_heard["count"] += 1
                if time.time() - voice_heard["at"] >= 300:
                    log_entry({"kind": "ears", "event": "voice", "count": voice_heard["count"]})
                    voice_heard.update(count=0, at=time.time())
                self.send_response(204)
                self.end_headers()
                return
            if event in ("wake", "listen"):
                broadcast({"type": "choom", "event": "listening", "source": "mic", "tower": True,
                           "wake": event == "wake",  # only the wake phrase itself may interrupt her
                           "group": choom == "Chooms",  # "OK Chooms": the room, all four listen
                           "listening": event == "wake" or entry.get("listening") is True,
                           "choom": choom, "chatId": None, "roomId": None})
            self._log({"kind": "ears", "event": event, "choom": choom,
                       **{k: entry[k] for k in ("message", "seconds", "voiced", "ended", "floor") if k in entry}})
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/eyes":
            # tower_eyes.py: Donny looking at the glass or away, his face there or gone, a camera plugged
            # in or out. It sends the whole state on each change and every 30 s; only changes are passed
            # to the page and logged. Only that state comes here: the pictures it serves go to the Choom
            # app (its Camera tab, the Chooms' snapshots) through answer_camera, and none is ever kept.
            if "camera" in entry and entry["camera"] != latest.get("eyes_camera"):
                latest["eyes_camera"] = entry["camera"]
                self._log({"kind": "eyes", "camera": entry["camera"]})
            if "looking" in entry or "face" in entry:
                gaze = {"looking": entry.get("looking") is True, "face": entry.get("face") is True}
                if gaze != latest.get("gaze"):
                    latest["gaze"] = gaze
                    broadcast({"type": "gaze", **gaze})
                    self._log({"kind": "eyes", **gaze})
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/control" and isinstance(entry.get("welcomeTest"), (int, float)):
            # {"welcomeTest": 30}: send a real welcome back now, as if he'd been away that many minutes
            threading.Thread(target=send_welcome, args=(entry["welcomeTest"] * 60, None), daemon=True).start()
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/control" and isinstance(entry.get("deafTest"), (int, float)):
            # {"deafTest": 50}: the page's feed is held that long (at most 5 minutes), as if it had stopped
            # hearing it: tries the page's reopen (40 s), the voice hand-back (45 s), the relaunch (90 s).
            deaf_test_until[0] = time.time() + min(max(entry["deafTest"], 0), 300)
            log_entry({"kind": "glass-deaf", "test_s": entry["deafTest"]})
            self.send_response(204)
            self.end_headers()
            return
        if self.path == "/control":
            # e.g. {"choom": "genesis"}, {"action": "next"}, {"listening": true}
            broadcast({**entry, "type": "control"})
            self.send_response(204)
            self.end_headers()
            return
        if entry.get("kind") == "status" and "wearing" in entry:
            latest["wearing"] = entry.pop("wearing")  # for the kitchen screen; kept out of telemetry.log
        if entry.get("kind") == "status":
            previous = (latest.get("status") or {}).get("voiceOn")
            if previous is not None and previous != entry.get("voiceOn"):
                heartbeat_now.set()
        self._log(entry)
        self.send_response(204)
        self.end_headers()

    def _log(self, entry):
        entry.setdefault("time", time.strftime("%Y-%m-%dT%H:%M:%S"))
        latest[entry.get("kind", "unknown")] = entry
        received_at[entry.get("kind", "unknown")] = time.time()
        write_log(entry)

    def _stream_events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        q = queue.Queue()
        for event in replay_state():  # what a page that just started can't know yet
            q.put(json.dumps(event))
        with clients_lock:
            clients.add(q)
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    chunk = f"data: {q.get(timeout=15)}\n\n".encode()
                except queue.Empty:  # a tick the page can see (a ": ping" comment never reaches its script)
                    chunk = b'data: {"type": "tick"}\n\n'
                while time.time() < deaf_test_until[0]:  # /control {"deafTest": s}
                    time.sleep(0.5)
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with clients_lock:
                clients.discard(q)

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        pass


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # The page closing a connection mid-file (a reload, a video swapped out) is routine; anything
        # else still prints its traceback to server.log.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


# --- The kitchen door --------------------------------------------------------------------------
# Since Dec 30 2026 the kitchen screen ("Tower Spine") hangs off its own Raspberry Pi 4 (mypie4) instead of
# the NUC: its touch controller made up touches that held the desk's mouse, and it was one more screen to
# put back after every wake. The Pi's kiosk opens kitchen.html through this second listener on the NUC's
# network address. It answers only the Pi, and only what the kitchen page uses: its own files, a short
# /status, /kitchen-state, the girls' pictures, the lights and speaker, the timer chime, and "Bring her to
# the Glass". Everything else stays on 127.0.0.1 as before. The page says with each /status whether it's
# lit; the Pi's spine/blank.py reads that from /kitchen-screen and switches the screen itself off while
# the page is dark (Donny, Dec 30: blank it when he isn't in the kitchen; the radar wakes it).
# kitchen.json: "screen": {"pi": "192.168.1.68", "listen": "192.168.1.23", "port": 8768}. Without it, no door.
KITCHEN_DOOR_FILES = ("/kitchen.html", "/kitchen.js")
KITCHEN_DOOR_FOLDERS = ("/vendor/fonts/",)
KITCHEN_DOOR_GIRLS = ("aloy", "optic", "genesis", "eve")


def kitchen_door_status():
    """What kitchen.js reads from /status, and nothing more (no feed, no words spoken)."""
    st = latest.get("status") or {}
    return {"status": {k: st.get(k) for k in ("choom", "mood", "listening", "glassOff")},
            "weather": latest.get("weather"),
            "presence": {"bed": (latest.get("presence") or {}).get("bed")},
            "zones_now": {"kitchen": (latest.get("zones_now") or {}).get("kitchen")},
            "toggle": latest.get("toggle")}


class KitchenDoorHandler(Handler):
    def _from_pi(self):
        if self.client_address[0] in self.server.pi_hosts:
            return True
        self.server.look_again.set()  # the Pi may have a new address: look its name up again now
        self.send_error(403)
        return False

    def do_HEAD(self):
        self.send_error(405)

    def do_GET(self):
        if not self._from_pi():
            return
        raw = urllib.parse.urlparse(self.path).path
        clean = posixpath.normpath(urllib.parse.unquote(raw))
        if clean in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/kitchen.html")
            self.end_headers()
            return
        if clean == "/status":
            lit = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("lit")
            if lit:  # the page says whether it's lit with each look (every 2 s)
                self.server.page = (lit[0] == "1", time.time())
            return self._send_json(kitchen_door_status())
        if clean == "/kitchen-screen":  # for the Pi's spine/blank.py: switch the screen off while the page is dark
            page_lit, at = self.server.page
            return self._send_json({"lit": page_lit, "age": round(time.time() - at, 1) if at else None})
        if clean == "/kitchen-state" or clean.startswith("/kitchen-picture/"):
            return super().do_GET()
        if clean == raw and (clean in KITCHEN_DOOR_FILES or clean.startswith(KITCHEN_DOOR_FOLDERS)) \
                and (HERE / clean.lstrip("/")).is_file():
            return super().do_GET()
        return self.send_error(404)

    def do_POST(self):
        if not self._from_pi():
            return
        if self.path not in ("/kitchen-action", "/kitchen-chime", "/control"):
            return self.send_error(404)
        length = int(self.headers.get("Content-Length", 0))
        if length > 4096:
            return self.send_error(413)
        try:
            entry = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self.send_error(400)
        if not isinstance(entry, dict):
            return self.send_error(400)
        if self.path == "/kitchen-action":
            if self.headers.get("Origin") not in (None, self.server.origin):
                return self._send_json({"error": "not from the kitchen screen"}, status=403)
            answer, code = kitchen_action(entry)
            return self._send_json(answer, status=code)
        if self.path == "/kitchen-chime":
            kitchen_chime()
        elif set(entry) == {"choom"} and entry["choom"] in KITCHEN_DOOR_GIRLS:  # /control: "Bring her to the Glass"
            broadcast({"choom": entry["choom"], "type": "control"})
        else:
            return self.send_error(403)
        self.send_response(204)
        self.end_headers()


def kitchen_door_hosts(names):
    """The Pi's addresses. "pi" may be an address or a name: the Starlink router can't reserve addresses,
    so the Pi is found by its own name on the network (raspberrypi.local, avahi) wherever it is today."""
    found = set()
    for name in names:
        try:
            found |= {info[4][0] for info in socket.getaddrinfo(name, None, socket.AF_INET)}
        except OSError:
            pass
    return found


def kitchen_door():
    screen = kitchen_config().get("screen") or {}
    pi = screen.get("pi")
    if not pi:
        return
    names = [pi] if isinstance(pi, str) else list(pi)
    listen, port = screen.get("listen", "0.0.0.0"), int(screen.get("port", 8768))
    while True:
        try:
            door = Server((listen, port), KitchenDoorHandler)
        except OSError as e:  # the network not up yet after a start-up, or the port taken
            log_entry({"kind": "error", "message": f"kitchen door {listen}:{port}: {e}"})
            time.sleep(30)
            continue
        door.pi_hosts = kitchen_door_hosts(names)
        door.look_again = threading.Event()
        door.page = (None, 0.0)  # (the page lit?, when it last said)
        door.origin = f"http://{listen}:{port}"

        def keep_looking(door=door):
            while True:
                door.look_again.wait(60)  # every minute, or soon after a refused caller
                door.look_again.clear()
                hosts = kitchen_door_hosts(names)
                if hosts and hosts != door.pi_hosts:
                    log_entry({"kind": "kitchen-door", "pi": sorted(hosts)})
                    door.pi_hosts = hosts
                time.sleep(10)  # at most one look every 10 s, whoever knocks
        threading.Thread(target=keep_looking, daemon=True).start()
        door.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    threading.Thread(target=read_buttons, daemon=True).start()
    threading.Thread(target=follow_choom, daemon=True).start()
    threading.Thread(target=voice_heartbeat, daemon=True).start()
    threading.Thread(target=weather_watch, daemon=True).start()
    threading.Thread(target=presence_watch, daemon=True).start()
    threading.Thread(target=welcome_watch, daemon=True).start()
    threading.Thread(target=screen_watch, daemon=True).start()
    threading.Thread(target=page_watch, daemon=True).start()
    threading.Thread(target=helper_watch, daemon=True).start()
    threading.Thread(target=kitchen_door, daemon=True).start()
    Server(("127.0.0.1", args.port), Handler).serve_forever()
