"""A dissolve that lines her face up first (for joins where her head sits differently in the two takes, like 3:20.9).
Her head (face and hair) follows the similarity transform (move, turn, size) between the two takes' face landmarks; inside
her face the landmarks' own differences (mouth, eyes) are added; the rest of the frame uses optical flow as before.
Both takes are warped part way to the in-between shape and blended, like a classic face morph."""
import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

_fl = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
    base_options=BaseOptions(model_asset_path="/home/nuc1/.cache/mediapipe/face_landmarker.task"), num_faces=1))


REFINE = False   # Dec 9: by eye the plain face-lined blend is cleanest (refining brought the ghost eyebrow back)
SIGMA, FLOOR = 10.0, 1.0   # how far each landmark's own move spreads; below FLOOR total weight it fades out


def landmarks(x):
    r = _fl.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(np.clip(x, 0, 255).astype(np.uint8), cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks: return None
    h, w = x.shape[:2]
    return np.array([[l.x * w, l.y * h] for l in r.face_landmarks[0]], np.float32)


def field(p, b):
    """Displacement F (at patch positions) so that p(x) shows up at b(x + F(x))."""
    g = lambda x: cv2.cvtColor(np.clip(x, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    F = cv2.calcOpticalFlowFarneback(g(p), g(b), None, 0.5, 4, 31, 5, 7, 1.5, 0)
    lp, lb = landmarks(p), landmarks(b)
    if lp is None or lb is None: return F, False
    M, _ = cv2.estimateAffinePartial2D(lp, lb)
    if M is None: return F, False
    H, W = p.shape[:2]
    gy, gx = np.mgrid[0:H, 0:W].astype(np.float32)
    sim = np.dstack([M[0, 0] * gx + M[0, 1] * gy + M[0, 2] - gx, M[1, 0] * gx + M[1, 1] * gy + M[1, 2] - gy])
    # what the move/turn leaves over at each landmark (mouth, eyes), spread smoothly over her face, on a 1/4 grid
    res = lb - (lp @ M[:, :2].T + M[:, 2])
    qy, qx = np.mgrid[0:H:4, 0:W:4].astype(np.float32)
    q = np.stack([qx.ravel(), qy.ravel()], 1)
    R = np.zeros((q.shape[0], 2), np.float32)
    x0, y0 = lp.min(0) - 40; x1, y1 = lp.max(0) + 40
    near = (q[:, 0] > x0) & (q[:, 0] < x1) & (q[:, 1] > y0) & (q[:, 1] < y1)
    d2 = ((q[near, None, :] - lp[None, :, :]) ** 2).sum(-1)
    wts = np.exp(-d2 / (2 * SIGMA ** 2))
    R[near] = (wts @ res) / np.maximum(wts.sum(1, keepdims=True), FLOOR)
    R = cv2.resize(R.reshape(qy.shape[0], qy.shape[1], 2), (W, H), interpolation=cv2.INTER_LINEAR)
    # her head: the face plus the hair around it, faded out toward the shoulders and the room
    cx, cy = lp.mean(0); fw, fh = np.ptp(lp[:, 0]), np.ptp(lp[:, 1])
    mask = np.zeros((H, W), np.float32)
    cv2.ellipse(mask, (int(cx), int(cy - 0.1 * fh)), (int(1.05 * fw), int(1.0 * fh)), 0, 0, 360, 1.0, -1)
    mask = cv2.GaussianBlur(mask, (0, 0), 18)
    # the microphone and its stand stay put in both takes: keep them out of the head's move
    mic = np.zeros((H, W), np.float32)
    mic[283:414, 379:459] = 1.0; mic[405:, 398:438] = 1.0
    mic = cv2.GaussianBlur(cv2.dilate(mic, np.ones((5, 5), np.uint8)), (0, 0), 3)
    mask = (mask * (1 - mic))[..., None]
    if not REFINE:
        return (mask * (sim + R) + (1 - mask) * F).astype(np.float32), True
    # start from her head's move and turn, then let the flow fine-tune from there (it lands on the right glasses edge)
    init = (mask * sim + (1 - mask) * F).astype(np.float32)
    return cv2.calcOpticalFlowFarneback(g(p), g(b), init, 0.5, 2, 21, 5, 7, 1.5, cv2.OPTFLOW_USE_INITIAL_FLOW), True


def morph_face(p, b, w):
    """p (first take) to b (second take), w = how far toward b."""
    F, ok = field(p, b)
    gy, gx = np.mgrid[0:p.shape[0], 0:p.shape[1]].astype(np.float32)
    pw = cv2.remap(p, gx - w * F[..., 0], gy - w * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    bw = cv2.remap(b, gx + (1 - w) * F[..., 0], gy + (1 - w) * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return (1 - w) * pw + w * bw, ok
