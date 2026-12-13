"""Joining a song's pieces and patches into one video (Dec 2026; from splice_v3.py and splice_v5.py, "Just The Echo").

Every join is a 19-frame dissolve placed where the two takes agree over the whole dissolve: her face, her mouth,
her arms and her hands on the stand. One matching frame isn't enough: at 2:20 her hand was rising in one take
and falling in the other. The dissolve slides both takes along the motion between them (optical flow), so her
face doesn't show twice. Where her head sits at a different tilt in the two takes (face landmarks more than 10 px
apart), her head is lined up first from its landmarks. Whatever is the same in both takes (the microphone and its
stand, the room) stays put. A patch's way in is at least 10 frames into it, because a patch starts from a still
picture and barely moves at first.
"""
import subprocess

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

FPS, N, NV = 25, 19, 30   # a join's dissolve; a change of view's dip through dark (1.2 s)
_fl = None


def small(x):
    return cv2.GaussianBlur(cv2.resize(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (208, 276)), (5, 5), 0).astype(np.float32)


def load_small(path):
    cap, out = cv2.VideoCapture(str(path)), []
    while True:
        ok, x = cap.read()
        if not ok:
            return out
        out.append(small(x))


def landmarks(x):
    global _fl
    if _fl is None:
        _fl = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
            base_options=BaseOptions(model_asset_path="/home/nuc1/.cache/mediapipe/face_landmarker.task"), num_faces=1))
    r = _fl.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(np.clip(x, 0, 255).astype(np.uint8), cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks:
        return None
    h, w = x.shape[:2]
    return np.array([[q.x * w, q.y * h] for q in r.face_landmarks[0]], np.float32)


def gray(x):
    return cv2.cvtColor(np.clip(x, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)


def flow(p, b):
    return cv2.calcOpticalFlowFarneback(gray(p), gray(b), None, 0.5, 4, 31, 5, 7, 1.5, 0)


def face_field(p, b, F):
    """The flow, with her head (face and hair) moved by the similarity between the takes' face landmarks; what
    is the same in both takes (the microphone, the room) keeps the flow."""
    lp, lb = landmarks(p), landmarks(b)
    if lp is None or lb is None:
        return F
    M, _ = cv2.estimateAffinePartial2D(lp, lb)
    if M is None:
        return F
    H, W = p.shape[:2]
    gy, gx = np.mgrid[0:H, 0:W].astype(np.float32)
    sim = np.dstack([M[0, 0] * gx + M[0, 1] * gy + M[0, 2] - gx, M[1, 0] * gx + M[1, 1] * gy + M[1, 2] - gy])
    cx, cy = lp.mean(0)
    fw, fh = np.ptp(lp[:, 0]), np.ptp(lp[:, 1])
    head = np.zeros((H, W), np.float32)
    cv2.ellipse(head, (int(cx), int(cy - 0.1 * fh)), (int(1.05 * fw), int(1.0 * fh)), 0, 0, 360, 1.0, -1)
    head = cv2.GaussianBlur(head, (0, 0), 18)
    same = cv2.GaussianBlur((np.abs(gray(p).astype(np.float32) - gray(b).astype(np.float32)) < 10).astype(np.float32), (0, 0), 4)
    still = cv2.GaussianBlur(cv2.erode(same, np.ones((9, 9), np.uint8)), (0, 0), 3)  # wide areas that match, not single pixels
    m = (head * (1 - still))[..., None]
    return (m * sim + (1 - m) * F).astype(np.float32)


def blend(p, b, w, lined):
    F = flow(p, b)
    if lined:
        F = face_field(p, b, F)
    H, W = p.shape[:2]
    gy, gx = np.mgrid[0:H, 0:W].astype(np.float32)
    pw = cv2.remap(p, gx - w * F[..., 0], gy - w * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    bw = cv2.remap(b, gx + (1 - w) * F[..., 0], gy + (1 - w) * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return (1 - w) * pw + w * bw


def pause_in(words, lo, hi):
    """The middle of the longest stretch between sung words inside song frames lo..hi (where a change of view
    goes: a dissolve between two different poses mid-word shows her twice), or the middle of lo..hi."""
    edges = [lo / FPS] + sorted(t for w in words for t in (w["start"], w["end"]) if lo / FPS < t < hi / FPS) + [hi / FPS]
    best, mid = 0.0, (lo + hi) / 2 / FPS
    for a, b in zip(edges, edges[1:]):
        inside = any(w["start"] < b and w["end"] > a and not (w["end"] <= a or w["start"] >= b) for w in words)
        if not inside and b - a > best:
            best, mid = b - a, (a + b) / 2
    return int(round(mid * FPS)), best


def build(pieces, patches, total, audio, out_path, log=print, words=(), fixed=None):
    """pieces {name: ((start, frames), video[, view])}, patches {name: ((first frame, frames), video, (bad from, bad to))},
    all in song frames; writes out_path (the song's frames 0..total-1, with `audio`, a 1-s fade in and out) and
    returns the plan [[dissolve start, from, to, how, frames], ...]. Pieces in different views (stool, standing...)
    change view in a pause between sung words, dipping through dark (never both poses at once).
    fixed {patch name: {"in": [start, frames, how], "out": [...]}} sets a patch's joins by hand, after a look at
    them: how is "flow" or "lined", with "-eased" for a dissolve that starts and ends slowly."""
    fixed, by_hand = fixed or {}, {}
    view = {n: (p[2] if len(p) > 2 else None) for n, p in pieces.items()}
    pieces = {n: p[:2] for n, p in pieces.items()}
    src = {n: (s, v) for n, ((s, f), v) in pieces.items()}
    src.update({n: (s, v) for n, ((s, f), v, _) in patches.items()})
    span = {n: (s, s + f) for n, ((s, f), _) in pieces.items()}
    span.update({n: (s, s + f) for n, ((s, f), _, _) in patches.items()})
    sm = {n: load_small(v) for n, (s, v) in src.items()}
    at = lambda n, k: sm[n][min(k - src[n][0], len(sm[n]) - 1)]  # noqa: E731
    whole = lambda a, b: float(np.abs(a - b).mean())  # noqa: E731
    face = lambda a, b: float(np.abs(a[5:90, 70:140] - b[5:90, 70:140]).mean())  # noqa: E731
    arms = lambda a, b: float(np.abs(a[110:250, :] - b[110:250, :]).mean())  # noqa: E731

    order = sorted(pieces, key=lambda n: pieces[n][0][0])
    wanted, views = [], []  # (name, from, to, lo, hi): joins that match poses; views: [start, from, to] changes of view
    for a, b in zip(order, order[1:]):
        if view[a] != view[b]:
            mid, gap = pause_in(words, span[b][0] + 10 + NV // 2, span[a][1] - 10 - NV // 2)
            views.append([mid - NV // 2, a, b])
            log(f"view {view[a]} -> {view[b]} at {(mid - NV // 2) / FPS:.2f}-{(mid + NV // 2) / FPS:.2f} s, in a pause of {gap:.1f} s")
        else:
            wanted.append((f"{a}>{b}", a, b, span[b][0] + 10, span[a][1] - 20 - N))
    joins_ = []
    ref = []
    for _, f, t, lo, hi in wanted:
        ref += [(whole(at(f, k), at(t, k)), face(at(f, k), at(t, k)), arms(at(f, k), at(t, k))) for k in range(lo, max(lo, hi) + N)]

    def place(f, t, lo, hi, norm):
        hi = max(lo, hi)
        per = {k: (whole(at(f, k), at(t, k)) / norm[0], face(at(f, k), at(t, k)) / norm[1], arms(at(f, k), at(t, k)) / norm[2])
               for k in range(lo, hi + N)}
        score = {s: float(np.mean([sum(per[k]) for k in range(s, s + N)]) + 0.5 * max(per[k][2] for k in range(s, s + N))) for s in range(lo, hi + 1)}
        return min(score, key=score.get)

    norm = tuple(np.median([r[i] for r in ref]) for i in range(3)) if ref else (1.0, 1.0, 1.0)
    for name, f, t, lo, hi in wanted:
        joins_.append([place(f, t, lo, hi, norm), f, t])
    joins_ += views
    # Patches go inside their piece's own stretch, between the joins on either side.
    placed = []
    for name, ((k0, frames), _, (ba, bb)) in sorted(patches.items(), key=lambda x: x[1][0][0]):
        piece = max((n for n in order if span[n][0] <= k0), key=lambda n: span[n][0])
        if any(lo < k0 + frames and k0 < hi for lo, hi in placed):
            # Two patches over the same frames would be dissolved into each other (Soft As The Night, Dec 11).
            log(f"patch {name} overlaps an earlier patch of {piece}; left out")
            continue
        placed.append((k0, k0 + frames))
        # The joins on either side of the bad stretch (an earlier patch in the same piece makes joins of its own).
        before = max((s + (NV if [s, f_, t] in views else N) for s, f_, t in joins_ if t == piece and s < ba), default=0)
        after = min((s for s, f, _ in joins_ if f == piece and s > ba), default=total)
        in_lo, in_hi = max(k0 + 10, before + 1), min(ba - 25, after) - N
        out_lo, out_hi = bb + 25, min(k0 + frames - 20, after - 1) - N
        if in_hi < in_lo:
            in_hi = in_lo
        nxt = [j for j in joins_ if j[1] == piece and j[0] == after]
        if out_lo + N >= after and k0 + frames >= min(total, after + (NV if any(j in views for j in nxt) else N)):
            # The bad stretch runs on to the piece's way out (or the song's end): the patch stays on screen from
            # its way in, and the next join (if any) leaves from the patch. Stay Like That, Dec 10: the clean
            # ending (4:03 to the end) was rendered, then left out here, and the third hand stayed in to the end.
            s_in = place(piece, name, in_lo, in_hi, norm)
            for j in nxt:
                j[1] = name  # the same list as in `views`, so a change of view still dips through dark
            joins_.append([s_in, piece, name])
            log(f"patch {name} stays on from {s_in / FPS:.2f} s to {'the next join' if nxt else 'the end'}")
            continue
        if out_hi < out_lo or out_lo + N >= after or in_lo + N > out_lo:
            log(f"patch {name} doesn't fit between the joins of {piece}; left out")
            continue
        s_in = place(piece, name, in_lo, in_hi, norm)
        s_out = place(name, piece, out_lo, out_hi, norm)
        if "in" in fixed.get(name, {}):
            s_in = fixed[name]["in"][0]
            by_hand[(s_in, piece, name)] = fixed[name]["in"][1:]
        if "out" in fixed.get(name, {}):
            s_out = fixed[name]["out"][0]
            by_hand[(s_out, name, piece)] = fixed[name]["out"][1:]
        joins_ += [[s_in, piece, name], [s_out, name, piece]]
    joins_.sort()
    # Face-lined where her head sits differently in the two takes.
    full = {}

    def frame(n, k):
        """Song frame k of source n, read forward (one step back re-opens it)."""
        st = full.setdefault(n, [cv2.VideoCapture(str(src[n][1])), 0, None])
        i = k - src[n][0]
        if st[1] > i + 1:  # only forward, except the one frame just read
            st[0].set(cv2.CAP_PROP_POS_FRAMES, i)
            st[1] = i
        while st[1] <= i:
            ok, x = st[0].read()
            if ok:
                st[2] = x
            st[1] += 1
        return st[2].astype(np.float32)

    plan = []
    for s, f, t in joins_:
        if [s, f, t] in views:
            plan.append([int(s), f, t, "view", NV])
            continue
        if (s, f, t) in by_hand:
            n, how = by_hand[(s, f, t)]
            plan.append([int(s), f, t, how, int(n)])
            log(f"join {f} -> {t} at {s / FPS:.2f}-{(s + n) / FPS:.2f} s, set by hand ({how})")
            continue
        a, b = landmarks(frame(f, s + N // 2)), landmarks(frame(t, s + N // 2))
        apart = float(np.linalg.norm(a - b, axis=1).mean()) if a is not None and b is not None else 0.0
        plan.append([int(s), f, t, "lined" if apart > 10 else "flow", N])
        log(f"join {f} -> {t} at {s / FPS:.2f}-{(s + N) / FPS:.2f} s, faces {apart:.0f} px apart{' (face-lined)' if apart > 10 else ''}")
    full.clear()
    fade_out = max(0.0, total / FPS - 1.45)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "832x1104", "-r", str(FPS), "-i", "-",
                            "-i", str(audio), "-map", "0:v", "-map", "1:a", "-vf", f"fade=t=in:st=0:d=1,fade=t=out:st={fade_out:.2f}:d=1.45",
                            "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-shortest",
                            str(out_path)], stdin=subprocess.PIPE)
    cur = order[0]
    for k in range(total):
        x = None
        for s, f, t, how, n in plan:
            if s <= k < s + n:
                w = (k - s + 1) / (n + 1)
                if how == "view":
                    # A dip through dark, never both views at once: a cross-fade between two poses showed both
                    # sets of hands for half a second (the Ashtray test, piano to side-on at 12-13 s, Dec 9). The
                    # old view fades down like the lounge lights dimming, the new one comes up out of the dark.
                    x = frame(f, k) * (1 - w / 0.5) if w < 0.5 else frame(t, k) * ((w - 0.5) / 0.5)
                else:
                    if how.endswith("-eased"):
                        w = w * w * (3 - 2 * w)
                    x = blend(frame(f, k), frame(t, k), w, how.startswith("lined"))
            elif k == s + n:
                cur = t
        if x is None:
            x = frame(cur, k)
        enc.stdin.write(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close()
    assert enc.wait() == 0, "ffmpeg failed"
    return plan
