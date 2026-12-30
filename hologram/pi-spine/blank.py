#!/usr/bin/env python3
"""Tower Spine: switch the screen off while the kitchen page is dark, and on when it lights.

The page (kitchen.html) decides: it lights when the room radar sees Donny in the kitchen (3 s by day,
10 s at night) and goes dark 5 minutes after he leaves (20 s at night). It tells the NUC's kitchen door
with each look; this reads that every second and switches HDMI-A-1 with wlopm. If the page stops saying
(Chromium closed or loading) or the NUC doesn't answer, the screen is left ON, so a problem shows.
Started by ~/.config/labwc/autostart. Log: ~/spine/blank.log (only the changes).
Dec 30 2026: Donny asked for it ("blank it when I am not in the kitchen"; the touch can't wake it).

It also looks after the touch. The panel cuts power to its touch while the screen is off, and it signs in
again about 3 s after a wake. If it drops several times in a row the kernel stops trying (Dec 30, 11:18
and 11:21: the touch stayed gone until the Pi's USB port was switched off and on). So when the screen has
been on 20 s with no touch, this switches that port off and on (sudo), then waits longer each time it
didn't help (2 min, doubling up to 30 min), and starts over once the touch is back.
"""
import glob
import json
import os
import subprocess
import time
import urllib.request

URL = "http://192.168.1.23:8768/kitchen-screen"
OUTPUT = "HDMI-A-1"
QUIET_S = 20          # the page looks every 2 s; this long without a word = something's wrong
LOG = os.path.expanduser("~/spine/blank.log")
ENV = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}", "WAYLAND_DISPLAY": os.environ.get("WAYLAND_DISPLAY", "wayland-0")}


def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def wanted():
    try:
        with urllib.request.urlopen(URL, timeout=3) as r:
            d = json.load(r)
    except (OSError, ValueError):
        return True, "the NUC isn't answering"
    if d.get("age") is None or d["age"] > QUIET_S:
        return True, "the page isn't saying"
    return bool(d.get("lit")), "lit" if d.get("lit") else "dark"


PORT_FILE = os.path.expanduser("~/spine/.touch-port")


def touch_here():
    for d in glob.glob("/sys/bus/usb/devices/*/idVendor"):
        try:
            if open(d).read().strip() == "27c0" and open(d.replace("idVendor", "idProduct")).read().strip() == "0859":
                return True
        except OSError:
            pass
    return False


def touch_port():
    """The Pi USB port the screen is on: where the screen's own hub (1a40:0101) is, else where it last was."""
    for d in glob.glob("/sys/bus/usb/devices/1-1.[0-9]"):
        try:
            if open(f"{d}/idVendor").read().strip() == "1a40" and open(f"{d}/idProduct").read().strip() == "0101":
                port = d.rsplit(".", 1)[1]
                with open(PORT_FILE, "w") as f:
                    f.write(port)
                return port
        except OSError:
            pass
    try:
        return open(PORT_FILE).read().strip() or "4"
    except OSError:
        return "4"


def reset_port(port):
    ctl = f"/sys/bus/usb/devices/1-1/1-1:1.0/1-1-port{port}/disable"
    for value in ("1", "0"):
        subprocess.run(["sudo", "-n", "tee", ctl], input=value, capture_output=True, text=True)
        time.sleep(1)


def current():
    """Whether the screen is on now, as labwc says (None if it can't tell)."""
    r = subprocess.run(["wlopm"], env=ENV, capture_output=True, text=True)
    for line in r.stdout.splitlines():
        name, _, mode = line.partition(" ")
        if name == OUTPUT:
            return mode.strip() == "on"
    return None


def main():
    if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000:
        os.replace(LOG, LOG + ".old")
    state, why_was, set_at = None, None, 0.0
    on_since, fix_at, fix_wait = 0.0, 0.0, 120
    while True:
        on, why = wanted()
        # Set it on a change; once a minute, check nothing else switched it (switching the screen when it's
        # already that way is avoided: each wake makes the panel's touch sign in again).
        if on != state or (time.time() - set_at > 60 and current() not in (on, None)):
            r = subprocess.run(["wlopm", "--on" if on else "--off", OUTPUT], env=ENV, capture_output=True, text=True)
            if r.returncode == 0:
                if on != state or why != why_was:
                    log(f"screen {'on' if on else 'off'} ({why})")
                if on and state is not True:
                    on_since = time.time()
                state, why_was, set_at = on, why, time.time()
            else:
                log(f"wlopm failed: {r.stderr.strip()}")
                time.sleep(5)
        if time.time() - set_at > 60:
            set_at = time.time()
        now = time.time()
        if state and now - on_since > 20 and now - fix_at > fix_wait:
            if touch_here():
                fix_wait = 120
            else:
                port = touch_port()
                log(f"no touch with the screen on: USB port {port} switched off and on")
                reset_port(port)
                if fix_at:
                    fix_wait = min(fix_wait * 2, 1800)
                fix_at = time.time()
        if touch_here():
            fix_at = 0.0
        time.sleep(1)


if __name__ == "__main__":
    main()
