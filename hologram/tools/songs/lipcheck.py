"""Genesis's three checks on a singing render: drift (mouth vs voice, early vs late), plosives (lips shut on
p/b/m) and held vowels (does the jaw hold), with the jaw tracked apart from the lips.
python lipcheck.py <video.mp4> <vocals 16 kHz mono wav, same start> <words.json> <out prefix>"""
import json, math, sys, wave
import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

video, vocals, words_path, out = sys.argv[1:5]
MODEL = "/home/nuc1/.cache/mediapipe/face_landmarker.task"
UP, LO, CHIN, NOSE, EYE_L, EYE_R, CORNER_L, CORNER_R = 13, 14, 152, 1, 33, 263, 61, 291

cap = cv2.VideoCapture(video)
fps = cap.get(cv2.CAP_PROP_FPS)
ok, first_frame = cap.read()  # frames are read as they are tracked: a whole song would not fit in memory
H, W = first_frame.shape[:2]
cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
lm = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=MODEL), num_faces=1))


def detect(bgr, box=None):
    x0, y0, s = box if box else (0, 0, None)
    crop = bgr[y0:y0 + s, x0:x0 + s] if box else bgr
    ch, cw = crop.shape[:2]
    r = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB)))).face_landmarks
    if not r:
        return None
    return {k: (x0 + r[0][k].x * cw, y0 + r[0][k].y * ch) for k in (UP, LO, CHIN, NOSE, EYE_L, EYE_R, CORNER_L, CORNER_R)}


# Her face is too small to find in the whole picture: scan squares of the upper half for it, then follow it
# frame to frame in a square centred on where it was last (she sways).
def scan(bgr, s=280):
    for y in range(0, H // 2, s // 4):
        for x in range(0, W - s + 1, s // 4):
            p = detect(bgr, (x, y, s))
            if p:
                return p
    return None


def box_at(p, s=280):
    nx, ny = p[NOSE]
    return (int(min(max(0, nx - s / 2), W - s)), int(min(max(0, ny - s / 2), H - s)), s)


pts, last = [], scan(first_frame)
while True:
    ok, f = cap.read()
    if not ok:
        break
    p = (detect(f, box_at(last)) or detect(f, box_at(last, 400))) if last else None
    p = p or scan(f)
    pts.append(p)
    last = p or last
N = len(pts)
missing = sum(p is None for p in pts)
lips, jaw, mouth_box = [], [], []
for p in pts:
    if p is None:
        lips.append(np.nan); jaw.append(np.nan); mouth_box.append(None); continue
    eye = math.dist(p[EYE_L], p[EYE_R])
    lips.append(math.dist(p[UP], p[LO]) / eye)
    jaw.append(math.dist(p[NOSE], p[CHIN]) / eye)
    mouth_box.append(((p[UP][0] + p[LO][0]) / 2, (p[UP][1] + p[LO][1]) / 2, eye))
lips, jaw = np.array(lips), np.array(jaw)
for a in (lips, jaw):  # fill the odd missed frame from its neighbours
    bad = np.isnan(a)
    if bad.any():
        a[bad] = np.interp(np.flatnonzero(bad), np.flatnonzero(~bad), a[~bad])

# The voice, one loudness value per video frame (log energy of the isolated vocals).
with wave.open(vocals) as f:
    sr = f.getframerate()
    x = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
hop = sr / fps
x = np.pad(x, (0, max(0, int((N + 1) * hop) - len(x))))  # the video runs a few frames past the audio
voice =np.array([np.sqrt(np.mean(x[int(i * hop):int((i + 1) * hop)] ** 2) + 1e-12) for i in range(N)])
voice = np.clip(20 * np.log10(voice), voice.max() and 20 * np.log10(voice.max()) - 45, None)


def z(a):
    return (a - a.mean()) / (a.std() + 1e-9)


def best_lag(sig, t0, t1, span=12):
    """Lag (frames, + = mouth after the voice) where sig best follows the voice inside [t0, t1) seconds."""
    i0, i1 = int(t0 * fps), min(int(t1 * fps), N)
    best = None
    for lag in range(-span, span + 1):
        a = sig[i0 + lag:i1 + lag] if i0 + lag >= 0 and i1 + lag <= len(sig) else None
        if a is None or len(a) < 20:
            continue
        c = float(np.corrcoef(z(a), z(voice[i0:i1]))[0, 1])
        if best is None or c > best[1]:
            best = (lag, c)
    return best


np.save(f"{out}_series.npy", np.vstack([jaw, lips, voice]))
report = {"frames": N, "fps": fps, "size": [W, H], "face_missing_frames": missing, "drift": []}
for t0, t1 in [(a, a + 20) for a in range(0, int(N / fps), 20)] if N / fps > 30 else ((0, 10), (10, 20), (20, 30)):
    if not best_lag(jaw, t0, t1):
        continue  # the clip doesn't reach this far
    lj, cj = best_lag(jaw, t0, t1)
    ll, cl = best_lag(lips, t0, t1)
    report["drift"].append({"seconds": f"{t0}-{t1}", "jaw_lag_ms": round(lj * 1000 / fps), "jaw_follows": round(cj, 2),
                            "lips_lag_ms": round(ll * 1000 / fps), "lips_follow": round(cl, 2)})

words = [w for w in json.load(open(words_path)) if w["end"] < N / fps]
sung =np.concatenate([np.arange(int(w["start"] * fps), int(w["end"] * fps)) for w in words])
open_lips = float(np.median(lips[sung]))
checks = []
for w in words:
    t = w["w"].lower().strip(",.")
    # Lips must shut at the start of p/b/m words, and for the p in "stopped" (searched across the word).
    if t[0] in "pbm" or t == "stopped":
        # Whisper's word starts run a little early in singing (the "p" of "packed" closed 0.24 s after its start).
        a, b = (w["start"] - 0.15, w["start"] + 0.35) if t[0] in "pbm" else (w["start"], w["end"])
        i0, i1 = max(0, int(a * fps)), min(N, int(b * fps) + 1)
        k = i0 + int(np.argmin(lips[i0:i1]))
        checks.append({"kind": "lips shut", "word": w["w"], "t": round(k / fps, 2), "frame": k,
                       "lip_gap_vs_open": round(float(lips[k] / open_lips), 2)})
    if w["end"] - w["start"] >= 0.85 and t not in ("you", "the") or t in ("know", "go", "mind"):
        i0, i1 = int(w["start"] * fps), int(w["end"] * fps)
        seg = jaw[i0:i1]
        checks.append({"kind": "held vowel", "word": w["w"], "t": round(w["start"], 2), "frame": (i0 + i1) // 2,
                       "seconds": round(w["end"] - w["start"], 2), "jaw_open_vs_rest": round(float(seg.mean() / np.percentile(jaw, 10)), 3),
                       "jaw_wobble": round(float(seg.std() / (np.percentile(jaw, 95) - np.percentile(jaw, 5) + 1e-9)), 2)})
report["open_lip_gap_median"] = round(open_lips, 3)
report["checks"] = checks
json.dump(report, open(f"{out}_report.json", "w"), indent=1)
print(json.dumps(report, indent=1))

# A sheet of mouth close-ups at every checkpoint, labelled, for looking with our own eyes.
need = sorted({c["frame"] for c in checks})
grab, k, cap = {}, 0, cv2.VideoCapture(video)
while need and k <= need[-1]:
    ok, f = cap.read()
    if not ok:
        break
    if k in need:
        grab[k] = f
    k += 1
tiles = []
for c in checks:
    mb = mouth_box[c["frame"]] or next(m for m in mouth_box if m)
    mx, my, eye = mb
    s = int(eye * 1.6)
    x0, y0 = int(max(0, mx - s / 2)), int(max(0, my - s * 0.55))
    crop = cv2.resize(grab[c["frame"]][y0:y0 + s, x0:x0 + s], (240, 240), interpolation=cv2.INTER_CUBIC)
    label = f"{c['word'].strip(',')} {c['t']:.2f}s"
    cv2.putText(crop, label, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(crop, "SHUT?" if c["kind"] == "lips shut" else "HELD", (6, 230), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (120, 255, 255), 1, cv2.LINE_AA)
    tiles.append(crop)
while len(tiles) % 6:
    tiles.append(np.zeros_like(tiles[0]))
sheet = np.vstack([np.hstack(tiles[i:i + 6]) for i in range(0, len(tiles), 6)])
cv2.imwrite(f"{out}_mouths.jpg", sheet)

# The two curves over time, so drift shows as a picture too.
PW = max(1500, int(N / fps * 40))
plot = np.full((300, PW, 3), 255, np.uint8)
n = N
for sig, color in ((voice, (180, 180, 180)), (jaw, (40, 40, 200)), (lips, (200, 80, 40))):
    s = (sig - np.percentile(sig, 2)) / (np.percentile(sig, 98) - np.percentile(sig, 2) + 1e-9)
    p = np.array([[int(i * PW / n), int(280 - 260 * min(max(v, 0), 1))] for i, v in enumerate(s)], np.int32)
    cv2.polylines(plot, [p], False, color, 1, cv2.LINE_AA)
for sec in range(0, int(n / fps) + 1, 5):
    x = int(sec * fps * PW / n)
    cv2.line(plot, (x, 0), (x, 300), (230, 230, 230), 1)
    cv2.putText(plot, f"{sec}s", (x + 2, 296), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1)
cv2.putText(plot, "grey: voice   red: jaw   blue: lips", (8, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (60, 60, 60), 1)
cv2.imwrite(f"{out}_curves.png", plot)
