#!/usr/bin/env python3
"""Start-picture variations for songs sung in the same stage outfit (Dec 2026). Donny: one start picture for every
song would make every video look the same, since her eyes, pose and framing follow the start picture for the
whole song. These are Klein edits (Wan2GP's flux2_klein_9b) of the outfit's full-size lounge picture, each changing
one thing: a slight turn, her hair, the light. (Her right hand on her hip didn't work: Klein put both hands on her
hips every time. A smile is kept out too: a smiling start picture keeps her smiling through the whole song.) Her left hand stays on the stand and her eyes stay
open: "Only her left hand holds the stand" is in every movement line, because a right hand on the stand grew a
third hand, and her eyes follow the picture. Each is cropped to the song frame (from her knees up, 832x1104), the
same way the first song's picture was.

    variations.py BASE_FULL.png OUT_DIR [--count 2] [--seed 41]
    variations.py velvet_full.png OUT_DIR --swap "a black satin slip dress..." --count 3     (a new stage outfit)
    variations.py OUTFIT_full.png OUT_DIR --poses --wearing "her black satin slip dress..." --only stool,crooner,handheld,piano

Writes OUT_DIR/<variation>_<n>.png (the song frame) and contact.jpg (all of them, labelled).
"""
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

WAN = Path.home() / "pinokio/api/wan2gp/app"
KEEP = ("keep everything else in the picture exactly the same: the lounge, the spotlight, the candles, the microphone and "
        "its stand, {wearing}, her face, her glasses, her open eyes looking out over the room, and her "
        "left hand resting on the microphone stand.")
VARIATIONS = {
    "turn": "A slight turn: she turns her shoulders a little toward her left and tilts her head a little to one side, her face "
            "calm and soft, her lips relaxed and not smiling, her right hand loose at her side; " + KEEP,
    "hair": "Hair over her shoulder: her long wavy blonde hair is swept forward over her right shoulder, her right hand loose at "
            "her side; " + KEEP,
    "bluelight": "Blue rim light: a soft blue rim light from behind her outlines her hair and shoulders, mixing with the warm "
                 "amber spotlight, her right hand loose at her side; " + KEEP,
}
# Physically different poses (Donny, Dec 9: hair and light alone looked the same; LongCat barely moves, so the start
# picture has to carry the difference). Same gown, same amber lounge.
KEEP_ROOM = ("keep the dim smoky lounge, the warm amber spotlight from above, the candles on the tables behind her, the haze, "
             "{wearing}, her face, her round glasses and her long wavy blonde hair exactly the same; "
             "her face calm and soft, not smiling, her eyes open.")
POSES = {
    "stool": "Seated on a stool: change her pose: she now sits on a tall wooden bar stool at the microphone, the chrome microphone "
             "stand lowered to her height in front of her, her left hand resting on the stand, her right hand resting on her knee, "
             "{legs}; " + KEEP_ROOM,
    "crooner": "Leaning in: change her pose: she leans toward the microphone with both hands wrapped around the chrome stand at chest "
               "height, the stand tilted slightly toward her, her chin up and her eyes wide open, looking straight out over the room "
               "past the microphone (not down); " + KEEP_ROOM,
    "handheld": "Microphone in her hand: change her pose: she has lifted the microphone off its stand and holds it in her right "
                "hand at chin height, a little below her lips, her left hand loose at her side, the empty chrome stand standing "
                "beside her; " + KEEP_ROOM,
    "piano": "By the piano: change the stage a little and her pose: a black grand piano stands behind her to her right, and she "
             "stands at its curve with her left elbow resting on the closed lid, the chrome microphone on its stand in front of her, "
             "her right hand loose at her side; " + KEEP_ROOM,
    "sideon": "Side-on: change her pose: she stands turned sideways to her right, toward the band, her body in profile, and looks "
              "back over her left shoulder at the viewer, her left hand on the microphone stand, her right hand loose at her side; " + KEEP_ROOM,
}
# More views (Dec 12, Donny: three songs in a row looked like "the same thing with different music"; only the
# outfit changed). These move her somewhere else in the lounge or bring the camera in, so songs can each use a
# different handful. KEEP_HER leaves the room free to change around her.
KEEP_HER = ("keep the dim smoky lounge's warm amber light and haze, {wearing}, her face, her round glasses and her long wavy "
            "blonde hair exactly the same; her face calm and soft, not smiling, her eyes open, looking at the viewer.")
POSES.update({
    "lean": "Leaning on the piano: change the stage a little and her pose: a black grand piano stands right behind her, and she "
            "leans back against its curve, her two hands resting on the piano's edge on either side of her hips, the chrome "
            "microphone on its stand in front of her at her lips; " + KEEP_ROOM,
    "bar": "At the bar: change where she is in the lounge and her pose: she sits on a tall bar stool at the lounge's dark wooden "
           "bar, turned toward the viewer, her left forearm resting on the bar top beside a small candle, and she holds a chrome "
           "microphone in her right hand at chin height, a little below her lips; she has two arms only, one on the bar and one "
           "holding the microphone, and her lap is empty with no hand in it; behind the bar, shelves of bottles glow softly; "
           + KEEP_HER,
    "bench": "On the piano bench: change the stage and her pose: she sits on the bench of a black grand piano, turned away from "
             "the keys to face the viewer, the piano behind her, and she holds a chrome microphone in her right hand at chin "
             "height, a little below her lips, her left hand resting on her knee; candles on the tables behind her; " + KEEP_HER,
    "edge": "On the edge of the stage: change her pose: she sits on the front edge of the small wooden stage, her legs folded to "
            "one side, and she holds a chrome microphone in her right hand at chin height, a little below her lips, her left "
            "hand resting flat on the stage beside her; the microphone stand stands empty behind her; " + KEEP_ROOM,
    "closeup": "Close-up: move the camera in close: she is framed from the chest up, her head and shoulders filling the picture, "
               "the chrome stand microphone just below her lips, her hands and arms below the picture and out of sight; "
               + KEEP_ROOM,
})
WHOLE_PICTURE = {"closeup"}  # the camera is already where it should be: the whole Klein picture is the song frame

# A new stage outfit (Dec 10): the velvet gown's full-size picture with only her clothes changed, so every outfit
# has the same lounge, light, framing and pose to start from; then the poses above are made from it.
SWAP = {"standing": "Change her clothes: she now wears {new}. Keep everything else in the picture exactly the same: her pose, "
                    "her left hand resting on the microphone stand, her right hand loose at her side, her face calm and soft and "
                    "not smiling, her round glasses, her long wavy blonde hair, her open eyes looking out over the room, the dim "
                    "smoky lounge, the warm amber spotlight from above, the candles on the tables behind her, the haze, and the "
                    "chrome microphone and its stand."}
VELVET = "her midnight blue velvet off-the-shoulder gown"
VELVET_LEGS = "her legs crossed so the slit of her gown falls open at the knee"
CROP = (210, 140, 1020, 1360)  # x, y, w, h in the 1440x1920 picture, then 832x1104: the first song's frame


def face_crop(im):
    """The song frame placed so her face sits where it does in the first song's picture (a seated pose is lower):
    the face's middle at 50% across and 18.5% down, the frame 1020x1360, kept inside the picture."""
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions, vision
    fl = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(Path.home() / ".cache/mediapipe/face_landmarker.task")), num_faces=1))
    r = fl.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(im, cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks:
        return CROP
    H, W = im.shape[:2]
    cx = np.mean([q.x for q in r.face_landmarks[0]]) * W
    cy = np.mean([q.y for q in r.face_landmarks[0]]) * H
    w, h = 1020, 1360
    x = int(np.clip(cx - 0.5 * w, 0, W - w))
    y = int(np.clip(cy - FACE_Y * h, 0, H - h))
    return x, y, w, h


FACE_Y = 0.185  # the first song picture: face middle 49.6% across, 18.5% down


def main():
    base, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()  # Klein runs from its own folder
    count = int(sys.argv[sys.argv.index("--count") + 1]) if "--count" in sys.argv else 2
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 41
    out.mkdir(parents=True, exist_ok=True)
    arg = lambda k, d=None: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d  # noqa: E731
    wearing = arg("--wearing", VELVET)  # as the edit prompts say it: "her black satin slip dress..."
    words = {"wearing": wearing, "legs": arg("--legs", VELVET_LEGS if wearing == VELVET else "her legs crossed at the knee"),
             "new": arg("--swap", "")}
    chosen = SWAP if "--swap" in sys.argv else POSES if "--poses" in sys.argv else VARIATIONS
    only = arg("--only")
    chosen = {k: v.format(**words) for k, v in chosen.items() if not only or k in only.split(",")}
    # A touch-up of one finished song picture (Dec 12: a hand with an extra finger on a take Donny liked):
    #   variations.py TAKE.png OUT_DIR --fix "Natural hand: redraw ..." --name bar --count 3
    # Klein edits the 832x1104 picture as it is; nothing is cropped.
    fix = "--fix" in sys.argv
    if fix:
        chosen = {arg("--name", "fix"): arg("--fix")}
    raw = out / "klein"
    raw.mkdir(exist_ok=True)
    for i, (name, prompt) in enumerate(chosen.items()):
        # One run each: a settings file with several prompts made only the first one (Dec 9).
        if any(prompt.split(":")[0] in f.name for f in raw.glob("2*.png")):
            continue
        settings = json.loads((WAN / "settings/flux2_klein_9b_settings.json").read_text())
        settings.update({"model_type": "flux2_klein_9b", "prompt": prompt, "video_prompt_type": "KI",
                         "image_refs": [str(base.resolve())], "resolution": "832x1104" if fix else "1440x1920", "num_inference_steps": 4,
                         "seed": seed + i, "repeat_generation": count, "image_mode": 1})
        (raw / f"settings_{name}.json").write_text(json.dumps(settings, indent=1))
        with open(raw / "wan2gp.log", "a") as log:
            subprocess.run([str(WAN / "venv/bin/python"), "wgp.py", "--process", str(raw / f"settings_{name}.json"), "--output-dir", str(raw)],
                           cwd=WAN, stdout=log, stderr=subprocess.STDOUT, check=True)
    made = sorted(raw.glob("2*.png"))
    tiles = []
    for name, prompt in chosen.items():
        mine = [f for f in made if prompt.split(":")[0] in f.name]
        for n, f in enumerate(mine, 1):
            im = cv2.imread(str(f))
            x, y, w, h = ((0, 0, im.shape[1], im.shape[0]) if fix
                          else (0, 0, im.shape[1], int(im.shape[1] * 1104 / 832)) if name in WHOLE_PICTURE
                          else face_crop(im) if ("--poses" in sys.argv or "--swap" in sys.argv) else CROP)
            frame = cv2.resize(im[y:y + h, x:x + w], (832, 1104), interpolation=cv2.INTER_LANCZOS4)
            dst = out / f"{name}_{n}.png"
            cv2.imwrite(str(dst), frame)
            t = cv2.resize(frame, (312, 414))
            cv2.putText(t, f"{name} {n}", (8, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
            tiles.append(t)
    if tiles:
        cols = 4
        rows = [np.hstack(tiles[i:i + cols] + [np.zeros_like(tiles[0])] * (cols - len(tiles[i:i + cols]))) for i in range(0, len(tiles), cols)]
        cv2.imwrite(str(out / "contact.jpg"), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"{len(tiles)} variations in {out}")


if __name__ == "__main__":
    main()
