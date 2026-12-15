"""Count hands per frame (MediaPipe hand landmarker, up to 4). Flags frames with 3+ hands.
usage: handcount.py video [step] [t0 t1]  -> prints runs of 3+ hands (seconds), writes <video>.hands.json

A frame read as three or more hands gets a second look before it counts (You Only Get One, Dec 15: a red
"third hand at 1:43" and two patches rendered twice, 90 minutes, for hands nobody could see):
  - a "hand" that isn't on her is a thing in the room (the lamp by the piano, the glasses on the bar): her
    outline comes from the selfie segmenter, and a hand has to lie on it;
  - a "hand" with no skin under it, when her other hands have skin, is her hair or her shoulder;
  - one hand read twice (a moving hand, or the hand round the microphone: two skeletons laid over the same
    fingers, wrists up to 150 px apart) is one hand.
The last one has a price: two real hands laid right on top of each other read the same way, so a grown hand lying
exactly on a real one is no longer counted. Every such read checked so far was one hand read twice or two hands
round the stand. An arm grown at her side, away from her hands, still counts. Look at every view by eye as well.
Each frame's json keeps what the landmarker said first ("raw") and what was taken out ("dropped")."""
import json, os, sys
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision

MODEL = "/home/nuc1/.cache/mediapipe/hand_landmarker.task"
lm = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
    base_options=BaseOptions(model_asset_path=MODEL), num_hands=4,
    min_hand_detection_confidence=0.3, min_hand_presence_confidence=0.3))

SEG = "/home/nuc1/.cache/mediapipe/selfie_multiclass_256x256.tflite"  # 0 background, 2 body skin
seg = vision.ImageSegmenter.create_from_options(vision.ImageSegmenterOptions(
    base_options=BaseOptions(model_asset_path=SEG), output_category_mask=True)) if os.path.exists(SEG) else None
if seg is None:
    print("no", SEG, "- things in the room are not told from hands")


def same_hand(a, b):
    """Two skeletons over the same fingers: every joint of one lies close to some joint of the other."""
    size = min(np.ptp(a, 0).max(), np.ptp(b, 0).max()) or 1
    d = np.linalg.norm(a[:, None] - b[None], axis=2)
    return min(d.min(1).mean(), d.min(0).mean()) / size < 0.22 and np.linalg.norm(a - b, axis=1).mean() / size < 0.65


def second_look(img, pts):
    """pts: one 21x2 array per hand, in pixels. Returns the ones that stay, and why the others went."""
    dropped = []
    if seg is not None:
        m = seg.segment(img).category_mask.numpy_view().squeeze()
        H, W = m.shape
        cls = [m[np.clip(p[:, 1].astype(int), 0, H - 1), np.clip(p[:, 0].astype(int), 0, W - 1)] for p in pts]
        on, skin = [(c != 0).mean() for c in cls], [(c == 2).mean() for c in cls]
        keep = []
        for i, p in enumerate(pts):
            if on[i] < 0.5:
                dropped.append("not on her")
            elif skin[i] < 0.3 and any(s >= 0.5 for j, s in enumerate(skin) if j != i):
                dropped.append("no skin")
            else:
                keep.append(p)
        pts = keep
    keep = []
    for p in sorted(pts, key=lambda p: -np.ptp(p, 0).prod()):  # the fuller read of a hand stays
        if any(same_hand(p, q) for q in keep):
            dropped.append("read twice")
        else:
            keep.append(p)
    return keep, dropped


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
        img = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(f, cv2.COLOR_BGR2RGB))
        r = lm.detect(img)
        hs, pts = [], []
        for h in r.hand_landmarks:  # wrist x,y in pixels; drop near-duplicates (same hand found twice)
            x, y = h[0].x * f.shape[1], h[0].y * f.shape[0]
            if all(abs(x - a) + abs(y - b) > 40 for a, b in hs):
                hs.append((round(x), round(y)))
                pts.append(np.array([(q.x * f.shape[1], q.y * f.shape[0]) for q in h]))
        o = {"f": k, "t": round(k / fps, 2), "n": len(hs), "wrists": hs}
        if len(hs) >= 3:
            keep, dropped = second_look(img, pts)
            if dropped:
                o.update(raw=len(hs), dropped=dropped, n=len(keep), wrists=[(round(p[0][0]), round(p[0][1])) for p in keep])
        out.append(o)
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
gone = [w for o in out if o["n"] < 3 for w in o.get("dropped", [])]
print("frames checked", len(out), "| 3+ hands in", sum(o["n"] >= 3 for o in out),
      "| not hands after a second look:", ", ".join(f"{gone.count(w)} {w}" for w in dict.fromkeys(gone)) or "none")
for a, b in runs:
    print(f"  3+ hands {a // 60:.0f}:{a % 60:05.2f} - {b // 60:.0f}:{b % 60:05.2f}")
