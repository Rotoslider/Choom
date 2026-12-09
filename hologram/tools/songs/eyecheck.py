"""Eyes open or closed in each frame of a video (MediaPipe face landmarks, eye opening / eye width, both eyes).
Usage: eyecheck.py video [open_pic closed_pic]  → share of frames with eyes closed and the closed stretches."""
import sys, cv2, numpy as np, mediapipe as mp
from mediapipe.tasks.python import BaseOptions, vision
MODEL = "/home/nuc1/.cache/mediapipe/face_landmarker.task"
lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MODEL), num_faces=1))
EYES = [(159, 145, 33, 133), (386, 374, 362, 263)]
def ratio(bgr):
    r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks: return np.nan
    p = np.array([(q.x, q.y) for q in r.face_landmarks[0]])
    return float(np.mean([np.linalg.norm(p[u] - p[d]) / np.linalg.norm(p[a] - p[b]) for u, d, a, b in EYES]))
if len(sys.argv) > 3:
    o, c = ratio(cv2.imread(sys.argv[2])), ratio(cv2.imread(sys.argv[3])); thr = (o + c) / 2
    print(f"open picture {o:.3f}, closed picture {c:.3f}, threshold {thr:.3f}")
else:
    thr = 0.136  # halfway between eyes_start.png (0.253) and pose_start.png (0.019)
cap = cv2.VideoCapture(sys.argv[1]); v = []
while True:
    ok, f = cap.read()
    if not ok: break
    v.append(ratio(f))
v = np.array(v); closed = v < thr
runs, start = [], None
for i, x in enumerate(list(closed) + [False]):
    if x and start is None: start = i
    if not x and start is not None:
        if i - start >= 12: runs.append((start / 25, i / 25))
        start = None
print(f"{sys.argv[1]}: eyes closed in {100 * np.nanmean(closed):.0f}% of frames; closed half a second or more at: " +
      (", ".join(f"{a:.1f}-{b:.1f} s" for a, b in runs) or "never"))
