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


STAND_BODIES = ["Her hips sway slowly to the music", "Her weight shifts onto one hip and her head tilts",
                "Her shoulders roll and dip slowly and her hips sway from side to side", "Her hips rock slowly",
                "Her head tilts with the melody and her hips sway", "Her weight shifts from hip to hip",
                "Her hips sway from side to side and her shoulders roll with the beat", "Her head bows slightly and her hips sway slowly"]
SIDE = {"rest": ["at her side", "loose at her side"], "drift": "drifting with the music", "rise": "rising slowly in front of her",
        "open": "opening toward the room", "down": "drifting down to her side"}
# Where her hands are in each start picture (songs/pictures/<outfit>/), and so what every line says about them: a line
# that contradicts the picture's hands grows a third hand. "steady" is the hand that stays put, "free" the one that
# gestures (None: no gestures), "rule" closes every line.
POSES = {
    "standing": {
        "sing": "sings {tempo} into a vintage chrome stand microphone on a small stage",
        "band": "stands at a vintage chrome stand microphone on a small stage",
        "move": "her whole body moving with the music: her hips sway {sway} from side to side with the beat and her shoulders roll and dip loosely",
        "bodies": STAND_BODIES,
        "steady": ["her left hand resting lightly on the stand", "her left hand light on the stand", "her left hand loose on the stand", "her left hand on the stand"],
        "free": "right", "hand": SIDE, "rule": " Only her left hand holds the stand.",
        "end": "She stands still at the microphone, her left hand on the stand, her right hand loose at her side"},
    "stool": {
        "sing": "sits on a tall wooden bar stool and sings {tempo} into a lowered vintage chrome stand microphone in front of her, on a small stage",
        "band": "sits on a tall wooden bar stool at a lowered vintage chrome stand microphone on a small stage",
        "move": "her upper body moving with the music: her shoulders roll and dip loosely and she sways {sway} on the stool",
        "bodies": ["She sways slowly on the stool", "Her shoulders roll and dip slowly", "She leans a little toward the microphone, her shoulders swaying",
                   "Her head tilts with the melody and her shoulders sway", "She rocks gently on the stool with the beat", "Her shoulders lift and fall with the music"],
        "steady": ["her left hand resting on her knee", "her left hand on her knee", "her left hand relaxed on her knee"],
        "free": "right", "hand": {"rest": ["resting on her thigh", "back on her thigh"], "drift": "moving gently with the music",
                                  "rise": "lifting slowly from her thigh", "open": "lifting from her thigh and opening toward the room",
                                  "down": "settling back onto her thigh"},
        "rule": " She stays seated on the stool, and her left hand stays on her knee.",
        "end": "She sits still on the stool, both hands resting on her knees"},
    "crooner": {
        "sing": "leans in to a vintage chrome stand microphone with both hands wrapped around the stand and sings {tempo} on a small stage",
        "band": "stands close to a vintage chrome stand microphone with both hands wrapped around the stand on a small stage",
        "move": "her whole body moving with the music: her hips sway {sway} and her shoulders roll and dip loosely",
        "bodies": ["Her hips sway slowly to the music", "Her shoulders roll and dip slowly", "Her head tilts with the melody and her hips sway",
                   "Her weight shifts from hip to hip", "She leans in closer to the microphone, her hips swaying", "Her head bows slightly and her hips sway slowly"],
        "steady": ["both hands wrapped around the stand", "both hands holding the stand at chest height", "both hands on the stand"],
        "free": None, "strong_hands": "both hands drawing the stand a little toward her",
        "rule": " Both her hands stay on the stand.",
        "end": "She stands still at the microphone, both hands on the stand"},
    "handheld": {
        "sing": "holds a vintage chrome microphone in her right hand close to her lips, the empty microphone stand beside her, and sings {tempo} on a small stage",
        "band": "holds a vintage chrome microphone in her right hand, the empty microphone stand beside her, on a small stage",
        "move": "her whole body moving with the music: her hips sway {sway} from side to side and her shoulders roll and dip loosely",
        "bodies": STAND_BODIES,
        "steady": ["her right hand holding the microphone close to her lips", "the microphone in her right hand near her lips",
                   "her right hand holding the microphone just below her lips"],
        "free": "left", "hand": SIDE, "rule": " Her right hand keeps the microphone near her lips.",
        "end": "She lowers the microphone a little and stands still, her left hand loose at her side"},
    "piano": {
        "sing": "stands beside a black grand piano with her left hand resting on its closed lid and sings {tempo} into a vintage chrome stand microphone in front of her, on a small stage",
        "band": "stands beside a black grand piano with her left hand resting on its closed lid, a vintage chrome stand microphone in front of her, on a small stage",
        "move": "her whole body moving with the music: her hips sway {sway} and her shoulders roll and dip loosely",
        "bodies": STAND_BODIES,
        "steady": ["her left hand resting on the piano lid", "her left hand on the piano lid", "her left hand light on the piano lid"],
        "free": "right", "hand": SIDE, "rule": " Her left hand stays on the piano lid.",
        "end": "She stands still by the piano, her left hand on its lid, her right hand loose at her side"},
    "sideon": {  # her back half to the room, her right hand mostly hidden in front of her: no gestures
        "sing": "stands turned sideways, her back half to the room, looking back over her left shoulder, her left hand on a vintage chrome microphone stand beside her, and sings {tempo} into the microphone on a small stage",
        "band": "stands turned sideways, her back half to the room, her left hand on a vintage chrome microphone stand beside her, on a small stage",
        "move": "her body moving gently with the music: her shoulders roll and her hips sway {sway}",
        "bodies": ["Her shoulders roll slowly", "She sways gently, still turned sideways", "Her head tilts, her eyes back over her shoulder on the room",
                   "Her hips sway slowly to the music", "She glances back over her shoulder at the room"],
        "steady": ["her left hand on the stand, her right hand loose in front of her", "her left hand resting on the stand, her right hand still",
                   "her left hand light on the stand, her right hand loose in front of her"],
        "free": None, "strong_hands": "her left hand tightening on the stand, her right hand still",
        "rule": " Her left hand stays on the stand, and she stays turned sideways, looking back over her shoulder.",
        "end": "She stands still, turned sideways, her left hand on the stand"},
}


def write(song, pieces, wearing, about="", seed=0, poses=None):
    """{piece name: [line per window]} for pieces {name: (start frame, frames)}; poses {name: pose} picks each piece's
    profile from POSES (standing if not given)."""
    rng = random.Random(seed)
    up = bool(UPBEAT.search(about or ""))
    tempo = "an upbeat blues song" if up else "a slow blues song"
    sway = "with the beat" if up else "slowly"
    who = f"A seasoned blues singer with long wavy blonde hair and round glasses, wearing {wearing}, "
    sing = ["as she sings into the microphone", "as she leans in and sings", "as she sings softly close into the microphone",
            "as she sings with feeling", "as she sings, her eyes looking out over the room"]
    strong = ["as she sings out strongly", "as she sings out with feeling, her head tilting back slightly"]
    hold = ["as she holds the long note", "as she draws out the long word"]
    # Strong lines: the loudest quarter of the song's singing windows (at least 1.3 times her usual level).
    every = {name: [song.state(a, b) for a, b in windows(*p)] for name, p in pieces.items()}
    levels = [lv for sts in every.values() for st, _, lv in sts if st == "sing"]
    loud = max(1.3, float(np.percentile(levels, 75))) if levels else 9.9
    out = {}
    for name, (start, frames) in pieces.items():
        P = POSES[(poses or {}).get(name, "standing")]
        base_sing = who + P["sing"].format(tempo=tempo) + f" in a dim, smoky lounge. She is relaxed and completely at ease, {P['move'].format(sway=sway)}. "
        base_band = who + P["band"] + " in a dim, smoky lounge while the band plays. Her lips are closed in a soft, contented smile. "
        free, H = P["free"], P.get("hand")
        fh = (lambda what: f"her {free} hand {what}") if free else None
        rest = (lambda: fh(rng.choice(H["rest"]))) if free else None
        lines, pos, closed, last_body = [], "rest", False, None
        spans = windows(start, frames)
        states = [("strong" if st == "sing" and lv >= loud else st, h, lv) for st, h, lv in every[name]]
        eyes_left = 1
        for i, ((a, b), (st, held, level)) in enumerate(zip(spans, states)):
            steady = rng.choice(P["steady"])
            final = b >= song.last + 3 and i == len(spans) - 1
            if st in ("intro", "outro", "band"):
                if final or (st == "outro" and i >= len(spans) - 1):
                    line = base_band + f"The music ends. {P['end']}, her head bowing slightly, her eyes lowered, her lips closed."
                else:
                    sway_line = rng.choice(["she sways slowly to the band, her head tilting", "she listens to the band, her eyes looking out over the room",
                                            "she moves gently with the music"])
                    line = base_band + f"{steady[0].upper()}{steady[1:]}, {sway_line}" + (f", {rest()}." if free else ".")
                lines.append(line + P["rule"] + TAIL)
                pos, closed = "rest", False
                continue
            body = rng.choice([x for x in P["bodies"] if x != last_body])
            last_body = body
            if st == "hold" and held >= 1.6 and eyes_left and i >= 2 and not closed:
                eyes_left -= 1
                closed = True
                line = f"She closes her eyes, deep in the song, as she holds the long note, her shoulders dipping slowly, {steady}" + (f", {fh(H['drift'])}." if free else ".")
                pos = "drift"
            else:
                nxt = states[i + 1][0] if i + 1 < len(states) else "sing"
                if not free:
                    hands = P["strong_hands"] if st == "strong" else steady
                    parts = [hands]
                else:
                    if st == "strong" and pos != "open":
                        hh, pos = fh(H["open"]), "open"
                    elif pos == "open":
                        hh, pos = fh(H["down"]), "rest"
                    elif nxt == "strong" and pos == "rest":
                        hh, pos = fh(H["rise"]), "rise"
                    elif st == "hold":
                        hh, pos = fh(H["drift"]), "drift"
                    else:
                        if rng.random() < 0.6:
                            hh, pos = rest(), "rest"
                        else:
                            hh, pos = fh(H["drift"]), "drift"
                    parts = [steady, hh]
                act = rng.choice({"sing": sing, "strong": strong, "hold": hold, "pause": sing}[st])
                opener = "She opens her eyes and moves with the music" if closed else body
                closed = False
                line = f"{opener} {act}, " + ", ".join(parts) + "."
            lines.append(base_sing + line + P["rule"] + TAIL)
        assert len(lines) == len(spans) and all("\n" not in x for x in lines)
        out[name] = lines
    return out
