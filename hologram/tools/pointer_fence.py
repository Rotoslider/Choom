#!/usr/bin/env python3
"""Keep the mouse on the desk monitors: a fence (an X pointer barrier) at the right edge of the right Samsung.

Dec 29 2026, Donny: "the mouse freezes or vanishes to another screen ... Brave stopped, I could not click on
things ... Alt-Tab and selecting it again gets it back". To the right of the right Samsung come the Portrait
and the kitchen screen. The glass page hides the pointer (living.html, cursor: none), so a mouse pushed past
the Samsung's right edge vanished onto the glass, and a click there gave the keyboard to the glass's Chrome
(a space pauses her particles). This holds the pointer back at that edge. Moving left through the fence is
let through, so a pointer that a touch on the kitchen screen put over there comes back with the mouse. Touches
themselves aren't held back (a barrier only stops relative motion: a touch jumps straight to where it is).

The fence follows the layout: each time the monitors change it is put up again where the desk monitors end,
and while GNOME has them in its default row (the glass between them, a few seconds after a wake; see
layout.py) there is none. launch.sh keeps this running beside layout.py --watch; HOLOGRAM_FENCE=0 skips it.

  pointer_fence.py           stay running and keep the fence where it belongs
  pointer_fence.py --check   say where the fence would go, and exit
"""
import ctypes
import ctypes.util
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from layout import HEAD, edid_name  # noqa: E402

GLASS = ("LKG-P", "RTK FHD HDR")  # the Portrait and the kitchen screen ("Tower Spine"; on its own Pi since Dec 30 2026)
LET_LEFT = 1 << 2  # BarrierNegativeX: motion to the left passes, to the right is stopped
LOOK_S = 2


def outputs():
    """[{port, name, x, y, w, h}] of the monitors that are on, from xrandr's cached state (no re-probe)."""
    text = subprocess.run(["xrandr", "--current", "--prop"], capture_output=True, text=True, timeout=20).stdout
    outs, cur, in_edid = [], None, False
    for line in text.splitlines():
        if line and not line[0].isspace():
            in_edid = False
            m = HEAD.match(line)
            cur = None
            if m and m.group(3):
                cur = {"port": m.group(1), "w": int(m.group(3)), "h": int(m.group(4)),
                       "x": int(m.group(5)), "y": int(m.group(6)), "edid": ""}
                outs.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("EDID:"):
            in_edid = True
        elif in_edid and re.fullmatch(r"[0-9a-f]+", s):
            cur["edid"] += s
        else:
            in_edid = False
    for o in outs:
        o["name"] = edid_name(o.pop("edid"))
    return outs


def fence_line(outs):
    """(x, y1, y2) for the fence, or None: the right edge of the desk monitors, when the glass screens are all
    to the right of it (not in GNOME's default row) and there are both."""
    glass = [o for o in outs if o["name"].startswith(GLASS)]
    desk = [o for o in outs if o not in glass]
    if not glass or not desk:
        return None
    edge = max(o["x"] + o["w"] for o in desk)
    if any(o["x"] < edge for o in glass):
        return None
    bottom = max(o["y"] + o["h"] for o in outs)
    return edge, 0, bottom


def signature():
    text = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=20).stdout
    return "\n".join(l.split(" (")[0] for l in text.splitlines() if " connected" in l)


class Fence:
    def __init__(self):
        x11 = ctypes.CDLL(ctypes.util.find_library("X11"))
        xf = ctypes.CDLL(ctypes.util.find_library("Xfixes"))
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XDefaultRootWindow.restype = ctypes.c_ulong
        x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        xf.XFixesQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)]
        xf.XFixesCreatePointerBarrier.restype = ctypes.c_ulong
        xf.XFixesCreatePointerBarrier.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                                  ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        xf.XFixesDestroyPointerBarrier.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.x11, self.xf = x11, xf
        self.dpy = x11.XOpenDisplay(None)
        if not self.dpy:
            raise RuntimeError("no X display")
        major, minor = ctypes.c_int(5), ctypes.c_int(0)
        xf.XFixesQueryVersion(self.dpy, ctypes.byref(major), ctypes.byref(minor))
        if major.value < 5:
            raise RuntimeError(f"XFixes {major.value}.{minor.value} has no pointer barriers")
        self.root = x11.XDefaultRootWindow(self.dpy)
        self.barrier, self.line = 0, None

    def put(self, line):
        if line == self.line:
            return False
        if self.barrier:
            self.xf.XFixesDestroyPointerBarrier(self.dpy, self.barrier)
            self.barrier = 0
        if line:
            x, y1, y2 = line
            self.barrier = self.xf.XFixesCreatePointerBarrier(self.dpy, self.root, x, y1, x, y2, LET_LEFT, 0, None)
        self.x11.XSync(self.dpy, 0)
        self.line = line
        return True


def main(argv):
    def say(msg):
        print(time.strftime("%F %T ") + msg, flush=True)
    if "--check" in argv:
        line = fence_line(outputs())
        print(f"fence at x {line[0]}, from y {line[1]} to {line[2]}" if line else "no fence: the glass screens aren't all right of the desk")
        return 0
    if os.environ.get("HOLOGRAM_FENCE", "1") == "0":
        return 0
    fence = Fence()
    seen = None
    say("keeping the mouse on the desk monitors")
    while True:
        try:
            now = signature()
            if now != seen:
                seen = now
                outs = outputs()
                if outs and not any(o["name"] for o in outs):
                    line = None  # Wayland: no monitor names, can't tell them apart (see layout.py blind)
                else:
                    line = fence_line(outs)
                if fence.put(line):
                    say(f"fence at x {line[0]} (y {line[1]}-{line[2]})" if line else "no fence for now: the glass screens aren't to the right of the desk")
        except Exception as e:  # xrandr not answering while the session restarts, etc.
            say(f"couldn't look: {e}")
            time.sleep(10)
        time.sleep(LOOK_S)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
