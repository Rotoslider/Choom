# This Pi: the Tower Spine (kitchen screen)

Since Dec 30 2026 this Raspberry Pi 4 (mypie4, 192.168.1.68, on Wi-Fi) runs the kitchen screen on the
hologram tower: the 2560 x 720 touch bar standing upright on the tower's kitchen side. Before that the
NUC ran it, and its touch kept upsetting the desk.

## How it is hooked up
- Video: the Pi's micro-HDMI port nearest the USB-C power (HDMI0, "HDMI-A-1") to the screen's mini-HDMI.
- Touch: the screen's **outside** USB-C socket to a **black (USB 2) port** on the Pi (port 4 now). Only
  the outside socket carries touch; the **center** socket is power only (Donny swapped them Dec 30). The
  blue USB 3 ports fail with this screen ("Cannot enable. Maybe the USB cable is bad?" in `dmesg`).
- Power: the screen from its own wall adapter (center USB-C), the Pi from its own USB-C adapter.
- The screen cuts power to its touch while it's off; the touch signs in again about 3 s after a wake.

## What runs
- `~/spine/kiosk.sh`, started by `~/.config/labwc/autostart` when the desktop starts. It waits for the NUC,
  then keeps Chromium open full screen on http://192.168.1.23:8768/kitchen.html (it opens it again if it
  closes). Log: `~/spine/kiosk.log`.
- The NUC's glass server answers that address (its "kitchen door") only for this Pi's address. If this Pi
  gets a new address, nothing needs changing: the NUC finds it by its name, raspberrypi.local
  (`~/.config/choom-hologram/kitchen.json` "screen" → "pi"; the Starlink router can't reserve addresses).
- Turned upright by `~/.config/kanshi/config` (transform 90). Touch is turned to match in
  `~/.config/labwc/rc.xml` (calibrationMatrix).
- Timer chimes play from the tower speaker on the NUC (this Pi has no speaker).
- `~/spine/blank.py` (also from the autostart) switches the screen off while the kitchen page is dark and
  on when it lights: the room radar wakes it, as before. If the page or the NUC stops answering, the
  screen is left on. Log: `~/spine/blank.log`. It also brings the touch back: if the screen has been on
  20 s with no touch (the kernel stops trying after a few quick drops), it switches that USB port off
  and on, and logs it.
- `~/spine/touch_log.py` (also from the autostart) writes every touch to `~/spine/touch.log`: when, how
  long, and where on the upright screen (x across 720, y down 2560), plus each time the touch leaves the
  bus or signs in. Check it if the touch seems dead or does things nobody did.

## Logging in
- From the NUC (`ssh mypie4`) and the Mac (Genesis) with their keys, from anywhere.
- With the password only from the home network: this Pi also has a public IPv6 address, and the
  Starlink router has no firewall settings, so `/etc/ssh/sshd_config.d/10-passwords-only-at-home.conf`
  allows passwords only from 192.168.1.x (and the home IPv6 ranges).

## Restart the screen
- Just the page: `pkill -f spine-chromium` (kiosk.sh opens it again within a few seconds).
- Everything: `sudo reboot` (the kiosk comes back by itself after the desktop starts).

## What was here before (Dec 30 2026)
- Genesis's Sprout project and the Lisp growing agent: stopped, and everything moved to
  `~/archive/sprout-2026-12-30/`. Its cron jobs (heartbeat, reflect, letter) were removed.
- The Dometic CFX5 cooler monitor and the old BMS display: removed (services and folders).
- Printing (CUPS), Bluetooth and NFS were switched off; turn one back on with
  `sudo systemctl enable --now bluetooth` (etc.) if a new project needs it.
- A full copy of this home folder as it was, plus the old service files and crontab, is on the NUC's
  4 TB drive: /media/nuc1/4tb_wd/Projects/pi4-mypie4/2026-12-30/

## These files in the repo (copies of what's on the Pi, Dec 30 2026)
To set up a fresh Pi the same way, put them back here:

| File here | On the Pi |
|---|---|
| `kiosk.sh`, `blank.py`, `touch_log.py`, `README.md` | `~/spine/` (the scripts executable) |
| `labwc-autostart` | `~/.config/labwc/autostart` |
| `labwc-rc.xml` | `~/.config/labwc/rc.xml` |
| `kanshi-config` | `~/.config/kanshi/config` |
| `sshd-10-passwords-only-at-home.conf` | `/etc/ssh/sshd_config.d/10-passwords-only-at-home.conf` (then `sudo systemctl reload ssh`) |

Also on the Pi: Chromium, wlopm, curl (all in Raspberry Pi OS with the desktop); desktop auto-login (lightdm,
rpd-labwc); passwordless sudo for its user (blank.py uses it to switch the touch's USB port off and on);
Wi-Fi power saving off (`nmcli con modify <wifi> 802-11-wireless.powersave 2`). On the NUC, kitchen.json
needs the "screen" entry (see the glass README, "On its own Pi").
