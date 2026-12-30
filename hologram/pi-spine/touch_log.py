#!/usr/bin/env python3
"""Tower Spine: write down every touch, and every time the touch leaves the USB bus or signs in again.

~/spine/touch.log, one line each: when, how long the finger stayed, where it went down as a share of the
panel and as a spot on the upright screen (720 wide x 2560 tall, as kitchen.html is laid out). Only
reads; labwc and Chromium get the touches as usual. Started by ~/.config/labwc/autostart.
Why: on the NUC this panel's touch controller sometimes stuck on a made-up touch after the screen woke
(Dec 2026); now the Pi switches the screen off and on, so this keeps the record of how it behaves.
"""
import fcntl
import glob
import os
import struct
import time

LOG = os.path.expanduser("~/spine/touch.log")
NAME = "wch.cn TouchScreen"
EVENT = struct.Struct("llHHi")  # struct input_event on 64-bit
EV_KEY, EV_ABS, BTN_TOUCH, ABS_X, ABS_Y = 1, 3, 0x14A, 0, 1


def log(msg):
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")


def find():
    """The touchscreen half of the panel (the one with multitouch axes), or None."""
    for d in sorted(glob.glob("/sys/class/input/event*")):
        try:
            if open(f"{d}/device/name").read().strip() != NAME:
                continue
            words = open(f"{d}/device/capabilities/abs").read().split()  # hex words, highest first
            abs_bits = int("".join(w.rjust(16, "0") for w in words), 16)
            if abs_bits >> 0x35 & 1:  # ABS_MT_POSITION_X
                return "/dev/input/" + os.path.basename(d)
        except (OSError, ValueError):
            pass
    return None


def axis_max(fd, axis):
    buf = fcntl.ioctl(fd, 0x80184540 + axis, bytes(24))  # EVIOCGABS
    return struct.unpack("6i", buf)[2] or 1


def follow(path):
    with open(path, "rb", buffering=0) as f:
        mx, my = axis_max(f, ABS_X), axis_max(f, ABS_Y)
        x = y = 0
        down_at, down_xy = None, None
        while True:
            data = f.read(EVENT.size * 64)
            for i in range(0, len(data), EVENT.size):
                _, _, typ, code, value = EVENT.unpack_from(data, i)
                if typ == EV_ABS and code == ABS_X:
                    x = value
                elif typ == EV_ABS and code == ABS_Y:
                    y = value
                elif typ == EV_KEY and code == BTN_TOUCH:
                    if value == 1:
                        down_at, down_xy = time.time(), None
                    elif down_at:
                        u, v = down_xy or (x / mx, y / my)
                        log(f"touch {time.time() - down_at:.1f} s at panel {u:.0%} across, {v:.0%} down"
                            f" = screen x {round((1 - v) * 720)}, y {round(u * 2560)}")
                        down_at = None
            if down_at and down_xy is None:
                down_xy = (x / mx, y / my)


def main():
    if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000:
        os.replace(LOG, LOG + ".old")
    gone_at = time.time()
    log("watching")
    while True:
        path = find()
        if not path:
            time.sleep(1)
            continue
        log(f"touch signed in ({path}, {time.time() - gone_at:.0f} s after it left)")
        try:
            follow(path)
        except OSError:
            pass
        gone_at = time.time()
        log("touch left the USB bus")


if __name__ == "__main__":
    main()
