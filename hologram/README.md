# Chooms in Glass

The four Chooms (Aloy, Optic, Genesis and Eve) live in a [Looking Glass Portrait](https://lookingglassfactory.com),
a holographic display that shows 48 views at once, so each of them stands in the glass in real depth.
Whoever is talking comes to the glass, speaks in her own voice with lip sync, and reacts to what is
happening in the Choom app: listening, thinking, using tools, changing clothes, and sleeping at night.

![Aloy, Optic, Genesis and Eve on the Portrait](docs/images/chooms.jpg)

<sub>Each picture is rebuilt from the panel's output: the center view of its 48.</sub>

## Features

**Presence and voice**
- **Moving reliefs.** Each Choom is a library of short clips made from her own render, with depth on
  every frame. They play like a shuffled deck, so a clip doesn't repeat until most of the others have
  played.
- **Voice and lip sync.** She speaks her replies in her own voice from the speaker on the tower, and
  her mouth follows the words. While the glass is running, browsers at home stay quiet, so each reply
  is heard once.
- **Moods.** She listens while you type or use the mic, looks thoughtful while her model works, and
  shows happy, surprised, sad or concerned when the conversation calls for it: before she answers what
  you said, and once she has finished saying something that feels that way (in an outfit without that
  expression, its nearest look). When one of her tools fails she makes a face of her own.
- **Tool moments and pictures.** Each tool she uses has a fitting look. A picture she makes or
  analyzes floats beside her for a few seconds.
- **Group stage.** In a group room, the Chooms in that room share the glass, however many there are.
  The speaker stands in front, and the speakers trade places as the turn passes.
- **Campfire circle.** After dark, or when one of them asks for the fire, a group room sits around a
  campfire of the glass's own (logs in a small ring of stones, like the one at Genesis's place): an open
  arc like the photo of their camping trip, the fire nearest you.
  Nobody moves seats; the others turn to whoever is talking and the circle drifts a little her way.
  Everyone in the room needs her seat clips (Glass Studio, Campfire circle).

**Looks and clothes**
- **Outfits.** One day outfit a day takes turns with her usual clothes. There are outfits for hot
  and cold weather, for the evening (several take turns), and warm or cold night clothes from 10 pm
  to 7 am.
  She wears an outfit in short visits with at least 25 minutes in her usual clothes between them, and
  changes with a camera cut or a change-of-clothes clip (waist-up, or in her whole figure for a
  change like a nightie slipping to the floor). Some outfits she wears only when she chooses them.
- **Full body.** Now and then the glass cuts to her whole figure. An outfit can have its own full
  body, used only while she wears it.
- **Places.** A Choom can have places of her own, like Genesis's campfire. When she asks, the glass
  cuts to her full body and she sits down there, stays about ten minutes (talking from there if you
  talk to her), then gets up and comes back.
  - **A place can fill the whole glass.** Aloy's porch is the first: a wooden porch on a stone house,
    looking west over the valley to the mountains. It has three spots (the steps, the chair with her
    coffee, standing by the post with the binoculars) and she moves between them, walking from the
    chair to the post and back.
  - **Its sky follows the real one.** Dusk around sunset and sunrise, night with the lantern lit, a
    clear blue day, grey when it is overcast or raining, snow when it is below freezing.
  - How it is made: Glass Studio's README, "A place that fills the whole glass".
- **Walking on and off.** On a screensaver turn the one leaving walks off (or vanishes) and the next
  walks on (or appears), for Chooms who have those clips.
- **Songs (the lounge shows).** Genesis can sing a whole song on the glass, with its music: four so
  far ("Just The Echo", "Stay Like That", "Soft As The Night", "Keep Me In Your Song").
  - Ask her to sing one, or she picks it herself (glass_move "sing Just The Echo", or "sing me a song").
    Her closet lists her songs under "your songs".
  - A new song is rendered each night at 10:30 pm when the GPU is free (tools/songs/job.py, started by
    Glass Studio): a song she wished for first, each minute or so from a different view of the lounge.
    It waits for review in the Studio before it goes on the glass.
  - Her stage clothes are a closet of their own (the lounge closet). A stage outfit is made in Glass
    Studio's lounge card, from her wish or from a name and a description: takes of the outfit, then a
    picture for each view (ten views, tools/songs/views.json). A song she asked to sing in clothes she
    does not have yet waits until they are made.
  - A short test of an outfit's pictures before a night uses them:
    `job.py new <song id> --test 36 --outfit <outfit key> --views a,b,c`, then
    `job.py run <song id> --test 36` (see tools/songs/README.md).
  - At her next quiet moment she vanishes, the lounge fades in, and she sings to the song's own sound,
    which plays from the glass page like her voice. Then it fades out and she appears again.
  - A song holds her turn on the glass until it ends.
  - Anything she says stops it with a quick fade, so "OK Genesis, stop the music" works. The Mute
    button silences it.
  - Volume: `songVolume` in glass-settings.json (default 0.9).
  - How a song is made: the "Shows on the Glass" doc. A song clip is named `<choom>_song_<title>.mp4`
    and is built with tools/make_song.py, not by a Studio build (see the notes at the top of that file).
- **Their own choices.** The Chooms can ask the glass for a move or for clothes from their closet,
  their usual clothes included ("my cream blouse"). Clothes she picks take priority: day clothes until
  the 10 pm night clothes, anything later until she sleeps. An outfit she chooses that has its own
  asleep look (her underthings, made in Glass Studio) she can sleep in, until morning. A
  move plays in the clothes she has on, at her next quiet moment on the glass within half an hour.
  Anything they don't have yet goes on a wish list in Glass Studio.

**Talking at the tower, and being seen**
- **Wake phrases.** Say "OK Aloy" (or Optic, Genesis, Eve) and she comes to the glass and listens.
  "OK Chooms" talks to the group room. After she answers, a chime opens the mic for your reply.
- **Eye contact.** With a camera at the top of the Portrait, she turns to you when you look at her.
- **Welcome back.** When you sit down after a while away, the Choom you last talked with welcomes
  you back, picking up from what you told her before you left.
- **Screens.** Only you wake the monitors and the glass: the camera seeing you, a wake phrase at the
  tower, or a Portrait button. They go dark again after GNOME's Screen Blank delay (8 minutes here)
  once you were last seen.

**Days, nights and weather**
- **Sleep.** Late at night, after a quiet spell, she dozes off and the glass dims. She wakes when you
  talk to her, or in the morning. From 5 am she stays awake while the room sensor has you at the desk. She sleeps in her night clothes when they have their own asleep look
  (or in an outfit she chose that has one), and changes out of them once she's up after 7 am.
- **Weather.** On windy days her hair and clothes blow in the wind and dust drifts through the glass.
  Rain and snow fall through it while they fall outside.
- **Home Assistant presence.** She greets you when you come home. Optional desk and bed sensors add
  greeting you when you sit down, and sleeping when you go to bed.
- **A travel glass.** A spare Portrait on a laptop plays the same clips on the road, with her voice and
  your mic ([choom-glass-player](https://github.com/Rotoslider/choom-glass-player)); the clips are made
  here ([Travel glass](docs/reference.md#travel-glass)).
- **A kitchen screen (Tower Spine).** A 2560 × 720 touch bar stands upright on the back of the tower,
  facing the kitchen, and lights when the room sensor sees you there ([Kitchen screen](#kitchen-screen)).

| | |
|:---:|:---:|
| ![The group stage](docs/images/stage.jpg) | ![A picture floating beside Genesis](docs/images/picture.jpg) |
| The group stage | A picture she made |
| ![Eve full length in her emerald gown](docs/images/full-body.jpg) | ![Aloy asleep](docs/images/asleep.jpg) |
| A full-body move | Asleep, the glass dimmed |

## Hardware

| Part | Role | Used here |
|---|---|---|
| Looking Glass Portrait | the display; HDMI for video, USB-C for power, calibration and buttons | on a DisplayPort output through a passive DP→HDMI cable |
| PC with an NVIDIA GPU | renders the 48 views, runs the wake-phrase listener and the camera watcher, makes the clips | NUC 14 Pro with an RTX PRO 6000 Blackwell (Ubuntu 24.04, X11/GNOME) |
| Speakerphone | her voice, and the microphone for wake phrases | EMEET OfficeCore M0 Plus |
| USB camera (optional) | eye contact, welcome back, and waking the screens | Logitech MX Brio at the Portrait's top edge |
| Home Assistant (optional) | presence (home, desk, bed) and a weather station | |
| 2560 × 720 touch bar (optional) | the kitchen screen | 12-inch HDMI touch bar (AUO C149HAX01.1 panel) on the GPU's last DisplayPort through a DP→HDMI adapter, touch over USB, its own USB-C power, turned upright in GNOME's display settings |

The Choom app runs on another machine (here a Mac Studio). The hologram reaches it over the LAN.

## Setup

1. **Calibration.** Copy the Portrait's `visual.json` from its USB drive into `calibration/`.
2. **Buttons.** Install the udev rule from the reference ([Portrait buttons](docs/reference.md#portrait-buttons)),
   so the server can claim the Portrait's buttons.
3. **Tower listener and camera.** Create the venv:
   ```bash
   python3 -m venv .venv-ears
   .venv-ears/bin/pip install faster-whisper==1.2.1 ctranslate2==4.8.2 webrtcvad-wheels mediapipe opencv-python-headless
   ```
   The camera watcher needs MediaPipe's face model at `~/.cache/mediapipe/face_landmarker.task`.
   `tools/make_landmarks.py` downloads it on its first run; you can also fetch it yourself from
   `https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task`.
4. **Choom app.** `export CHOOM_URL=http://<choom-host>:3000` (the default is in `launch.sh`).
5. **Home Assistant (optional).** Put `ha_url`, `ha_token`, `presence.json` and `weather.json` in
   `~/.config/choom-hologram/` ([Presence](docs/reference.md#presence-home-assistant), [Weather](docs/reference.md#weather)).
6. **Install settings (optional).** Sleep hours, the night-clothes hour, temperature thresholds,
   evening hours and outfit visit lengths have defaults; to change them, copy
   `glass-settings.example.json` to `glass-settings.json` ([Looks and outfits](docs/reference.md#looks-and-outfits)).
7. **Start.** Run `./launch.sh`; `./launch.sh stop` closes everything. To start at login, point an
   autostart entry at `tools/autostart.sh`, which waits for the Portrait ([Running](docs/reference.md#running)).
   While it runs, the server relaunches a page that stops reporting, keeps the tower's listener and
   camera running, and resets the screens when the glass freezes ([Recovery](docs/reference.md#running)).
   Each launch also puts the monitors in their places by their own names, and keeps them there when
   one drops off and returns ([Monitor layout](docs/reference.md#screens)).

   **Log in with "Ubuntu on Xorg", not Wayland.** The monitor layout step, the screen checks and the
   kitchen touch screen were all built on the X11 session. `echo $XDG_SESSION_TYPE` must say `x11`.
   A kernel update can put the login back on Wayland without asking (Dec 22-23 2026: the desktop then
   froze or crashed three times during Studio work; the layout step and the reload after a build had
   only ever run on X11). To set it back, no password needed, then restart:
   ```bash
   busctl call org.freedesktop.Accounts /org/freedesktop/Accounts/User$(id -u) org.freedesktop.Accounts.User SetSession s ubuntu-xorg
   busctl call org.freedesktop.Accounts /org/freedesktop/Accounts/User$(id -u) org.freedesktop.Accounts.User SetSessionType s x11
   ```
   (The same thing as the gear icon on the login screen. To make it impossible to land on Wayland at
   all, add `WaylandEnable=false` under `[daemon]` in `/etc/gdm3/custom.conf`.)
8. **Glass Studio.** Point `~/.config/choom-hologram/studio.json` at a workspace folder and open
   http://127.0.0.1:8767 ([studio/README.md](studio/README.md)). `launch.sh` starts the Studio if it
   isn't running.

The clips themselves are made with Wan2GP and Forge Neo (Pinokio installs), as the
[reference](docs/reference.md#moving-reliefs) describes.

## Everyday use

| Do | What happens |
|---|---|
| Say "OK Aloy", "OK Optic", "OK Genesis" or "OK Eve" ("hey" works too) | she comes to the glass and listens; your words go to her current chat |
| Say "OK Chooms" or "OK girls" | the Chooms listen; your words go to the group room |
| Wait for the chime after she answers | the mic stays open 8 seconds for your reply, no wake phrase needed |
| Type or hold the mic in the Choom app | she turns to listen |
| Look at the glass | she turns to you (needs the camera) |
| Portrait buttons | top: previous Choom; middle: next; hold bottom: listen, or interrupt her |
| Mute in the Choom app | silences her everywhere, the glass included |

## Kitchen screen

The back of the tower faces the kitchen, so it has a screen of its own: `kitchen.html` on a 2560 × 720
touch bar turned upright. Since December 30 2026 the screen hangs off its own Raspberry Pi 4 (mypie4,
192.168.1.68, on Wi-Fi), not the NUC (see "On its own Pi" below). Buttons along its bottom edge switch
scenes:

- **Core:** the tower cut open, seen from the kitchen. Air rises from the bottom fan at the fan
  controller's speed and warms from blue to amber between its two sensors, the GPU glows with its power
  draw (with its watts, temperature, memory, load and blower beside it), and at the top are the top
  plate's rings with the four names in Morse: the name of whoever is on the glass runs with light while
  she talks and shimmers while she thinks. The clock, the weather and the sunset sit below them.
- **Kitchen:** the time and weather, the next twelve hours as a strip of sky, timers that chime from
  the tower speaker, the kitchen speaker (Music Assistant) and four lights.
- **The girls:** each in what she has on now, what she's doing, and a button that brings her to the
  glass; below, the clips Glass Studio has planned. Clothes she wears only when she chooses them show
  her usual picture here, since anyone in the kitchen can see this screen.
- **Night** (11 pm to 6 am, or once you're in bed), on its own: a dim amber clock and a warm glow
  along the bottom edge.

It lights when the room sensor's kitchen zone has seen you for 3 seconds (10 at night, because moving
in bed throws short ghost readings there), and goes dark five minutes after you leave or last touch it
(at night, 20 seconds after you leave or a minute after a touch). The Chooms never light it. While dark it draws nothing, and lit, Core redraws at
most 20 times a second. Since December 30 2026 the Pi also switches the screen itself off while the page
is dark and on again when it lights (Pi `~/spine/blank.py`, log `~/spine/blank.log`), so the radar is what
wakes it. If the page stops reporting or the NUC doesn't answer, the screen is left on.

### On its own Pi

On the NUC the panel's touch controller made up touches after the screens woke and held the desk's
mouse, and it was one more screen to put back after every wake. So it moved to a Pi 4:

- **Hook-up:** the Pi's micro-HDMI nearest its USB-C power (HDMI0) to the screen's mini-HDMI; the
  screen's **outside** USB-C (the only one that carries touch) to a **black (USB 2) port** on the Pi (a blue
  USB 3 port fails with "Cannot enable. Maybe the USB cable is bad?"); the screen's **center** USB-C to its
  own wall adapter. The screen cuts its touch's power while it's off; the touch is back about 3 s after a
  wake. The Pi's `blank.py` switches the USB port off and on if the touch stays missing with the screen on,
  and `touch_log.py` writes every touch to `~/spine/touch.log`.
- **On the Pi:** `~/spine/kiosk.sh`, started by `~/.config/labwc/autostart`, waits for the NUC and keeps
  Chromium full screen on `http://192.168.1.23:8768/kitchen.html` (log `~/spine/kiosk.log`). kanshi turns
  the screen upright (transform 90), labwc's `rc.xml` turns the touch to match. `~/spine/README.md` has
  the details, how to restart it, and what was on that Pi before; copies of the Pi's files are in
  `pi-spine/` here, with where each one goes.
- **The kitchen door (server.py):** a second listener on the NUC's own address, port 8768, that answers
  only the Pi and only what the page uses: its own files, a short `/status` (who's on the glass and her
  mood, the weather, bed and kitchen presence), `/kitchen-state`, the girls' pictures, the lights and
  speaker, the timer chime and "Bring her to the Glass" (`/control` with just a Choom's name). Everything
  else stays on 127.0.0.1. Set in `kitchen.json`: `"screen": {"pi": "raspberrypi.local", "listen":
  "192.168.1.23", "port": 8768}`; without it there's no door. "pi" is the Pi's name on the network,
  `raspberrypi.local` (the Starlink router can't reserve addresses), looked up every minute and again
  right after a refused caller. With each `/status` the page adds `?lit=0/1`; `/kitchen-screen` hands
  that to the Pi's `blank.py`.
- **Timer chimes** now come from the NUC (`/kitchen-chime`, the same three notes, made once into
  `.kitchen-cache/chime.wav` and played with `pw-play`), since the Pi has no speaker.
- On the NUC, `launch.sh` no longer opens a kitchen kiosk or starts `tools/touch_guard.py`, and
  `tools/layout.py` lines up three monitors. The RTX's fourth output is free again.

The next three paragraphs are history, from when it ran on the NUC (Dec 24-29 2026).

On X11 a finger on any touch screen also drives the desk's one mouse pointer, so a touch that never
lifts holds the mouse: on December 24 2026 the panel reported a touch at its bottom edge for eight
minutes and clicks at the desk landed in the wrong window. `tools/touch_guard.py` (started by
`launch.sh`; `HOLOGRAM_TOUCH_GUARD=0` leaves it out) ends any touch held longer than 8 seconds by
switching the touch device off and on in X, and writes every touch to `touch.log`: when, how long and
where on the panel. By hand: `xinput list` for the device number, then `xinput disable <number>`.

The panel's touch controller itself stays stuck on such a touch and takes no notice of real fingers
until it loses power, which happens each time the screens sleep and wake. A USB reset
(`tools/touch_guard.py --reset`, allowed by `tools/udev/70-choom-touch-reset.rules`) was tried and did
not free it. `touch.log` says when the controller stuck and when it was quiet again, so a touch screen
that does nothing can be looked up there first.

A touch also takes the pointer to the touched spot and leaves it there, out of sight from the desk. The
guard puts it back where it last was on the other screens as soon as the last finger has lifted
(`TOUCH_GUARD_POINTER=0` turns that off).

`~/.config/choom-hologram/kitchen.json` names the Home Assistant entities, and the screen can switch
only the lights listed there:

```json
{
  "weather": "weather.home",
  "music": "media_player.kitchen_speaker",
  "lights": [["light.kitchen_lights", "Kitchen"], ["light.sink_light", "Sink"]],
  "screen": {"pi": "raspberrypi.local", "listen": "192.168.1.23", "port": 8768}
}
```

The fan controller's sensors are found by name (`tower` with `rpm`, `intake_temp`, `exhaust_temp`,
`delta`, `command`, `fault`); until they're in Home Assistant, Core says it's waiting for them. Since
November 22 they are: the tower's ESPHome board (`tower-fan`, "Hologram Tower Fan"; its YAML is in the
tower project). Home Assistant shows the air in °F and the board sends ΔT in °F too; the server keeps the
air in °C (the firmware's own units) and Core shows intake, exhaust and ΔT in °F. The GPU stays in °C.

![Core, Kitchen and The girls on the kitchen screen](docs/images/kitchen-screen.jpg)

## How it works

```
Choom app (Mac) ── live feed, voices, pictures ──▶ server.py ──▶ living.js  (Chrome kiosk on the Portrait)
     ▲                                              ▲   ▲            ├─ lenticular.js: 48 views, factory calibration
     │  speech-to-text, talk, welcome               │   │            └─ moving reliefs, lip sync, stage, particles
     └────────────── tower_ears.py (microphone) ────┘   │
                     tower_eyes.py (camera) ────────────┘
                     Home Assistant: presence, weather station
Glass Studio (studio/, :8767) ── Wan2GP renders, depth, builds ──▶ portraits/<id>/alive.json + clips
```

- `living.js` draws each Choom as a moving RGB-D relief and interleaves 48 views using the Portrait's
  own calibration. No Looking Glass software is needed.
- `server.py` (127.0.0.1:8765):
  - relays the Choom app's live feed, proxies her voice and pictures, and answers the Chooms' glass
    requests;
  - watches Home Assistant, the Portrait's buttons and the camera's reports;
  - wakes and blanks the screens.
- `tower_ears.py` listens for a wake phrase on the GPU and sends what you say to the Choom app.
  Nothing leaves the NUC before a wake phrase.
- `tower_eyes.py` (127.0.0.1:8766) reports whether you are looking at the glass, and serves the
  Camera tab in the Choom app's settings. No frame is ever stored.

The [technical reference](docs/reference.md) covers each part: the clip pipeline, outfit rules,
configuration files, the Choom app routes, debugging hooks and telemetry.

## Glass Studio

[Glass Studio](studio/README.md) is where clips, looks, outfits and new Chooms are made, at
http://127.0.0.1:8767 on the GPU machine.
1. **Plan.** It plans clips from a library of actions that have worked on the glass.
2. **Render.** It renders them with Wan2GP, now or at a scheduled time. The work list can be paused
   after the item it's on, and resumed.
3. **Review.** It shows each clip as a contact sheet, with automatic checks for the usual failures
   (fog, a camera push-in, a colour shift, a seam, a cut). An earlier take can be brought back.
4. **Arrange and build.** You arrange each look's clips and build them onto the glass (now, at a time,
   or after the render), which reloads when she is quiet. Each look shows how far it is from the glass.

A short summary can come by Signal through the Choom app when the night's work is done, held until
morning so it never wakes anyone ([studio README](studio/README.md#setup)).

Each clip's prompt, seed and decision is kept in that Choom's project file.

Start with [your first Choom on the glass](studio/docs/tutorial-new-choom.md) on a fresh install, or
[a new outfit for a Choom you have](studio/docs/tutorial-outfit.md). Wishes the Chooms make show up on
the Studio's Plan page ([how](studio/README.md#what-the-chooms-can-ask-for)).

![Glass Studio: Optic's clips on the glass](studio/docs/images/glass.jpg)
