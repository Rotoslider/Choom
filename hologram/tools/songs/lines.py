"""Her movement lines for a song: one line per LongCat window (93 frames, then 80 more each; 25 fps), written by
rule from the song itself (Dec 2026). The rules are what "Just The Echo" taught (tests G to J and the whole song):

- every line names both hands, and only her left hand holds the stand (a line that put her right hand at her
  side while it was on the stand grew a third hand there);
- her hips sway in every singing line (the hips move only when the words ask for it in every window);
- nothing about her mouth: the voice track does that, and a mouth line fights it;
- her eyes close at most once a piece, on a long held note, and open again in the next window (her eyes
  follow the start picture otherwise; a band line saying "eyes half closed" shut them for 2.5 s in the first test);
- on a strong line her right hand opens toward the room, and comes down again after;
- with the band alone (intro, a solo, the end) her lips are closed and she sways;
- candles and haze go in the tail of every line.

What happens in each window comes from the word timings (Whisper) and the loudness of her voice track.
"""
import random
import re

import numpy as np

FPS = 25
TAIL = " Candles flicker softly on the tables behind her and haze drifts through the warm amber spotlight. Steady framing, the camera does not move."
ONE_HAND = " Only her left hand holds the stand."
UPBEAT = re.compile(r"upbeat|dance|groove|latin|cumbia|swing|party|feel.good|uplifting|happy|summer", re.I)


def windows(start, frames):
    """The new stretch each window of a piece adds, in song seconds: the first window all 93 frames, the rest the
    80 after the 13 they share with the window before."""
    n = 1 + (frames - 93) // 80
    out = []
    for w in range(n):
        a = start + (0 if w == 0 else 80 * w + 13)
        b = start + 80 * w + 93
        out.append((a / FPS, b / FPS))
    return out


class Song:
    """What the voice does over time: words with their times, and how loud her voice is (0.1-s steps)."""

    def __init__(self, words, loud, step=0.1):
        self.words = [w for w in words if w["end"] > w["start"]]
        self.loud, self.step = np.asarray(loud, float), step
        sung = self.loud[self.loud > 0]
        self.ref = float(np.median(sung)) if len(sung) else 1.0
        self.first = self.words[0]["start"] if self.words else 0.0
        self.last = self.words[-1]["end"] if self.words else 0.0

    def state(self, a, b):
        ws = [w for w in self.words if w["end"] > a and w["start"] < b]
        seg = self.loud[int(a / self.step):max(int(a / self.step) + 1, int(b / self.step))]
        sung = float((seg > 0).mean()) if len(seg) else 0.0
        level = float(seg[seg > 0].mean() / self.ref) if (seg > 0).any() else 0.0
        hold = max((min(w["end"], b) - max(w["start"], a) for w in ws), default=0.0)
        if b <= self.first + 0.3:
            return "intro", hold, level
        if a >= self.last + 0.5:
            return "outro", hold, level
        if not ws and sung < 0.2:
            gap = min((w["start"] for w in self.words if w["start"] >= b), default=1e9) - max((w["end"] for w in self.words if w["end"] <= a), default=-1e9)
            return ("band" if gap > 8 else "pause"), hold, level
        if hold >= 1.6:
            return "hold", hold, level
        return "sing", hold, level  # write() makes the loudest quarter of these "strong"


def write(song, pieces, wearing, about="", seed=0):
    """{piece name: [line per window]} for pieces {name: (start frame, frames)}."""
    rng = random.Random(seed)
    up = bool(UPBEAT.search(about or ""))
    tempo = "an upbeat blues song" if up else "a slow blues song"
    sway = "with the beat" if up else "slowly"
    base_sing = (f"A seasoned blues singer with long wavy blonde hair and round glasses, wearing {wearing}, sings {tempo} into a "
                 f"vintage chrome stand microphone on a small stage in a dim, smoky lounge. She is relaxed and completely at ease, her "
                 f"whole body moving with the music: her hips sway {sway} from side to side with the beat and her shoulders roll and dip loosely. ")
    base_band = (f"A seasoned blues singer with long wavy blonde hair and round glasses, wearing {wearing}, stands at a vintage chrome "
                 f"stand microphone on a small stage in a dim, smoky lounge while the band plays. Her lips are closed in a soft, contented smile. ")
    bodies = (["Her hips sway with the beat", "Her weight shifts from hip to hip in time with the music", "Her shoulders bounce lightly with the beat and her hips sway",
               "Her hips sway from side to side and her shoulders roll with the beat", "Her head nods with the rhythm and her hips sway"] if up else
              ["Her hips sway slowly to the music", "Her weight shifts onto one hip and her head tilts", "Her shoulders roll and dip slowly and her hips sway from side to side",
               "Her hips rock slowly", "Her head tilts with the melody and her hips sway", "Her weight shifts from hip to hip",
               "Her hips sway from side to side and her shoulders roll with the beat", "Her head bows slightly and her hips sway slowly"])
    sing = ["as she sings into the microphone", "as she leans in and sings", "as she sings softly close into the microphone",
            "as she sings with feeling", "as she sings, her eyes looking out over the room"]
    strong = ["as she pulls back a little from the microphone and sings out strongly", "as she sings out with feeling, her head tilting back slightly"]
    hold = ["as she holds the long note", "as she draws out the long word"]
    pause = ["In the pause she leans back a little and sways with the band", "In the pause her weight shifts from hip to hip and her shoulders roll with the band",
             "She sways back from the microphone with the beat, her shoulders dipping"]
    left = ["her left hand resting lightly on the stand", "her left hand light on the stand", "her left hand loose on the stand", "her left hand on the stand"]
    band = ["Her left hand rests on the stand and she sways slowly to the band, her head tilting, her right hand loose at her side",
            "She sways to the music, her eyes looking out over the room, her left hand light on the stand, her right hand drifting with the music",
            "Her weight shifts from hip to hip as the band plays, her left hand loose on the stand, her right hand at her side",
            "She listens to the band with a soft smile, her hips swaying, her left hand on the stand, her right hand loose at her side"]
    # Strong lines: the loudest quarter of the song's singing windows (at least 1.3 times her usual level).
    every = {name: [song.state(a, b) for a, b in windows(*p)] for name, p in pieces.items()}
    levels = [lv for sts in every.values() for st, _, lv in sts if st == "sing"]
    loud = max(1.3, float(np.percentile(levels, 75))) if levels else 9.9
    out = {}
    for name, (start, frames) in pieces.items():
        lines, right, closed, last_body = [], "side", False, None
        spans = windows(start, frames)
        states = [("strong" if st == "sing" and lv >= loud else st, h, lv) for st, h, lv in every[name]]
        eyes_left = 1
        for i, ((a, b), (st, held, level)) in enumerate(zip(spans, states)):
            final = b >= song.last + 3 and i == len(spans) - 1
            if st in ("intro", "outro", "band"):
                if final or (st == "outro" and i >= len(spans) - 1):
                    line = base_band + ("The music ends. She stands still at the microphone, her left hand on the stand, her right hand loose at her side, "
                                        "her head bowing slightly, her eyes lowered, her lips closed.") + ONE_HAND + TAIL
                else:
                    line = base_band + rng.choice(band) + "." + ONE_HAND + TAIL
                lines.append(line)
                right, closed = "side", False
                continue
            body = rng.choice([x for x in bodies if x != last_body])
            last_body = body
            lh = rng.choice(left)
            if st == "hold" and held >= 1.6 and eyes_left and i >= 2 and not closed:
                eyes_left -= 1
                closed = True
                line = (f"She closes her eyes, deep in the song, as she holds the long note, her shoulders dipping slowly and her hips rocking "
                        f"from side to side, {lh}, her right hand drifting with the music.")
                right = "drift"
            else:
                nxt = states[i + 1][0] if i + 1 < len(states) else "sing"
                if st == "strong" and right != "open":
                    rh, right = "her right hand opening toward the room", "open"
                elif right == "open":
                    rh, right = "her right hand drifting down to her side", "side"
                elif nxt == "strong" and right == "side":
                    rh, right = "her right hand rising slowly in front of her", "rise"
                elif st == "hold":
                    rh, right = "her right hand drifting with the music", "drift"
                else:
                    rh = rng.choice(["her right hand at her side", "her right hand loose at her side", "her right hand drifting with the music"])
                    right = "side" if "side" in rh else "drift"
                act = rng.choice({"sing": sing, "strong": strong, "hold": hold, "pause": pause}[st])
                opener = "She opens her eyes and her hips sway" if closed else body
                closed = False
                line = (f"{act[0].upper()}{act[1:]}, {lh}, {rh}." if st == "pause" else f"{opener} {act}, {lh}, {rh}.")
            lines.append(base_sing + line + ONE_HAND + TAIL)
        assert len(lines) == len(spans) and all("\n" not in x for x in lines)
        out[name] = lines
    return out
