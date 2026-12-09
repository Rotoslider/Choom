"""Count hands per frame (MediaPipe hand landmarker, up to 4). Flags frames with 3+ hands.
usage: handcount.py video [step] [t0 t1]  -> prints runs of 3+ hands (seconds), writes <video>.hands.json"""
import json, sys
import cv2
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

MODEL = "/home/nuc1/.cache/mediapipe/hand_landmarker.task"
lm = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=BaseOptions(model_asset_path=MODEL), num_hands=4,
    min_hand_detection_confidence=0.3, min_hand_presence_confidence=0.3))

path = sys.argv[1]
step = int(sys.argv[2]) if len(sys.argv) > 2 else 5
cap = cv2.VideoCapture(path); fps = cap.get(cv2.CAP_PROP_FPS)
t0 = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
t1 = float(sys.argv[4]) if len(sys.argv) > 4 else 1e9
cap.set(cv2.CAP_PROP_POS_FRAMES, int(t0 * fps)); k = int(t0 * fps)
out = []
while True:
    ok, f = cap.read()
    if not ok or k / fps > t1:
        break
    if k % step == 0:
        r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(f, cv2.COLOR_BGR2RGB)))
        hs = []
        for h in r.hand_landmarks:  # wrist x,y in pixels; drop near-duplicates (same hand found twice)
            x, y = h[0].x * f.shape[1], h[0].y * f.shape[0]
            if all(abs(x - a) + abs(y - b) > 40 for a, b in hs):
                hs.append((round(x), round(y)))
        out.append({"f": k, "t": round(k / fps, 2), "n": len(hs), "wrists": hs})
    k += 1
json.dump(out, open(path + ".hands.json", "w"))
runs, cur = [], None
for o in out:
    if o["n"] >= 3:
        cur = [o["t"], o["t"]] if cur is None else [cur[0], o["t"]]
    elif cur:
        runs.append(cur); cur = None
if cur:
    runs.append(cur)
print("frames checked", len(out), "| 3+ hands in", sum(o["n"] >= 3 for o in out))
for a, b in runs:
    print(f"  3+ hands {a // 60:.0f}:{a % 60:05.2f} - {b // 60:.0f}:{b % 60:05.2f}")
