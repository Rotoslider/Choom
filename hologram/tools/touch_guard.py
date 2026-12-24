#!/usr/bin/env python3
"""End a touch that never lifts, so it can't hold the desk's mouse.

On X11 a finger on a touch screen also drives the one mouse pointer. Dec 24 2026, about 07:10: the
kitchen screen reported a touch at its bottom edge that never ended (X log: "history size 6400
overflowing for touch 8", 46 to 87 updates a second for 8 minutes, the spot moving by a pixel or two).
Every update pulled the pointer back to the kitchen screen, so Donny's clicks landed in the wrong window
and only the keyboard worked. `xinput disable` on the touch device ended it at once.

This listens to the raw touches of every touch screen X knows. A touch down longer than HOLD_S is no
finger on a button: the device is switched off and on again in X (xinput disable / enable). That ends
the touch for every window, and the driver then takes no notice of that contact until it really lifts.
In between, the controller's USB device is reset (the same as replugging it), because the controller
itself stays stuck: that morning it went on sending the touch 113 times a second (urbnum in
/sys/bus/usb/devices/3-7.1) and took no notice of real fingers for half an hour. The reset needs
tools/udev/70-choom-touch-reset.rules installed; without it only the X part is done. Tried by hand at
07:47 that day, 37 minutes in, the reset did NOT unstick it; it is kept because it does no harm and may
work early. What does unstick it is the controller losing power, which happens each time the screens
sleep and wake (it signs in as a new USB device).

Because X stops seeing a stuck touch once the device has been off and on, the guard also counts the
reports the controller sends (urbnum in sysfs, readable by anyone): more than BUSY_RATE a second for
STUCK_S seconds with no touch in X is a stuck controller, and touch.log says when that began and when
it went quiet again.
A device that needs this STORM[0] times in STORM[1] seconds is left off for STORM[2] seconds.

A touch also leaves the pointer lying on the touched screen, out of sight from the desk (Donny, after his
10-second test: "My mouse was gone I thought froze"). So the guard remembers where the pointer last was
away from any touch screen, and once the last finger has lifted (or the guard has ended the touch) it
puts the pointer back there. TOUCH_GUARD_POINTER=0 turns that off.

Every touch is written to touch.log: when it ended, how long it lasted and where on the panel (x along
the panel's own long side, y along its short side; the kitchen screen stands turned left, so x is how
far down and 100% - y how far from the left). A touch nobody made shows up there.

  touch_guard.py           stay running (launch.sh starts it; HOLOGRAM_TOUCH_GUARD=0 leaves it out)
  touch_guard.py --reset   reset every touch screen's USB device now and say how it went

It uses `xinput test-xi2 --root <device>`, one per touch screen, started afresh every FRESH_S seconds
while nothing is touched, because the kitchen screen signs in as a new device on every wake and X hands
the old number out again. Under Wayland xinput shows no touch screens and this idles.
"""
import ctypes
import ctypes.util
import fcntl
import os
import re
import signal
import subprocess
import sys
import threading
import time

XINPUT = os.environ.get("TOUCH_GUARD_XINPUT", "xinput")
HOLD_S = float(os.environ.get("TOUCH_GUARD_HOLD_S", "8"))
RESCAN_S = float(os.environ.get("TOUCH_GUARD_RESCAN_S", "5"))
FRESH_S = float(os.environ.get("TOUCH_GUARD_FRESH_S", "30"))
STORM = tuple(float(v) for v in os.environ.get("TOUCH_GUARD_STORM", "3,120,600").split(","))
USBDEVFS_RESET = 0x5514  # _IO('U', 20)
BUSY_RATE, STUCK_S = 20, 15  # reports a second; an idle controller sends none
LINES_A_MINUTE = 20  # touches listed in touch.log per minute and screen; the rest are only counted

_out = threading.Lock()
_libc = ctypes.CDLL("libc.so.6", use_errno=True)


def say(msg):
    with _out:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), msg, flush=True)


def _die_with_parent():
    _libc.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG: no listener outlives the guard


def xinput(*args):
    """Run xinput; its output, or None when it failed."""
    try:
        r = subprocess.run([XINPUT, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def touch_screens():
    """{X device id: name} of the touch screens that are on, or None when X can't be asked."""
    text = xinput("list", "--long")
    if text is None:
        return None
    found, cur = {}, None
    for line in text.splitlines():
        m = re.search(r"(\S.*?)\s+id=(\d+)\s+\[(.*?)\]", line)
        if m:
            name = m.group(1).lstrip("⎡⎜⎣↳∼ \t")
            cur = (int(m.group(2)), name) if "slave" in m.group(3) and "pointer" in m.group(3) else None
        elif cur and "XITouchClass" in line:
            found[cur[0]] = cur[1]
    return found


class Pointer:
    """Where the desk's pointer is and a way to move it (Xlib through ctypes; main thread only)."""

    def __init__(self):
        c, P = ctypes, ctypes.POINTER
        x = c.CDLL(c.util.find_library("X11") or "libX11.so.6")
        x.XOpenDisplay.restype, x.XOpenDisplay.argtypes = c.c_void_p, [c.c_char_p]
        self.dpy = x.XOpenDisplay(None)
        if not self.dpy:
            raise OSError("no X display")
        x.XDefaultRootWindow.restype, x.XDefaultRootWindow.argtypes = c.c_ulong, [c.c_void_p]
        self.root = x.XDefaultRootWindow(self.dpy)
        x.XQueryPointer.argtypes = [c.c_void_p, c.c_ulong, P(c.c_ulong), P(c.c_ulong), P(c.c_int), P(c.c_int),
                                    P(c.c_int), P(c.c_int), P(c.c_uint)]
        x.XGetGeometry.argtypes = [c.c_void_p, c.c_ulong, P(c.c_ulong), P(c.c_int), P(c.c_int), P(c.c_uint),
                                   P(c.c_uint), P(c.c_uint), P(c.c_uint)]
        x.XWarpPointer.argtypes = [c.c_void_p, c.c_ulong, c.c_ulong, c.c_int, c.c_int, c.c_uint, c.c_uint,
                                   c.c_int, c.c_int]
        x.XFlush.argtypes = [c.c_void_p]
        self.x = x

    def where(self):
        c = ctypes
        root, child, mask = c.c_ulong(), c.c_ulong(), c.c_uint()
        rx, ry, wx, wy = c.c_int(), c.c_int(), c.c_int(), c.c_int()
        self.x.XQueryPointer(self.dpy, self.root, c.byref(root), c.byref(child), c.byref(rx), c.byref(ry),
                             c.byref(wx), c.byref(wy), c.byref(mask))
        return rx.value, ry.value

    def size(self):
        """The whole desktop's width and height now (it changes when a monitor comes or goes)."""
        c = ctypes
        root, x, y = c.c_ulong(), c.c_int(), c.c_int()
        w, h, border, depth = c.c_uint(), c.c_uint(), c.c_uint(), c.c_uint()
        self.x.XGetGeometry(self.dpy, self.root, c.byref(root), c.byref(x), c.byref(y), c.byref(w), c.byref(h),
                            c.byref(border), c.byref(depth))
        return w.value, h.value

    def put(self, x, y):
        self.x.XWarpPointer(self.dpy, 0, self.root, 0, 0, 0, 0, x, y)
        self.x.XFlush(self.dpy)


def screen_box(matrix, size):
    """(x0, y0, x1, y1) of the screen a touch device is mapped to, from its Coordinate Transformation
    Matrix and the desktop's size; None when it is mapped to the whole desktop or not at all."""
    if not matrix or len(matrix) != 9:
        return None
    a, b, c, d, e, f = matrix[:6]
    xs = [a * u + b * v + c for u in (0, 1) for v in (0, 1)]
    ys = [d * u + e * v + f for u in (0, 1) for v in (0, 1)]
    if max(xs) - min(xs) > 0.999 and max(ys) - min(ys) > 0.999:
        return None
    return (round(min(xs) * size[0]), round(min(ys) * size[1]), round(max(xs) * size[0]), round(max(ys) * size[1]))


def inside(pos, box):
    return bool(box) and box[0] <= pos[0] < box[2] and box[1] <= pos[1] < box[3]


def read_int(path):
    try:
        with open(path) as f:
            return int(f.read())
    except (OSError, ValueError):
        return None


def usb_dir(dev, props=None):
    """The /sys/devices/... folder of X device `dev`'s USB device, or None."""
    props = xinput("list-props", str(dev)) or "" if props is None else props
    m = re.search(r'Device Node \(\d+\):\s+"/dev/input/(event\d+)"', props)
    if not m:
        return None
    path = os.path.realpath(f"/sys/class/input/{m.group(1)}/device")
    while path.startswith("/sys/devices/"):
        if read_int(path + "/busnum") is not None and read_int(path + "/devnum") is not None:
            return path
        path = os.path.dirname(path)
    return None


def usb_node(dev):
    """/dev/bus/usb/BBB/DDD of X device `dev`'s USB device, or None."""
    d = usb_dir(dev)
    return f"/dev/bus/usb/{read_int(d + '/busnum'):03d}/{read_int(d + '/devnum'):03d}" if d else None


def reset_usb(dev):
    """Reset X device `dev`'s USB device, as if it were unplugged and plugged in again. (ok, what)."""
    node = usb_node(dev)
    if not node:
        return False, "it is not a USB device"
    try:
        with open(node, "wb", buffering=0) as f:
            fcntl.ioctl(f, USBDEVFS_RESET, 0)
    except PermissionError:
        return False, f"no permission for {node} (install tools/udev/70-choom-touch-reset.rules)"
    except OSError as e:
        return False, f"{node}: {e.strerror}"
    return True, f"reset {node}"


class Listener:
    """One touch screen's raw touches, read from `xinput test-xi2 --root <id>`."""

    def __init__(self, dev, name):
        self.dev, self.name = dev, name
        self.down = {}    # touch number -> {"since", "x", "y"}; x and y are 0..1 of the panel, or None
        self.ranges = {}  # valuator -> (low, high)
        self.lock = threading.Lock()
        self.started = time.monotonic()
        props = xinput("list-props", str(dev)) or ""
        self.usb = usb_dir(dev, props)
        m = re.search(r"Coordinate Transformation Matrix \(\d+\):\s*(.+)", props)
        self.matrix = [float(v) for v in m.group(1).split(",")] if m else None
        self.activity = False  # a touch event since the guard last asked
        self.minute, self.listed, self.unlisted = 0, 0, 0
        self.proc = subprocess.Popen(
            [XINPUT, "test-xi2", "--root", str(dev)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, text=True, bufsize=1, preexec_fn=_die_with_parent)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        kind, touch, xy, valuator = None, None, {}, None
        try:
            for line in self.proc.stdout:
                s = line.strip()
                if s.startswith("EVENT type"):
                    m = re.search(r"\((RawTouch(?:Begin|Update|End))\)", s)
                    kind, touch, xy = (m.group(1) if m else None), None, {}
                elif kind:
                    if s.startswith("detail:"):
                        touch = int(s.split()[1])
                    elif re.match(r"[01]: ", s):
                        xy[int(s[0])] = float(s.split()[1])
                    elif not s:
                        if touch is not None:
                            self._event(kind, touch, xy)
                        kind = None
                elif s.startswith("Detail for Valuator"):  # the device's own description comes first
                    valuator = int(re.sub(r"\D", "", s) or -1)
                elif s.startswith("Range:") and valuator in (0, 1):
                    lo, hi = (float(v) for v in re.findall(r"-?\d+\.\d+", s)[:2])
                    self.ranges[valuator], valuator = (lo, hi), None
        except (OSError, ValueError):
            pass

    def _where(self, axis, value):
        lo, hi = self.ranges.get(axis, (0.0, 65535.0))
        return min(1.0, max(0.0, (value - lo) / (hi - lo))) if hi > lo else None

    def _event(self, kind, touch, xy):
        now = time.monotonic()
        with self.lock:
            self.activity = True
            t = self.down.get(touch)
            if kind == "RawTouchEnd":
                if self.down.pop(touch, None):
                    self._list(f"touch on {self.name}: {now - t['since']:.1f} s at {spot(t)}")
                return
            if t is None:  # its begin, or the first we hear of a touch already down
                t = self.down[touch] = {"since": now, "x": None, "y": None}
            for axis, key in ((0, "x"), (1, "y")):
                if axis in xy:
                    t[key] = self._where(axis, xy[axis])

    def _list(self, msg):
        minute = int(time.time() // 60)
        if minute != self.minute:
            if self.unlisted:
                say(f"({self.unlisted} more touches on {self.name} in that minute)")
            self.minute, self.listed, self.unlisted = minute, 0, 0
        if self.listed < LINES_A_MINUTE:
            self.listed += 1
            say(msg)
        else:
            self.unlisted += 1

    def longest(self):
        """(touch number, seconds down, its record) of the touch down longest, or None."""
        now = time.monotonic()
        with self.lock:
            if not self.down:
                return None
            touch, t = min(self.down.items(), key=lambda kv: kv[1]["since"])
            return touch, now - t["since"], dict(t)

    def touched(self):
        with self.lock:
            return bool(self.down)

    def take_activity(self):
        with self.lock:
            had, self.activity = self.activity, False
            return had

    def alive(self):
        return self.proc.poll() is None

    def stop(self):
        if self.alive():
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def spot(t):
    if t["x"] is None or t["y"] is None:
        return "an unknown spot"
    return f"x {t['x']:.0%}, y {t['y']:.0%}"


def watch_flow(flow, lis, now):
    """Say when a controller sends reports with no touch in X (stuck on a touch of its own), and when
    that ends. `flow` keeps each screen's last count between calls."""
    count = read_int(lis.usb + "/urbnum") if lis.usb else None
    if count is None:
        return
    devnum = read_int(lis.usb + "/devnum")
    f = flow.setdefault(lis.name, {"devnum": devnum, "at": now, "count": count, "busy": None, "told": None})
    if f["devnum"] != devnum or count < f["count"]:  # it signed in anew
        if f["told"]:
            say(f"{lis.name} signed in anew, {(now - f['told']) / 60:.0f} min after its controller stuck")
        f.update(devnum=devnum, at=now, count=count, busy=None, told=None)
        return
    if now - f["at"] < 2:
        return
    rate = (count - f["count"]) / (now - f["at"])
    f.update(at=now, count=count)
    if rate <= BUSY_RATE:
        if f["told"]:
            say(f"{lis.name}'s controller is quiet again, {(now - f['told']) / 60:.0f} min after it stuck")
        f.update(busy=None, told=None)
    elif not lis.touched():
        f["busy"] = f["busy"] or now
        if not f["told"] and now - f["busy"] >= STUCK_S:
            f["told"] = f["busy"]
            say(f"{lis.name} is sending {rate:.0f} reports a second with no touch in X: its controller is stuck "
                f"on a touch of its own, and real fingers do nothing until it loses power (it does each time "
                f"the screens sleep and wake)")


def main():
    listeners, present, resets, parked, deaf, flow = {}, {}, {}, {}, set(), {}
    pointer, home, back_from = None, None, None  # home: where the pointer was, away from any touch screen
    if os.environ.get("TOUCH_GUARD_POINTER", "1") != "0":
        try:
            pointer = Pointer()
        except OSError as e:
            say(f"the pointer will not be put back after a touch: {e}")
    stopping = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    say(f"touch guard up: a touch held past {HOLD_S:g} s is ended")
    next_scan = 0.0
    while not stopping.is_set():
        now = time.monotonic()
        if now >= next_scan:
            next_scan = now + RESCAN_S
            screens = touch_screens()
            if screens is not None:
                for dev, name in screens.items():
                    if present.get(dev) != name:
                        say(f"listening to {name} (X device {dev})")
                    parked.pop(dev, None)
                for dev, name in present.items():
                    if dev not in screens and dev not in parked:
                        say(f"{name} (X device {dev}) is gone")
                present = dict(screens)
                for dev, lis in list(listeners.items()):
                    gone = screens.get(dev) != lis.name
                    if not lis.alive() and not gone and dev not in deaf and now - lis.started < RESCAN_S * 2:
                        deaf.add(dev)
                        say(f"xinput stopped listening to {lis.name} (X device {dev}) right away; trying again")
                    fresh = not lis.touched() and not lis.activity and now - lis.started > FRESH_S
                    if gone or not lis.alive() or fresh:
                        lis.stop()
                        del listeners[dev]
                for dev, name in screens.items():
                    if dev not in listeners:
                        listeners[dev] = Listener(dev, name)
                deaf &= set(screens)
                for lis in listeners.values():
                    watch_flow(flow, lis, now)
                for dev, (name, until) in list(parked.items()):
                    if now >= until:
                        del parked[dev]
                        if name in (xinput("list", "--name-only", str(dev)) or ""):
                            xinput("enable", str(dev))
                            say(f"{name} (X device {dev}) is on again")
                            next_scan = 0.0
        for dev, lis in list(listeners.items()):
            held = lis.longest()
            if not held or held[1] <= HOLD_S:
                continue
            touch, secs, t = held
            say(f"touch {touch} on {lis.name} (X device {dev}) has not lifted for {secs:.0f} s at {spot(t)}: "
                f"ending it (device off and on in X)")
            xinput("disable", str(dev))
            back_from = lis.matrix or back_from
            ok, what = reset_usb(dev)
            say(f"its USB device: {what}" if ok else f"its USB device was not reset: {what}")
            lis.stop()
            del listeners[dev]
            times = [x for x in resets.get(lis.name, []) if now - x < STORM[1]] + [now]
            resets[lis.name] = times
            if len(times) >= STORM[0]:
                resets[lis.name] = []
                parked[dev] = (lis.name, now + STORM[2])
                say(f"that is {len(times)} times in {now - times[0]:.0f} s: {lis.name} stays off for "
                    f"{STORM[2] / 60:g} min (its picture is not touched; only touch is off)")
            else:
                time.sleep(0.5)
                xinput("enable", str(dev))
            next_scan = 0.0
        if pointer and (listeners or back_from):
            pos, size = pointer.where(), pointer.size()
            for lis in listeners.values():
                if lis.take_activity():
                    back_from = lis.matrix or back_from
            if back_from:
                if not any(lis.touched() for lis in listeners.values()):
                    if home and inside(pos, screen_box(back_from, size)):
                        pointer.put(*home)
                        say(f"pointer put back at {home[0]}, {home[1]}")
                    back_from = None
            elif not any(inside(pos, screen_box(lis.matrix, size)) for lis in listeners.values()):
                home = pos
        stopping.wait(0.5)
    for lis in listeners.values():
        lis.stop()
    return 0


def reset_now():
    screens = touch_screens()
    if not screens:
        print("no touch screen in X")
        return 1
    bad = 0
    for dev, name in screens.items():
        ok, what = reset_usb(dev)
        print(f"{name} (X device {dev}): {what}")
        bad += not ok
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(reset_now() if "--reset" in sys.argv[1:] else main())
