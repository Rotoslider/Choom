#!/usr/bin/env python3
"""Close-ups of every hand in a stage outfit's start pictures, to count fingers by eye before a song is rendered
from them. Soft As The Night (Dec 11) sang a whole minute with six fingers on one hand: the stool picture had
them, and at the size of the outfit sheet nobody saw it. The hand counter counts hands, not fingers, and nothing
here counts them either: look at the sheet.

    handcrops.py OUT_DIR PICTURES_DIR OUTFIT [OUTFIT...]     (hologram/.venv-songs/bin/python)
    e.g. handcrops.py ~/Videos/"Glass shows" <workspace>/songs/pictures oxblood slip velvet
    handcrops.py --files OUT.png PICTURE [PICTURE...]        (any pictures: Glass Studio, for takes waiting for a pick)

Writes OUT_DIR/<outfit>_hands.png: each hand the landmarker finds, enlarged. A hand it doesn't find (a fist on the
stand, a hand half out of frame) isn't on the sheet: look at those in the picture itself.
"""
import json, os, sys, cv2, numpy as np, mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision
lm = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=BaseOptions(model_asset_path="/home/nuc1/.cache/mediapipe/hand_landmarker.task"), num_hands=4,
    min_hand_detection_confidence=0.2, min_hand_presence_confidence=0.2))
if sys.argv[1] == "--files":  # one sheet of these pictures, each hand labelled with its folder and file
    jobs = [(sys.argv[2], "", [(os.path.splitext(os.path.basename(p))[0], p) for p in sys.argv[3:]])]
else:
    out, P = sys.argv[1], sys.argv[2]
    jobs = []
    for outfit in sys.argv[3:]:
        try:  # the views the outfit has (set.json); the first outfits' fixed list if it has none
            poses = list(json.load(open(f"{P}/{outfit}/set.json"))["pictures"].items())
        except (OSError, ValueError, KeyError):
            poses = [(p, f"{p}.png") for p in ("standing", "original", "stool", "crooner", "handheld", "piano")]
        jobs.append((f"{out}/{outfit}_hands.png", outfit, [(pose, f"{P}/{outfit}/{f}") for pose, f in poses]))
for sheet, outfit, pictures in jobs:
    tiles = []
    for pose, path in pictures:
        f = cv2.imread(path)
        if f is None: continue
        H, W = f.shape[:2]
        r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(f, cv2.COLOR_BGR2RGB)))
        boxes = []
        for h in r.hand_landmarks:
            xs = [p.x * W for p in h]; ys = [p.y * H for p in h]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            s = max(max(xs) - min(xs), max(ys) - min(ys)) * 0.5 + 45
            boxes.append((cx, cy, s))
        print(outfit, pose, len(boxes), "hands found")
        for i, (cx, cy, s) in enumerate(boxes):
            x0, y0, x1, y1 = [int(v) for v in (max(0, cx - s), max(0, cy - s), min(W, cx + s), min(H, cy + s))]
            t = cv2.resize(f[y0:y1, x0:x1], (560, 560), interpolation=cv2.INTER_LANCZOS4)
            cv2.putText(t, f"{outfit} {pose} #{i+1}", (8, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            tiles.append(t)
    if not tiles: continue
    while len(tiles) % 4: tiles.append(np.zeros((560, 560, 3), np.uint8))
    rows = [np.hstack(tiles[i:i + 4]) for i in range(0, len(tiles), 4)]
    cv2.imwrite(sheet, np.vstack(rows))
