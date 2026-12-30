#!/usr/bin/env python3
"""Put the monitors where they belong, going by what each monitor is and not by which port it is on.

GNOME remembers a layout by port number plus monitor (~/.config/monitors.xml). After a boot the eGPU can
hand the ports out in a new order (Dec 4 2026: DP-6 / DP-4 / DP-3 / DP-1 where no saved layout had that
mix), and GNOME then falls back to its default: every monitor in a row, nothing rotated, the Portrait
and the kitchen screen in the wrong place. This reads each connected monitor's own name from its EDID
and lines them up left to right in the order of WANTED, whatever the ports are called today.

A monitor that isn't connected is left out and the rest close up, which is what GNOME does too. So is
one that is connected but dark, except in --watch: there a monitor GNOME has left dark for 6 seconds
(it can settle the layout before a monitor is back from another input) is switched on again in its
place. If it stays dark all the same it is left out until the monitors next change.
A monitor this doesn't know is put at the right end, as it is. Modes and refresh rates are not touched.

  layout.py           fix the layout if it is off; prints what it did; exit 0 = right now, 1 = couldn't
  layout.py --check   only say what it would do
  layout.py --watch   stay running and fix it again whenever the monitors change
launch.sh runs it just before it looks for the Portrait and then leaves --watch running, because GNOME
goes back to its default again when a monitor drops off and returns (Dec 4 2026, 07:39: the right monitor
blinked off for 3 s and all four were in a row again). The kiosk windows follow their screens by
themselves, so nothing is relaunched. HOLOGRAM_LAYOUT=0 skips both.
"""
import re
import subprocess
import sys
import time

# Left to right. match: the EDID monitor name starts with this, or the monitor's own mode is this size.
WANTED = [
    {"what": "left monitor", "name": "S34C65xT", "primary": True},
    {"what": "right monitor", "name": "S34C65xU"},
    {"what": "Portrait", "name": "LKG-P", "mode": (1536, 2048)},
    # The kitchen screen ("RTK FHD HDR", 2560 x 720, turned left) was fourth until Dec 30 2026; it now runs
    # on its own Raspberry Pi (server.py, "The kitchen door"), so the RTX's fourth output is free.
]

HEAD = re.compile(
    r"^(\S+) connected( primary)?(?: (\d+)x(\d+)\+(\d+)\+(\d+))?(?: (normal|left|inverted|right))? ?\("
)


def edid_name(hexstr):
    """The monitor name from the EDID's descriptor blocks (tag 0xFC), or ''."""
    try:
        raw = bytes.fromhex(hexstr)
    except ValueError:
        return ""
    for off in (54, 72, 90, 108):
        d = raw[off:off + 18]
        if len(d) == 18 and d[0:3] == b"\x00\x00\x00" and d[3] == 0xFC:
            return d[5:].split(b"\n")[0].decode("ascii", "replace").strip()
    return ""


def read_outputs(enable=()):
    """The connected outputs that are on, plus any dark ones named in `enable`."""
    text = subprocess.run(["xrandr", "--prop"], capture_output=True, text=True, timeout=20).stdout
    outs, cur, in_edid = [], None, False
    for line in text.splitlines():
        if line and not line[0].isspace():
            in_edid = False
            m = HEAD.match(line)
            cur = None
            if m:
                cur = {
                    "port": m.group(1), "primary": bool(m.group(2)),
                    "w": int(m.group(3) or 0), "h": int(m.group(4) or 0),
                    "x": int(m.group(5) or 0), "y": int(m.group(6) or 0),
                    "rot": m.group(7) or "normal", "on": m.group(3) is not None,
                    "edid": "", "mode": None,
                }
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
            m = re.match(r"(\d+)x(\d+)\s", s)
            # The mode in use (*), else the first listed (the monitor's preferred one).
            if m and (cur["mode"] is None or "*" in s):
                cur["mode"] = (int(m.group(1)), int(m.group(2)))
    for o in outs:
        o["name"] = edid_name(o["edid"])
    return [o for o in outs if o["on"] or o["port"] in enable]


BLIND = ("layout: xrandr gives no monitor names here, so this is a Wayland session: it can't tell the two "
         "big monitors apart and can't move a screen. Leaving the layout to GNOME. (The glass wants the "
         "'Ubuntu on Xorg' session; see README.)")


def blind(outs):
    """True in a Wayland session. There xrandr talks to Xwayland, which hands out no EDID (so no names)
    and ignores positions. Dec 22-23 2026: a kernel update put the login on Wayland, and this then took
    the two Samsungs for unknown monitors and asked for Portrait-first layouts every time a screen
    blinked. Better to do nothing."""
    return bool(outs) and not any(o["name"] for o in outs)


def plan(outs):
    """[(output, want)] left to right with x filled in; unknown monitors last."""
    left, placed = list(outs), []
    for want in WANTED:
        hit = next((o for o in left if o["name"] and o["name"].startswith(want["name"])), None)
        if hit is None and "mode" in want:
            hit = next((o for o in left if not o["name"] and o["mode"] == want["mode"]), None)
        if hit:
            left.remove(hit)
            placed.append((hit, want))
    placed += [(o, {"what": o["name"] or o["port"], "rotate": o["rot"]}) for o in left]
    x, out = 0, []
    for o, want in placed:
        rot = want.get("rotate", "normal")
        w, h = o["mode"] or (o["w"], o["h"])
        if o["mode"] is None and o["rot"] in ("left", "right"):
            w, h = h, w  # no mode list: the size shown is already turned
        out.append((o, dict(want, x=x, rot=rot)))
        x += h if rot in ("left", "right") else w
    return out


def signature():
    """What is connected and where, from xrandr's cached state (no re-probe: that can stall a screen)."""
    text = subprocess.run(["xrandr", "--current"], capture_output=True, text=True, timeout=20).stdout
    return "\n".join(l.split(" (")[0] for l in text.splitlines() if " connected" in l)


def dark_ports(sig):
    """Connected outputs with no picture: a line of the signature that has no size and place."""
    return {l.split()[0] for l in sig.splitlines() if not re.search(r"\d+x\d+\+\d+\+\d+", l)}


def watch():
    """Fix the layout each time the monitors change and have held still for two looks (about 6 s), and
    switch a monitor GNOME left dark back on once it has been dark that long."""
    def say(msg):
        print(time.strftime("%F %T ") + msg, flush=True)
    if blind(read_outputs()):
        say(BLIND[len("layout: "):] + " Not watching.")
        return 0
    say("watching the monitors")
    seen, pending, fixes = signature(), None, []
    dark_since, gave_up = {}, set()
    while True:
        time.sleep(3)
        try:
            now, t = signature(), time.time()
            dark = dark_ports(now)
            for port in list(dark_since):
                if port not in dark:
                    del dark_since[port]
            gave_up &= dark
            for port in dark:
                dark_since.setdefault(port, t)
            due = {p for p in dark if p not in gave_up and t - dark_since[p] >= 6}
            if now == seen and not due:
                pending = None
                continue
            if now != seen and now != pending:
                pending = now
                continue
            if dark - gave_up - due:
                continue  # a monitor has just gone dark: give GNOME its 6 s before moving anything
            seen, pending = now, None
            fixes = [x for x in fixes if t - x < 120]
            if len(fixes) >= 3:
                say("the monitors changed again, but 3 fixes in 2 minutes didn't hold; leaving it")
                gave_up |= due
                continue
            say("the monitors changed: " + now.replace("\n", " | "))
            if due:
                say("switching back on: " + ", ".join(sorted(due)))
            if main([], enable=due) == 0:
                time.sleep(3)
                after = signature()
                if after != now:
                    fixes.append(time.time())
                still = due & dark_ports(after)
                if still:
                    say("still dark, left out: " + ", ".join(sorted(still)))
                    gave_up |= still
                    main([])  # close the others up without it
                    time.sleep(3)
                    after = signature()
                seen = after
            else:
                gave_up |= due
        except Exception as e:  # xrandr not answering while the session restarts, etc.
            say(f"couldn't look: {e}")
            time.sleep(10)


def main(argv=None, enable=()):
    argv = sys.argv[1:] if argv is None else argv
    if "--watch" in argv:
        return watch()
    check = "--check" in argv
    outs = read_outputs(enable)
    if not outs:
        print("layout: xrandr shows no monitor that is on")
        return 1
    if blind(outs):
        print(BLIND)
        return 1
    placed = plan(outs)
    has_primary = any(w.get("primary") for _, w in placed)
    cmd, off = ["xrandr"], []
    for o, want in placed:
        ok = (o["on"] and o["x"] == want["x"] and o["y"] == 0 and o["rot"] == want["rot"]
              and (not has_primary or o["primary"] == bool(want.get("primary"))))
        if not ok:
            was = f"+{o['x']}+{o['y']} {o['rot']}" if o["on"] else "off"
            off.append(f"{want['what']} ({o['port']}): {was} -> +{want['x']}+0 {want['rot']}")
        cmd += ["--output", o["port"], "--pos", f"{want['x']}x0", "--rotate", want["rot"]]
        if not o["on"]:
            cmd.append("--auto")
        if want.get("primary"):
            cmd.append("--primary")
    if not off:
        print("layout: right already (" + ", ".join(f"{w['what']} {o['port']} +{w['x']}" for o, w in placed) + ")")
        return 0
    for line in off:
        print("layout: " + line)
    if check:
        print("layout: would run " + " ".join(cmd))
        return 0
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        print("layout: xrandr failed: " + (r.stderr.strip() or str(r.returncode)))
        return 1
    print("layout: moved", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
