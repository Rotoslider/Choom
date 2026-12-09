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
        "its stand, her midnight blue velvet gown, her face, her glasses, her open eyes looking out over the room, and her "
        "left hand resting on the microphone stand.")
VARIATIONS = {
    "turn": "A slight turn: she turns her shoulders a little toward her left and tilts her head a little to one side, her face "
            "calm and soft, her lips relaxed and not smiling, her right hand loose at her side; " + KEEP,
    "hair": "Hair over her shoulder: her long wavy blonde hair is swept forward over her right shoulder, her right hand loose at "
            "her side; " + KEEP,
    "bluelight": "Blue rim light: a soft blue rim light from behind her outlines her hair and shoulders, mixing with the warm "
                 "amber spotlight, her right hand loose at her side; " + KEEP,
}
CROP = (210, 140, 1020, 1360)  # x, y, w, h in the 1440x1920 picture, then 832x1104: the first song's frame


def main():
    base, out = Path(sys.argv[1]), Path(sys.argv[2])
    count = int(sys.argv[sys.argv.index("--count") + 1]) if "--count" in sys.argv else 2
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 41
    out.mkdir(parents=True, exist_ok=True)
    raw = out / "klein"
    raw.mkdir(exist_ok=True)
    for i, (name, prompt) in enumerate(VARIATIONS.items()):
        # One run each: a settings file with several prompts made only the first one (Dec 9).
        if any(prompt.split(":")[0] in f.name for f in raw.glob("2*.png")):
            continue
        settings = json.loads((WAN / "settings/flux2_klein_9b_settings.json").read_text())
        settings.update({"model_type": "flux2_klein_9b", "prompt": prompt, "video_prompt_type": "KI",
                         "image_refs": [str(base.resolve())], "resolution": "1440x1920", "num_inference_steps": 4,
                         "seed": seed + i, "repeat_generation": count, "image_mode": 1})
        (raw / f"settings_{name}.json").write_text(json.dumps(settings, indent=1))
        with open(raw / "wan2gp.log", "a") as log:
            subprocess.run([str(WAN / "venv/bin/python"), "wgp.py", "--process", str(raw / f"settings_{name}.json"), "--output-dir", str(raw)],
                           cwd=WAN, stdout=log, stderr=subprocess.STDOUT, check=True)
    made = sorted(raw.glob("2*.png"))
    tiles = []
    for name, prompt in VARIATIONS.items():
        mine = [f for f in made if prompt.split(":")[0] in f.name]
        for n, f in enumerate(mine, 1):
            im = cv2.imread(str(f))
            x, y, w, h = CROP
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
