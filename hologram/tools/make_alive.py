#!/usr/bin/env python3
"""Turn a Choom's idle loop (a video of her on black, first frame = last frame) into a moving relief:
per-frame depth shaped like the still reliefs, her cut-out, and her mouth position for lip sync.

Writes portraits/<id>/alive_<clip>.mp4 per clip (three panels stacked: her color, her depth, her
cut-out) and alive.json (frame rate, size, focus, and per clip its per-frame mouth). Run with Forge
Neo's Python (Depth Anything V2 + MediaPipe), from the hologram folder, after make_alive_masks.py:
    ~/pinokio/api/forge-neo/app/venv/bin/python tools/make_alive.py aloy MAIN.mp4 [MORE.mp4 ...]
Only new or changed clips are encoded; a changed clip gets a new file name (alive_<clip>_v2.mp4), so
a page still running on the old alive.json never plays a new video with an old mouth track. After the
page has reloaded, `make_alive.py aloy --prune [--keep-file KEEP]` deletes the videos alive.json no
longer lists and, with a keep file (one clip name per line), the cut-out and depth caches of clips not
in it. `--home relaxed` names her home pose (tools/clip_roles.py); HOLOGRAM_PORTRAITS moves the
portraits folder (a test Studio's). `--drop-depth` deletes the depth cache of every clip it has built
once alive.json is written, except her main clip's (the Studio's default; see stamp()).
`make_alive.py aloy --retrack CLIPS [--jobs N]` makes the mouth tracks of her built clips again when mouth_track
has changed since (TRACK), leaving their videos alone (see retrack()).
"""
import fcntl
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
import torch
from depth_anything_v2.dinov2_layers import attention
from depth_anything_v2.dpt import DepthAnythingV2
from mediapipe.tasks.python import BaseOptions, vision

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_depth import BG_LUMA, DETAIL, WEIGHTS, shape_depth  # noqa: E402
from clip_roles import POSES, clip_role, home_pose  # noqa: E402
from make_landmarks import (CHIN, LEFT_CORNER, LOWER_INNER, LOWER_OUTER, MODEL, RIGHT_CORNER,  # noqa: E402
                            UPPER_INNER, UPPER_OUTER)

HOLOGRAM = Path(__file__).resolve().parents[1]
PORTRAITS = Path(os.environ.get("HOLOGRAM_PORTRAITS") or HOLOGRAM / "portraits")


def save_npy(path, array):
    """np.save, written whole and swapped in: a build stopped halfway never leaves a cut-short cache
    that looks newer than its clip (every later build would fail on it)."""
    part = path.with_name(path.name + ".part")
    with open(part, "wb") as f:
        np.save(f, array)
    os.replace(part, path)


def fused_attention(self, x):
    """DINOv2 attention through PyTorch's fused kernel: without xFormers, Depth Anything builds the
    full attention matrix (7000 tokens per frame here), which is several times slower."""
    B, N, C = x.shape
    qkv = self.qkv(x).reshape(B, N, 3, self.num_heads, C // self.num_heads).permute(2, 0, 3, 1, 4)
    x = torch.nn.functional.scaled_dot_product_attention(qkv[0], qkv[1], qkv[2]).transpose(1, 2).reshape(B, N, C)
    return self.proj_drop(self.proj(x))


attention.Attention.forward = fused_attention


def circular_smooth(stack, weights=(0.25, 0.5, 0.25)):
    """Smooth along time with wrap-around, so the loop stays seamless. Adds shifted slices in place
    (np.roll copied the whole clip for every tap: 3 s each, over two minutes a clip)."""
    half = len(weights) // 2
    out = weights[half] * stack
    for k, w in enumerate(weights):
        shift = k - half  # out[t] += w * stack[t - shift], wrapping around
        if shift > 0:
            out[shift:] += w * stack[:-shift]
            out[:shift] += w * stack[-shift:]
        elif shift < 0:
            out[:shift] += w * stack[-shift:]
            out[shift:] += w * stack[:-shift]
    return out


def extend_edges(d, person):
    """Carry her edge depth outward into the empty glass, so her silhouette is no depth cliff for
    the mesh to stretch across; the cut-out panel trims her outline instead."""
    _, labels = cv2.distanceTransformWithLabels((~person).astype(np.uint8), cv2.DIST_L2, 5,
                                                labelType=cv2.DIST_LABEL_PIXEL)
    ys, xs = np.nonzero(person)
    lut = np.zeros(labels.max() + 1, np.float32)
    lut[labels[ys, xs]] = d[ys, xs]
    out = np.where(person, d, lut[labels])
    return np.where(person, d, cv2.GaussianBlur(out, (0, 0), 6)).astype(np.float32)


def drop_rim(d, person, jump=0.2, reach=6):
    """Remove thin fringes of far-back pixels hugging a nearer edge (rim glow, stray background):
    left in, the mesh would stretch from the edge down to them."""
    k = np.ones((2 * reach + 1, 2 * reach + 1), np.uint8)
    near_edge = cv2.dilate((~person).astype(np.uint8), k) > 0
    local_near = cv2.dilate(np.where(person, d, 0).astype(np.float32), k)
    return person & ~(near_edge & (local_near - d > jump))


def person_from_luma(bgr):
    """She's the one lit thing on black: threshold, keep the biggest piece, fill holes."""
    luma = cv2.GaussianBlur(bgr.max(axis=2).astype(np.float32) / 255.0, (0, 0), 2.0)
    lit = cv2.morphologyEx((luma > BG_LUMA).astype(np.uint8), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(lit, connectivity=8)
    if count <= 1:
        return lit.astype(np.float32)
    person = (labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
    filled = person.copy()
    h, w = person.shape
    cv2.floodFill(filled, np.zeros((h + 2, w + 2), np.uint8), (0, 0), 1)
    return (person | (1 - filled)).astype(np.float32)


def read_clip(src):
    """Frames of one clip, cropped to the panel's 3:4."""
    cap = cv2.VideoCapture(str(src))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    h, w = frames[0].shape[:2]
    cw = min(w, int(round(h * 0.75 / 2)) * 2)
    x0 = (w - cw) // 2
    return fps, [f[:, x0:x0 + cw] for f in frames]


def mouth_at(landmarker, bgr, box=None):
    """Her mouth in one frame (texture UV, v up, and texture pixels), or None if no face is found. box:
    (x0, y0, size) of a square to look in, for a face too small to find in the whole frame."""
    h, w = bgr.shape[:2]
    x0, y0, cw, ch = (box[0], box[1], box[2], box[2]) if box else (0, 0, w, h)
    found = landmarker.detect(mp.Image(image_format=mp.ImageFormat.SRGB,
                                       data=np.ascontiguousarray(cv2.cvtColor(bgr[y0:y0 + ch, x0:x0 + cw], cv2.COLOR_BGR2RGB)))).face_landmarks
    if not found:
        return None
    lm = found[0]
    px = lambda k: (x0 + lm[k].x * cw, y0 + lm[k].y * ch)
    (lx, ly), (rx, ry) = px(LEFT_CORNER), px(RIGHT_CORNER)
    (ux, uy), (dx, dy) = px(UPPER_INNER), px(LOWER_INNER)
    cx, cy = (ux + dx) / 2, (uy + dy) / 2
    return [cx / w, 1 - cy / h, math.dist((lx, ly), (rx, ry)) / 2,
            math.dist(px(UPPER_OUTER), px(LOWER_OUTER)) / 2, math.dist((cx, cy), px(CHIN)),
            -math.atan2(ry - ly, rx - lx),
            math.dist((ux, uy), (dx, dy)) / 2,   # half the gap her lips already have
            cy - (ly + ry) / 2]                  # how far her mouth corners curve up (a smile)


def face_box(landmarker, bgr):
    """A square around her face where the landmarker finds it, for a wide shot whose face it misses in
    the whole frame (Genesis by her campfire): squares half the frame wide, over its top two thirds,
    and once one finds her, the square centred on her face. The first square it's found in can cut it
    off at an edge (her palms-down campfire loop: the top-left square, 37 of 124 frames; centred, 124)."""
    h, w = bgr.shape[:2]
    size = w // 2
    for y0 in range(0, int(h * 0.67) - size // 2, size // 4):
        for x0 in range(0, w - size + 1, size // 4):
            m = mouth_at(landmarker, bgr, (x0, y0, size))
            if m:
                return face_square([m], bgr)
    return None


def face_square(mouths, bgr):
    """A square half the frame wide around her face, from the first frame it was found in."""
    m = next((m for m in mouths if m is not None), None)
    if m is None:
        return None
    h, w = bgr.shape[:2]
    size = w // 2
    cx, cy = m[0] * w, (1 - m[1]) * h
    return int(min(max(cx - size / 2, 0), w - size)), int(min(max(cy - size * 0.55, 0), h - size)), size


TRACK = 6  # bump when mouth_track changes; `make_alive.py <id> --retrack CLIPS` brings built clips up to it


def near_median(mouths, i, reach=4):
    """The median mouth of the frames about frame i (not i itself), or None with fewer than three."""
    n = len(mouths)
    near = [mouths[j % n] for j in range(i - reach, i + reach + 1) if j != i and mouths[j % n] is not None]
    return np.median(np.array(near), axis=0) if len(near) >= 3 else None


def size_ratio(m, ref):
    """How big mouth m is next to ref: by the mouth's width or by mouth to chin, whichever is nearer.
    Turning her head narrows her mouth but keeps mouth to chin (Genesis turning to profile in
    shoulderlook: width 75 to 36, chin 114 to 102); looking down shortens mouth to chin but keeps the
    width. A face fitted wrong is small both ways (her cheek misfits under the motes: width 20, chin 25)."""
    a, b = m[2] / ref[2], m[4] / ref[4]
    return a if abs(math.log(a)) <= abs(math.log(b)) else b


def reach_px(m):
    """How far her mouth can be from where it was and still be the same mouth: 40 % of its width, or of
    mouth to chin when that's longer (in profile her mouth is narrow, but no nearer her nose)."""
    return 0.4 * max(m[2], 0.6 * m[4])


def steady_runs(mouths, w, h):
    """For every frame, how many frames in a row (it among them) this look found her mouth moving
    smoothly: each a little from the one before in place and size."""
    n, runs, i = len(mouths), [0] * len(mouths), 0
    while i < n:
        if mouths[i] is None:
            i += 1
            continue
        j = i
        while (j + 1 < n and mouths[j + 1] is not None
               and math.hypot((mouths[j + 1][0] - mouths[j][0]) * w, (mouths[j + 1][1] - mouths[j][1]) * h) < reach_px(mouths[j])
               and 0.8 < size_ratio(mouths[j + 1], mouths[j]) < 1.25):
            j += 1
        runs[i:j + 1] = [j - i + 1] * (j - i + 1)
        i = j + 1
    return runs


def heading(mouths, i, side):
    """Where the frames on one side of frame i (side -1 before, 1 after) that found her mouth put it at
    frame i: carried on the way the nearest five were moving, when they're close together, else where
    the nearest one has it. Only the place (u, v)."""
    n, ks, j = len(mouths), [], i
    while len(ks) < 5 and abs(j - i) < n // 2:
        j += side
        if mouths[j % n] is not None:
            ks.append(j)
    if not ks:
        return None
    if len(ks) < 3 or abs(ks[-1] - ks[0]) > 3 * len(ks):
        return mouths[ks[0] % n][:2]
    fit = np.polyfit(np.array(ks, float), np.array([mouths[k % n][:2] for k in ks], np.float64), 1)
    return (fit[0] * i + fit[1]).tolist()


def mouth_track(landmarker, frames, required=True):
    """Her mouth on every frame (texture UV, v up, and texture pixels), gaps filled and lightly smoothed.

    Every frame is looked at twice: whole, and in a square half the frame wide around where the whole
    frames about it put her face. Where the two agree, that's her mouth (the square's answer: her face
    is bigger there). Where they don't, each look gets it wrong in its own way: in the whole frame, Eve's
    bare chest passed for a face (her chosenbare clips, Nov 15 2026: a mouth on her chest in picturedown,
    and in her talk clips a face fitted too high and too small for a frame or two, so her lips opened
    beside her nose while she spoke), and so did Aloy's in her pyjamas; in the square, Genesis's face
    under her motes with her eyes closed was fitted far too small, on her cheek (fallasleep, fadein2).
    Either way the wrong mouth is the wrong size, so the one kept is the one nearer the size her mouth
    has on the frames about it where the two agree (and nearer where it is on them), and a mouth far off
    that size counts as missed, unless only one look found her and found her steadily for a while: her
    face really grew or shrank (leaning in to the camera, a cut to full length). Size is the mouth's
    width or mouth to chin, whichever matches better (size_ratio), so a head turned to profile keeps
    its size. Then a frame whose
    mouth still lands away from the frames about it (by 40 % of her mouth's width, or a quarter bigger or
    smaller) counts as missed, unless both looks found it in the same place: that's her moving fast, as
    she turns her head (Eve's pose_turn, where calling those frames strays put her lips on her chin).
    A lone find among frames that found no face is judged by where her face was heading (heading).
    TRACK 4 judged size by width alone and against the agreeing frames only, and lost Eve's lean-in
    close-ups (idle_study, idle_skeptical), Aloy's cut in relaxed_sideways and Genesis's profiles
    (daydenim-idle_shoulderlook, daydenim-picturelook); TRACK 5 judged a lone find by the median of the
    12 frames each side and lost Genesis's head moving while unfound (cold-windy_gust, circleside_laugh,
    eveningstargazeblanket-patio_glance): check those when changing this.
    A few missed frames in a row are filled in between the frames either side; a longer stretch (her
    face turned away) keeps the nearest frame's mouth, as a line drawn across a head turn goes astray.

    Not required (a wide shot at a place or a seat, her face small): if no whole frame finds her, the
    first frame is searched square by square (face_box); no face either way means no lip sync. Genesis
    turned three-quarters in the firelight at her campfire seat was found in 11 of 124 whole frames, and
    in all 124 in a square around her face."""
    n = len(frames)
    h, w = frames[0].shape[:2]
    whole = [mouth_at(landmarker, bgr) for bgr in frames]
    found = [m for m in whole if m is not None]
    seed = np.median(np.array(found), axis=0).tolist() if found else None  # a stray or two can't move it
    if seed is None:
        box = face_box(landmarker, frames[0])
        seed = mouth_at(landmarker, frames[0], box) if box else None
    if seed is None:
        if not required:
            return np.zeros((0, 8)), 0
        raise SystemExit("no face found in any frame")
    apart = lambda a, b: math.hypot((a[0] - b[0]) * w, (a[1] - b[1]) * h)
    boxes, sure, last = [], [], seed
    for i, bgr in enumerate(frames):
        guide = near_median(whole, i)
        guide = last if guide is None else guide.tolist()
        boxed = mouth_at(landmarker, bgr, face_square([guide], bgr))
        boxes.append(boxed)
        sure.append(boxed is not None and whole[i] is not None and apart(boxed, whole[i]) < 0.25 * boxed[2])
        last = boxed or whole[i] or last
    runs = {"whole": steady_runs(whole, w, h), "box": steady_runs(boxes, w, h)}
    agreed = [boxes[i] for i in range(n) if sure[i]]
    clip_ref = np.median(np.array(agreed), axis=0) if agreed else None
    mouths = []
    for i in range(n):
        if sure[i]:
            mouths.append(boxes[i])
            continue
        near = [boxes[j % n] for j in range(i - 12, i + 13) if sure[j % n]]
        ref = np.median(np.array(near), axis=0) if near else clip_ref  # her mouth about now
        at = np.median(np.array(near[len(near) // 3:2 * len(near) // 3 + 1]), axis=0) if near else None
        looks = [(m, k) for m, k in ((whole[i], "whole"), (boxes[i], "box")) if m is not None]
        if not looks:
            mouths.append(None)
        elif ref is None:
            mouths.append(whole[i] or boxes[i])  # they never agree in this clip: the whole frame first, as before
        else:
            unit = max(ref[2], 0.6 * ref[4])
            score = lambda mk: abs(math.log(size_ratio(mk[0], ref))) + (apart(mk[0], at) / unit if at is not None else 0)
            m, k = min(looks, key=score)
            r = size_ratio(m, ref)
            # A mouth far off her size isn't hers (Genesis looking down at the frame's edge in
            # evening-picturedown: the square found one a sixth of her size), unless it was the only look
            # and that look found it steadily for five frames or more: her face really grew or shrank.
            # Eve leaning in to the camera in idle_study (3.5 times the width), Genesis in
            # chosenunder-idle_eyebrow, Aloy's relaxed_sideways cutting to full length (0.45).
            mouths.append(m if 0.6 < r < 1.6 or (len(looks) == 1 and runs[k][i] >= 5 and 0.25 < r < 4) else None)
    # Strays: judged against the frames as they were, so one stray can't hide the one beside it. Where
    # fewer than three of the 4 frames each side have her mouth, a lone find among frames that found no
    # face: its size against the 8 or the 12 each side, and its place against where the frames before and
    # after were heading (her face moves on while nothing finds it: Genesis bowing her head as she laughs
    # in cold-windy_gust, 85 px down in 11 frames; a misfit on her cheek as she turns to profile in
    # daydenim-idle_shoulderlook is off both ways).
    judged = list(mouths)
    for i, m in enumerate(judged):
        if m is None or sure[i]:
            continue
        reach, ref = next(((k, r) for k, r in ((k, near_median(judged, i, k)) for k in (4, 8, 12)) if r is not None),
                          (0, None))
        if ref is None:
            continue
        if reach == 4:
            off = apart(m, ref) > reach_px(ref)
        else:
            heads = [p for p in (heading(judged, i, side) for side in (-1, 1)) if p is not None]
            off = min((apart(m, p) for p in heads), default=0) > 0.6 * max(ref[2], 0.6 * ref[4])
        if off or not 0.8 < size_ratio(m, ref) < 1.25:
            mouths[i] = None
    known = [i for i, m in enumerate(mouths) if m is not None]
    if not known:
        if not required:
            return np.zeros((0, 8)), 0
        raise SystemExit("no face found in any frame")
    filled = list(mouths)
    for i in range(n):  # around the loop: in between the frames either side, or the nearest of them
        if mouths[i] is None:
            before = max((k for k in known if k < i), default=known[-1] - n)
            after = min((k for k in known if k > i), default=known[0] + n)
            if after - before <= 5:
                t = (i - before) / (after - before)
                filled[i] = [(1 - t) * a + t * b for a, b in zip(mouths[before % n], mouths[after % n])]
            else:
                filled[i] = mouths[(before if i - before <= after - i else after) % n]
    mouths = filled
    smooth = circular_smooth(np.array(mouths, np.float64), (0.25, 0.5, 0.25))  # light: it must keep up
    return smooth, len(known)


BUILD = 3  # bump when the depth shaping or the video layout changes: every clip is then rebuilt


def particles(src):
    """Whether a clip is about her particles flying free (kept by brightness, not just her outline)."""
    return bool(re.search(r"motes|windy|sparkle", Path(src).stem))


def wide(pose):
    """Framed wider than her waist-up pictures: her full body, a place (sitting by her campfire), or
    the empty glass she walks off into."""
    return pose.split("@")[0] not in ("main", "relaxed", "asleep")


def at_place(start, end):
    """A clip at one of her places or on the way there (to_campfire): everything lit is kept, the fire
    she sits by too, which isn't her outline."""
    return any(pose.split("@")[0] not in POSES for pose in (start, end))


def steady_background(frames, depth, who, moving=22, reach=13, soft=5.0, near=90, walk=False):
    """A place that fills the whole glass (Aloy's porch, 2026-12-15; a look with fullFrame in her Studio project,
    listed as "steady" in prefs.json): everything that isn't her comes from the clip's first frame, colour and
    depth alike, so the porch, the house and the mountains can't float. The video model lets the whole view
    drift a few pixels and back (4 px in her first loop), and Depth Anything's depth shimmers a little from
    frame to frame; on a hologram the two together look like the scene swimming (Donny saw it on the porch
    loop, and on Genesis's sunset). Every clip of a look starts on the same picture, so all its clips share one
    background and a change of clip can't jump either.
    First every frame is set back onto the first one (the drift measured on the background: points followed
    from the first frame, a shift with a little zoom and turn), so she doesn't slide over a still porch.
    Her = her cut-out, grown a little, plus anything near her that moves against the first frame (a blanket she
    lifts, a cut-out that missed her arm for a frame: frozen, that would be a hole in her). Far from her nothing
    counts as moving: without that limit the drift alone kept every edge in the picture "moving" and nothing
    was held (the first try). Where she is in the first frame, the background behind her comes from the frames
    in which she has moved away, if any.
    walk: a walk from one spot of the place to another (the chair to the post). What she changes on her way
    has to stay changed: the mug she sets down on the boards, the blanket she leaves on the chair. So a spot
    she has been at stays live from her first moment there to her last, and after that it shows the clip's last
    frame instead of its first. Everywhere else the background and the light go over from the first frame's
    to the last frame's as she walks, so the walk ends on the picture the next loop starts on (held to the
    first frame all the way, the shadows and the sky jumped at that cut). The camera follows a walk more than
    it drifts in a loop, so more of a shift is set back.
    frames: list of bgr uint8, changed in place; depth: float32 stack, changed in place; who: bool stack."""
    h, w = frames[0].shape[:2]
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * reach + 1, 2 * reach + 1))
    around = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * near + 1, 2 * near + 1))
    gray0 = cv2.cvtColor(frames[0], cv2.COLOR_BGR2GRAY)
    away = (cv2.dilate(who.any(axis=0).astype(np.uint8), around) == 0).astype(np.uint8) * 255  # never near her
    pts = cv2.goodFeaturesToTrack(gray0, 800, 0.01, 12, mask=away)
    who = who.copy()
    set_back = None  # how the last frame was set back onto the first
    for i in range(1, len(frames)):
        if pts is None or len(pts) < 40:
            break
        to, ok, _ = cv2.calcOpticalFlowPyrLK(gray0, cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY), pts, None)
        good = ok.ravel() == 1
        if good.sum() < 40:
            continue
        m, inl = cv2.estimateAffinePartial2D(to[good], pts[good], method=cv2.RANSAC, ransacReprojThreshold=1.5)
        if m is None or inl.sum() < 30 or abs(np.hypot(m[0, 0], m[1, 0]) - 1) > 0.03 or np.abs(m[:, 2]).max() > (0.08 if walk else 0.05) * w:
            continue  # not a drift (a cut, or too little to go by): this frame stays as rendered
        frames[i] = cv2.warpAffine(frames[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        depth[i] = cv2.warpAffine(depth[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        who[i] = cv2.warpAffine(who[i].astype(np.uint8), m, (w, h), flags=cv2.INTER_NEAREST) > 0
        if i == len(frames) - 1:
            set_back = m
    first = frames[0].astype(np.float32)
    # The light evened out to the first frame's. The video model lets a lamp flare and the whole view brighten
    # for a second; with the background held, that showed only in the patch kept around her, like a second
    # porch light switched on behind her (Donny, the night steps, 2026-12-15), and it made the ground by her
    # feet count as moving. Measured on the background only, broad and smooth, so nothing she does changes it.
    sw, sh = max(w // 4, 8), max(h // 4, 8)
    across = np.linspace(0.0, 1.0, len(frames))
    across = across * across * (3 - 2 * across)  # how far a walk has come, eased at both ends
    gains = []
    small0 = cv2.resize(first, (sw, sh), interpolation=cv2.INTER_AREA)
    for i in range(1, len(frames)):
        bg = cv2.resize((cv2.dilate(who[i].astype(np.uint8), kernel) == 0).astype(np.float32), (sw, sh),
                        interpolation=cv2.INTER_AREA)
        cur = cv2.resize(frames[i].astype(np.float32), (sw, sh), interpolation=cv2.INTER_AREA)
        wgt = cv2.GaussianBlur(bg, (0, 0), 14)
        a = cv2.GaussianBlur(small0 * bg[..., None], (0, 0), 14)
        b = cv2.GaussianBlur(cur * bg[..., None], (0, 0), 14)
        whole = (small0 * bg[..., None]).sum(axis=(0, 1)) / np.maximum((cur * bg[..., None]).sum(axis=(0, 1)), 1.0)
        gain = np.where(wgt[..., None] > 0.05, (a + 2.0) / (b + 2.0), whole[None, None, :])
        gains.append(np.clip(gain, 0.6, 1.6).astype(np.float32))
    for i in range(1, len(frames)):
        gain = gains[i - 1]
        if walk:  # a walk ends in its own last frame's light, so it meets the loop that follows it
            gain = gain / gains[-1] ** across[i]
        gain = cv2.resize(gain, (w, h), interpolation=cv2.INTER_LINEAR)
        # ... but never on her: it is measured on the background, and at night that is near black, so it put
        # a pale wash over her face whenever the dark behind her shifted (Donny: "pasty white", 2026-12-16).
        # She keeps the colours she was rendered with; the porch in the patch around her is evened out.
        her = cv2.GaussianBlur(cv2.dilate(who[i].astype(np.uint8), np.ones((5, 5), np.uint8)).astype(np.float32), (0, 0), 3)[..., None]
        gain = gain * (1 - her) + her
        frames[i] = np.clip(np.round(frames[i].astype(np.float32) * gain), 0, 255).astype(np.uint8)
    # "Moves against the first frame" allows for a shift of two pixels: a board edge, a rail or a bench slat
    # that lands a pixel aside differs from the first frame as much as a real change does, so the boards and
    # the rail around her kept switching between live and held, and with them their depth. Donny saw it as a
    # jiggle centred on her whenever she lifted her mug, pointed or took the binoculars (2026-12-16).
    tol = np.ones((5, 5), np.uint8)
    top, bottom = cv2.dilate(frames[0], tol).astype(np.float32), cv2.erode(frames[0], tol).astype(np.float32)
    # Her depth is kept much closer to her outline than her colour is: the depth map is soft at her edge, so
    # a wide live rim carried a band of the sky or the rail forward with her arm as it moved, a jiggle
    # around the arm (Donny, the point at the rail and the binoculars at night, 2026-12-16).
    rim = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    live, tight = [], []
    for i, f in enumerate(frames):
        f32 = f.astype(np.float32)
        gone = cv2.GaussianBlur(np.maximum(f32 - top, bottom - f32).clip(0).max(axis=2), (0, 0), 3) > moving
        gone &= cv2.dilate(who[i].astype(np.uint8), around) > 0
        live.append(cv2.dilate((who[i] | gone).astype(np.uint8), kernel) > 0)
        tight.append(cv2.dilate((who[i] | gone).astype(np.uint8), rim) > 0)
    live = np.stack(live)
    back, back_d = first.copy(), depth[0].copy()
    hidden = live[0]
    if hidden.any():  # behind her in the first frame: the mean of the frames that show it
        shown = ~live[:, hidden]
        n = shown.sum(axis=0)
        seen = n > 0
        col = np.stack([f[hidden] for f in frames]).astype(np.float32)
        fill = (col * shown[..., None]).sum(axis=0) / np.maximum(n, 1)[:, None]
        fill_d = (depth[:, hidden] * shown).sum(axis=0) / np.maximum(n, 1)
        idx = np.argwhere(hidden)
        back[idx[seen, 0], idx[seen, 1]] = fill[seen]
        back_d[idx[seen, 0], idx[seen, 1]] = fill_d[seen]
    after = None
    if walk:
        n = len(frames)
        ever = live.any(axis=0)
        t0 = live.argmax(axis=0)
        t1 = n - 1 - live[::-1].argmax(axis=0)
        end, end_d = frames[-1].astype(np.float32), depth[-1].copy()
        relit = cv2.resize(gains[-1], (w, h), interpolation=cv2.INTER_LINEAR)  # first frame's light over the last's
        for i in range(n):
            live[i] = ever & (t0 <= i) & (i <= t1)
        after = t1  # past a spot's last live frame, the last frame's picture of it
    for i in range(len(frames)):
        a = cv2.GaussianBlur(live[i].astype(np.float32), (0, 0), soft)
        base, base_d = back, back_d
        if after is not None:
            late = cv2.GaussianBlur(np.where(ever, after < i, across[i]).astype(np.float32), (0, 0), soft)
            base = back / relit ** across[i] * (1 - late[..., None]) + end * late[..., None]
            base_d = back_d * (1 - late) + end_d * late
        frames[i] = np.clip(np.round(frames[i] * a[..., None] + base * (1 - a[..., None])), 0, 255).astype(np.uint8)
        ad = a if walk else cv2.GaussianBlur((tight[i] & live[i]).astype(np.float32), (0, 0), 2.0)
        depth[i] = depth[i] * ad + base_d * (1 - ad)
    if walk and set_back is not None:
        # ... and the view goes over to where the last frame was rendered, by the same easing: the few pixels
        # the last frame was set back by would otherwise be a small jump of the whole porch at the cut
        home = cv2.invertAffineTransform(set_back) - np.float32([[1, 0, 0], [0, 1, 0]])
        for i in range(1, len(frames)):
            m = (np.float32([[1, 0, 0], [0, 1, 0]]) + home * across[i]).astype(np.float32)
            frames[i] = cv2.warpAffine(frames[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            depth[i] = cv2.warpAffine(depth[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


def limb_floor(d, solid, margin=0.08):
    """Her arms and hands no farther back than her body beside them. Depth Anything puts an arm held out to
    the side, or a hand at her hip, almost as far back as the sky behind it (the point at the rail in the snow,
    Dec 18: Donny saw her hand and part of her waist "removed for part of it" as the glass drew them back
    there). Her body (what is left of her after an opening wide enough to take off her arms), row by row,
    sets the floor; a hand reaching toward the camera is nearer and stays as it is."""
    core = cv2.morphologyEx(solid.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (61, 61))) > 0
    if core.sum() < 2000:
        return d
    known = np.where(core.any(axis=1))[0]
    row = np.array([np.median(d[y][core[y]]) for y in known], np.float32)
    row = np.interp(np.arange(d.shape[0]), known, row)  # rows above or below her body: the nearest body row
    k = np.exp(-0.5 * (np.arange(-30, 31) / 10.0) ** 2); k /= k.sum()
    floor = np.convolve(np.pad(row, 30, mode="edge"), k, mode="valid")[:, None] - margin
    return np.where(solid, np.maximum(d, floor), d).astype(d.dtype)


def layered_background(frames, depth, alpha, plate, plate_depth, keyed=None, walk=False):
    """Aloy over her place in two layers (2026-12-17). The steady background above guessed, frame by frame,
    which pixels were her and which were the porch, and patched what it guessed wrong; Donny still saw the
    bench and the boards jiggle as she sipped, the shadow of where she had sat on the sky, a void where her
    head had been ("patches on patches"). Here nothing of the place comes from the video at all:
    plate: the spot picture with her erased (Klein), lined up with the clip's first frame, one per look;
    plate_depth: its depth (Depth Anything, once) on the clip's depth scale;
    alpha: her, and what she has in her hands, in every frame (MatAnyone; things she handles followed by SAM).
    The video model's few pixels of drift are set back first (as in steady_background), so she doesn't slide
    over the still porch; then colour and depth are hers over the plate's. Her colours stay as rendered.
    frames: list of bgr uint8, depth: float32 stack (0-1), both changed in place; alpha: uint8 stack;
    keyed: uint8 stack or None, the part of alpha that isn't her (the binoculars' strap up to its hook);
    walk: a walk from one spot to another, filmed from one still camera (Dec 18): her light is held to a line
    from her first frame's to her last frame's, since she walks into or out of the lantern's light and her last
    frame has to meet the next spot's first."""
    h, w = frames[0].shape[:2]
    alpha = alpha.copy()
    keyed = keyed.copy() if keyed is not None else None
    gray0 = cv2.cvtColor(frames[0], cv2.COLOR_BGR2GRAY)
    around = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (181, 181))
    away = (cv2.dilate((alpha.max(axis=0) > 20).astype(np.uint8), around) == 0).astype(np.uint8) * 255
    pts = cv2.goodFeaturesToTrack(gray0, 800, 0.01, 12, mask=away)
    for i in range(1, len(frames)):
        if pts is None or len(pts) < 40:
            break
        to, ok, _ = cv2.calcOpticalFlowPyrLK(gray0, cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY), pts, None)
        good = ok.ravel() == 1
        if good.sum() < 40:
            continue
        m, inl = cv2.estimateAffinePartial2D(to[good], pts[good], method=cv2.RANSAC, ransacReprojThreshold=1.5)
        # Zoom up to 8% (3% until Dec 18): the render pushed in 4.5% as she pointed at the rail in the snow,
        # those frames weren't set back at all, and she slid over the still porch (Donny: "floats across the
        # deck"). The fit there was clean (700 of 750 points within 1.5 px).
        if m is None or inl.sum() < 30 or abs(np.hypot(m[0, 0], m[1, 0]) - 1) > 0.08 or np.abs(m[:, 2]).max() > 0.08 * w:
            continue
        frames[i] = cv2.warpAffine(frames[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        depth[i] = cv2.warpAffine(depth[i], m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        alpha[i] = cv2.warpAffine(alpha[i], m, (w, h), flags=cv2.INTER_LINEAR)
        if keyed is not None:
            keyed[i] = cv2.warpAffine(keyed[i], m, (w, h), flags=cv2.INTER_LINEAR)
    plate = plate.astype(np.float32)
    # Her light held to her first frame's. The video model lets the light on her swell and fade (her whole body
    # 15% brighter mid-clip in the night bench takes, 2026-12-17: Donny saw her face whiten "at times"). Measured
    # on her body below the head (a turned head or a raised mug changes the head's own brightness), smoothed
    # over time so it can't flicker, and kept within 15%; it only touches her.
    lum = []
    for i in range(len(frames)):
        solid = alpha[i] > 230
        rows = np.where(solid.any(axis=1))[0]
        if len(rows) < 20:
            lum.append(np.nan); continue
        body = solid.copy()
        body[:rows[0] + int(0.12 * (rows[-1] - rows[0]))] = False
        lum.append(float(cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY)[body].mean()) if body.any() else np.nan)
    lum = np.array(lum)
    if np.isfinite(lum[0]) and np.isfinite(lum).sum() > len(lum) // 2:
        lum = np.where(np.isfinite(lum), lum, np.nanmedian(lum))
        target = np.linspace(lum[0], lum[-1], len(lum)) if walk else lum[0]
        gain = np.clip(target / np.maximum(lum, 1.0), 0.85, 1.15)
        k = np.exp(-0.5 * (np.arange(-9, 10) / 3.0) ** 2); k /= k.sum()
        gain = np.convolve(np.pad(gain, 9, mode="edge"), k, mode="valid")
    else:
        gain = np.ones(len(frames))
    for i in range(len(frames)):
        a = alpha[i].astype(np.float32)[..., None] / 255.0
        frames[i] = np.clip(np.round(frames[i].astype(np.float32) * gain[i] * a + plate * (1 - a)), 0, 255).astype(np.uint8)
        # her depth only where she is solid: the soft rim of her matte takes the plate's (no band of her
        # depth pulled out into the sky around her)
        ad = cv2.GaussianBlur(np.clip((a[..., 0] - 0.35) / 0.4, 0, 1), (0, 0), 1.0)
        solid = alpha[i] > 127
        if keyed is not None:
            solid &= keyed[i] <= 20
        depth[i] = limb_floor(depth[i], solid)
        depth[i] = depth[i] * ad + plate_depth * (1 - ad)
    return alpha  # set back with the frames


def joined(src):
    """Whether a clip is in an outfit (its name has an outfit prefix: evening-relaxed)."""
    return "-" in Path(src).stem.split("_", 1)[-1]


def unpack(packed, i, w):
    """Frame i of a clip's cut-out, kept bit-packed (an eighth of the memory)."""
    return np.unpackbits(packed[i], axis=1, count=w).astype(bool)


def prune(cid, keep_file=None):
    """make_alive.py <id> --prune [--keep-file KEEP]: delete her clip videos alive.json no longer lists
    (run after the page has reloaded, so it never asks for a file that's gone). With a keep file (the
    clips she still has, one name per line), also the cut-out and depth caches of clips not in it or
    on the glass; without one, caches stay."""
    folder = PORTRAITS / cid
    clips = json.loads((folder / "alive.json").read_text())["clips"]
    keep = {c["file"] for c in clips}
    freed = 0
    for f in folder.glob("alive_*.mp4"):
        if f.name not in keep:
            freed += f.stat().st_size
            f.unlink()
            print("removed", f.name)
    if keep_file:
        mine = {l.strip() for l in Path(keep_file).read_text().splitlines() if l.strip()}
        mine |= {Path(c["source"]).stem for c in clips}
        for pattern, prefix in (("alive_masks_*.npz", "alive_masks_"), ("alive_depth_*.npy", "alive_depth_")):
            for f in folder.glob(pattern):
                if f.stem.removeprefix(prefix) not in mine:
                    freed += f.stat().st_size
                    f.unlink()
                    print("removed cache", f.name)
        for f in folder.glob("*.part"):  # left by a build that was stopped
            f.unlink()
    print(f"prune {cid}: {freed / 1e9:.1f} GB freed")


def write_meta(meta_file, update):
    """alive.json read as it is now, changed by update(meta) and swapped in, all under a lock: a build
    and a re-track can both be writing it."""
    with open(meta_file.with_name(meta_file.name + ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        meta = update(json.loads(meta_file.read_text()) if meta_file.exists() else {})
        part = meta_file.with_suffix(".part")
        part.write_text(json.dumps(meta))
        part.replace(meta_file)
    return meta


_retracker = {}  # the landmarker of this process (each worker of a --jobs re-track makes its own)


def retrack_clip(c, clips_dir):
    """One clip of a re-track: ("left", why) when its video changed since it was built, ("none", why)
    when no face was found, or ("done", track, how far it moved in px, what to print)."""
    src = Path(clips_dir) / c["source"]
    stamp = (c.get("built") or [None] * 5)[4]
    if not src.exists() or not isinstance(stamp, list) or round(src.stat().st_mtime) != stamp[0]:
        return "left", "its video changed since it was built (or is gone); left for its next build"
    fps, frames = read_clip(src)
    if len(frames) != c["frames"]:
        return "left", f"{len(frames)} frames, built with {c['frames']}; left for its next build"
    if "landmarker" not in _retracker:
        _retracker["landmarker"] = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL)), num_faces=1))
    h, w = frames[0].shape[:2]
    mouths, found = mouth_track(_retracker["landmarker"], frames, required=not at_place(c["from"], c["to"]))
    del frames
    if not len(mouths):
        return "none", "no face found; its track stays as it was"
    old = np.asarray(c["mouth"], np.float64)
    shift = float(np.max(np.hypot((mouths[:, 0] - old[:, 0]) * w, (mouths[:, 1] - old[:, 1]) * h)))
    return ("done", [[round(v, 5) for v in m] for m in mouths.tolist()], shift,
            f"face found in {found}/{c['frames']} frames, moved up to {shift:.0f} px")


def retrack(cid, clips_dir, jobs=1):
    """make_alive.py <id> --retrack CLIPS [--jobs N]: her built clips' mouth tracks made again with this
    mouth_track, for clips tracked by an older one (TRACK); their videos stay as they are. CLIPS is the
    folder of the clips they were built from (the Studio's clips folder). A clip whose video has changed
    since it was built is left for its next build, which tracks it anyway. Saved into alive.json every
    25 clips and at the end, merged into the file as it is then (a build that finished meanwhile keeps
    its clips, and keeps these tracks: see main), so a stopped run just carries on when run again. The
    glass uses the new tracks once it reloads. --jobs N tracks N clips at a time (each takes about
    3 s of one core and up to 1 GB while it runs; all of Genesis's 1,300 clips took 76 min on one)."""
    folder = PORTRAITS / cid
    meta_file = folder / "alive.json"
    clips = json.loads(meta_file.read_text())["clips"]
    todo = [c for c in clips if c.get("mouth") and c.get("track", 1) < TRACK]
    print(f"re-tracking {len(todo)} of {len(clips)} clips" + (f", {jobs} at a time" if jobs > 1 else ""), flush=True)
    done, moved, left = {}, [], []

    def save():
        def update(meta):
            for c in meta.get("clips", []):
                if c["file"] in done:
                    c["mouth"], c["track"] = done[c["file"]], TRACK
            return meta
        write_meta(meta_file, update)

    def results():
        if jobs <= 1:
            yield from (retrack_clip(c, clips_dir) for c in todo)
            return
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(jobs) as pool:  # forked workers, each with its own landmarker
            yield from pool.map(retrack_clip, todo, [clips_dir] * len(todo))

    for k, (c, res) in enumerate(zip(todo, results()), 1):
        if res[0] == "left":
            left.append(c["source"])
        elif res[0] == "done":
            done[c["file"]] = res[1]
            if res[2] > 0.25 * float(np.median(np.asarray(c["mouth"])[:, 2])):
                moved.append((round(res[2]), c["source"]))
        print(f"  {c['source']}: {res[-1]}", flush=True)
        if k % 25 == 0:
            save()
    save()
    moved.sort(reverse=True)
    print(f"re-tracked {len(done)} clips; {len(moved)} moved by more than a quarter of her mouth's width"
          + (f": {', '.join(f'{s} ({px} px)' for px, s in moved[:40])}" if moved else "")
          + (f"; {len(left)} left for their next build" if left else ""))


def main():
    """make_alive.py <id> CLIP [CLIP ...]: the first clip is her main idle; every clip must start and
    end on the same picture of her, so the page can play them in any order."""
    cid, sources = sys.argv[1], sys.argv[2:]
    home = None
    if "--home" in sources:
        i = sources.index("--home")
        home = sources[i + 1]
        del sources[i:i + 2]
    drop_depth = "--drop-depth" in sources
    if drop_depth:
        sources.remove("--drop-depth")
    if sources[:1] == ["--prune"]:
        return prune(cid, sources[2] if sources[1:2] == ["--keep-file"] else None)
    if sources[:1] == ["--retrack"]:
        return retrack(cid, sources[1], int(sources[3]) if sources[2:3] == ["--jobs"] else 1)
    folder = PORTRAITS / cid
    meta_file = folder / "alive.json"
    old = json.loads(meta_file.read_text()) if meta_file.exists() else {}
    home = home or old.get("home") or home_pose(cid)  # given, the last build's, or her Studio project's
    role = lambda src: clip_role(cid, src, home)
    prefs_file = folder / "prefs.json"
    steady_looks = set(json.loads(prefs_file.read_text()).get("steady", [])) if prefs_file.exists() else set()
    worlds = json.loads(prefs_file.read_text()).get("worlds", {}) if prefs_file.exists() else {}
    # A clip that starts and ends at a place that fills the whole glass: its background is held still.
    # (Not a walk from one spot to another: what she leaves behind, a mug set down on the boards, isn't in its
    # first frame.)
    world = lambda look: worlds.get(look.split("@")[0], look.split("@")[0])  # noqa: E731
    walks = lambda src: role(src)[1] != role(src)[2]  # noqa: E731  (a walk between two spots of one place)
    steady = lambda src: (role(src)[1] in steady_looks and role(src)[2] in steady_looks  # noqa: E731
                          and world(role(src)[1]) == world(role(src)[2]))
    built_before = {c["source"]: c for c in old.get("clips", []) if "built" in c}
    model = None

    def depth_model():
        nonlocal model
        if model is None:
            model = DepthAnythingV2(encoder="vitl", features=256, out_channels=[256, 512, 1024, 1024])
            model.load_state_dict(torch.load(WEIGHTS, map_location="cpu"))
            model = model.to("cuda").eval()
        return model

    def files(src):
        stem = Path(src).stem
        return folder / f"alive_masks_{stem}.npz", folder / f"alive_depth_{stem}.npy"

    def stamp(src):
        """What a clip was built from: the times of its video, its depth cache and its cut-out. A depth
        cache is about 300 MB a clip (3,538 of them took 826 GB on 2026-11-09) and only saves Depth
        Anything's 20 s when a clip is built again unchanged, so a build can drop it (--drop-depth)
        and Clean up can delete it. A clip whose cache is gone counts with the time its cache had when
        it was built, so it isn't "changed" (before this, a missing cache made every clip rebuild). A
        clip that really changed has a new video time, and its depth is made again. Her main clip's
        cache always stays: it's read on every build, and a new one would change her depth range and
        rebuild every clip."""
        cut_file, depth_file = files(src)
        if depth_file.exists():
            depth = round(depth_file.stat().st_mtime)
        else:
            was = (built_before.get(Path(src).name) or {}).get("built") or []
            depth = was[4][1] if len(was) > 4 and isinstance(was[4], list) and len(was[4]) == 3 else 0
        return [round(Path(src).stat().st_mtime), depth, round(cut_file.stat().st_mtime) if cut_file.exists() else 0]

    def layers(src):
        """Her place in two layers for this clip, if made (tools/make_alive_layers.py): the empty plate and her matte."""
        stem = Path(src).stem
        plate, matte = folder / f"alive_plate_{stem}.png", folder / f"alive_matte_{stem}.npz"
        return (plate, matte) if plate.exists() and matte.exists() else None

    def layer_tag(src):
        two = layers(src)
        return [["layered5", round(two[0].stat().st_mtime), round(two[1].stat().st_mtime)]] if two else []

    def prepare(src):
        """Her cut-out (bit-packed) and raw depth (read from disk as needed) for one clip; Depth
        Anything runs only if the clip is new or changed."""
        nonlocal model
        fps, frames = read_clip(src)
        h, w = frames[0].shape[:2]
        cut_file, depth_file = files(src)
        if cut_file.exists():
            masks = np.load(cut_file)["masks"].astype(np.float32)
            assert masks.shape == (len(frames), h, w), f"{cut_file.name} {masks.shape} vs frames {(len(frames), h, w)}"
        else:
            print(f"no {cut_file.name} (tools/make_alive_masks.py); falling back to a brightness cut-out")
            masks = np.stack([person_from_luma(f) for f in frames]).astype(np.float32)
        # U2-Net can lose most of her body for a stretch when something busy moves around her
        # (Genesis's hair and motes in the wind: only her head was left, her neck and shoulders went
        # black). Every clip starts on her reference picture, so anything lit inside that first
        # outline is her and goes back in.
        lit = np.stack([cv2.GaussianBlur(f.max(axis=2).astype(np.float32) / 255.0, (0, 0), 2.0) > BG_LUMA for f in frames])
        masks = np.maximum(masks, ((masks[0] > 0.5)[None] & lit).astype(np.float32))
        # U2-Net now and then bites into an edge for a frame or two (Aloy's sleeve); a vote over
        # seven frames keeps those dropouts from flickering.
        masks = circular_smooth(masks, (1 / 7,) * 7) > 0.5
        masks = circular_smooth(masks.astype(np.float32)) > 0.5
        # Clips about her particles (Genesis's motes drifting off her, the wind) keep everything lit
        # around her, frame by frame: on pure black the only lit things are her and her motes, and the
        # cut-out alone clipped away the motes that drift beyond her outline. So do clips at a place.
        _, start, end = role(src)
        who = np.packbits(masks, axis=2) if steady(src) else None  # her alone, before the whole place joins her
        if particles(src) or at_place(start, end):
            masks |= lit
        # On and off the empty glass: only what's lit can be her, so an empty frame stays empty (U2-Net
        # finds something in a black frame), and all that's lit is her: the motes she scatters into or
        # gathers from were mostly cut away (Genesis's appear, 2026-10-18).
        if "gone" in (start, end):
            masks &= np.stack([cv2.dilate(f.astype(np.uint8), np.ones((15, 15), np.uint8)) > 0 for f in lit])
            masks |= lit
        # Outfit clips: anything lit that touches her outline is her (or her clothes). U2-Net took the
        # dark knit of Genesis's sweater, where it runs off the bottom-left of the frame, for background
        # in whole stretches of a clip, the first frame included, so the outline rule couldn't help.
        if joined(src):
            for i in range(len(masks)):
                count, labels = cv2.connectedComponents(lit[i].astype(np.uint8), connectivity=8)
                touching = np.unique(labels[masks[i] & lit[i]])
                masks[i] |= np.isin(labels, touching[touching > 0])
        del lit
        fresh = depth_file.exists() and depth_file.stat().st_mtime >= Path(src).stat().st_mtime
        raw = np.load(depth_file, mmap_mode="r") if fresh else None
        if raw is None or raw.shape != (len(frames), h, w):
            depth_model()
            with torch.autocast("cuda", dtype=torch.float16):  # half precision: 6x faster with the fused attention
                save_npy(depth_file, np.stack([model.infer_image(f, input_size=1022) for f in frames]).astype(np.float16))
            raw = np.load(depth_file, mmap_mode="r")
        return {"src": src, "fps": fps, "frames": len(frames), "w": w, "h": h, "packed": np.packbits(masks, axis=2),
                "raw": raw, "stamp": stamp(src), "who": who}, frames

    # Her main clip is always read: every other clip's depth is lined up with its first frame.
    main_clip, _ = prepare(sources[0])
    w, h = main_clip["w"], main_clip["h"]
    ref, ref_mask = main_clip["raw"][0].astype(np.float32), unpack(main_clip["packed"], 0, w)

    def line_up(c):
        """Depth Anything's scale drifts frame to frame: every frame is lined up with the main clip's
        first frame on the pixels that are her in both (a per-frame scale and offset), so changing
        clips never changes her depth. A clip framed wider (full body, a place, walking on or off) lines
        up with its own first frame (its last, walking on from the empty glass), and its depth range is
        mapped onto the main clip's. A frame with too little of her to fit (she's off the glass) takes
        the nearest frame's fit."""
        _, start, end = role(c["src"])
        c["own"] = wide(start) or wide(end)
        r = c["frames"] - 1 if start == "gone" else 0
        c_ref, c_mask = (c["raw"][r].astype(np.float32), unpack(c["packed"], r, w)) if c["own"] else (ref, ref_mask)
        fits = []
        for i in range(c["frames"]):
            sel = unpack(c["packed"], i, w) & c_mask
            fits.append(np.polyfit(np.asarray(c["raw"][i])[sel].astype(np.float32), c_ref[sel], 1) if sel.sum() >= 500 else None)
        known = [i for i, f in enumerate(fits) if f is not None]
        c["fit"] = [f if f is not None else (fits[min(known, key=lambda k: abs(k - i))] if known else np.array([1.0, 0.0]))
                    for i, f in enumerate(fits)]
        c["map"] = (1.0, 0.0, 0.0)
        if c["own"]:
            ref_lo, ref_hi = np.percentile(ref[ref_mask], [2, 99.5])
            vals = np.concatenate([(a * np.asarray(c["raw"][i, ::2, ::2]).astype(np.float32) + b)[unpack(c["packed"], i, w)[::2, ::2]]
                                   for i, (a, b) in enumerate(c["fit"]) if i % 2 == 0])
            own_lo, own_hi = np.percentile(vals, [2, 99.5])
            c["map"] = ((ref_hi - ref_lo) / max(own_hi - own_lo, 1e-6), own_lo, ref_lo)

    def aligned(c, i):
        a, b = c["fit"][i]
        scale, own_lo, ref_lo = c["map"]
        d = a * np.asarray(c["raw"][i]).astype(np.float32) + b
        return (d - own_lo) * scale + ref_lo if c["own"] else d

    # Her depth range comes from her main clip and is kept between builds (alive.json "range"), so a
    # build that adds clips leaves every existing clip's video as it was, and doesn't even read them.
    line_up(main_clip)
    main_stamp = main_clip["stamp"]
    if old.get("range") and old.get("rangeFrom") == [Path(sources[0]).name, main_stamp, BUILD]:
        lo, hi = old["range"]
    else:
        vals = np.concatenate([aligned(main_clip, i)[::2, ::2][unpack(main_clip["packed"], i, w)[::2, ::2]]
                               for i in range(0, main_clip["frames"], 2)])
        lo, hi = (float(v) for v in np.percentile(vals, [2, 99.5]))
        del vals
    face = np.zeros((h, w), bool)
    face[int(h * 0.12):int(h * 0.42), int(w * 0.32):int(w * 0.68)] = True
    ref_depth = np.clip((ref - lo) / max(hi - lo, 1e-6), 0, 1)
    focus = float(np.median(ref_depth[face & ref_mask]))  # fixed, so the depth doesn't pump

    landmarker = vision.FaceLandmarker.create_from_options(
        vision.FaceLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(MODEL)), num_faces=1))
    gray = lambda a: cv2.cvtColor(np.round(np.clip(a, 0, 1) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    meta_clips, encoded = [], 0

    def unchanged(src):
        """Built before just as it would be now: its video and mouth track are kept."""
        before = built_before.get(Path(src).name)
        expect = [BUILD, round(lo, 6), round(hi, 6), round(focus, 6), stamp(src), main_stamp] + (["lit"] if particles(src) else []) + (["joined"] if joined(src) else []) + ([("steadywalk6" if walks(src) else "steady5")] if steady(src) else []) + layer_tag(src)
        return bool(before and before.get("built") == expect and (folder / before["file"]).exists())

    # How many it encodes, first, so the Studio can show the build's progress (a line per clip follows).
    song = lambda src: role(src)[0] == ["song"]  # noqa: E731
    print(f"encoding {sum(not unchanged(src) and not song(src) for src in sources)} of {len(sources)} clips", flush=True)
    for k, src in enumerate(sources):
        name = Path(src).name
        moods, start, end = role(src)
        before = built_before.get(name)
        if song(src):
            # A whole song (the lounge shows) won't fit in memory here: tools/make_song.py builds it a frame at a
            # time and writes its entry, which every build after that keeps as it is.
            if before and (folder / before["file"]).exists():
                meta_clips.append({**before, "moods": moods, "from": start, "to": end, "talk": False})
            else:
                print(f"  {name} is a song: build it with tools/make_song.py (left out until then)", flush=True)
            continue
        if unchanged(src):
            # Unchanged since it was last built: keep the video and its mouth track (its role may change).
            meta_clips.append({**before, "moods": moods, "from": start, "to": end, "talk": "talk" in moods})
            continue
        # New or changed: a file name the page isn't playing now (alive.json still lists the old one
        # until this build writes it, and its mouth track is for the old video).
        out, v = folder / f"alive_{Path(src).stem}.mp4", 1
        while out.exists():
            v += 1
            out = folder / f"alive_{Path(src).stem}_v{v}.mp4"
        if k == 0:
            c, frames = main_clip, read_clip(src)[1]
        else:
            c, frames = prepare(src)
            line_up(c)
        depth = circular_smooth(np.stack([np.clip((aligned(c, i) - lo) / max(hi - lo, 1e-6), 0, 1)
                                          for i in range(c["frames"])]).astype(np.float32))
        # A walk in two layers too when it has its plate and matte (Dec 18: the porch walks re-rendered with a
        # still camera from the post); older walks, filmed with a moving camera, keep the walk steadying below.
        two = layers(src) if steady(src) else None
        if two:
            plate = cv2.imread(str(two[0]))
            two_npz = np.load(two[1])
            alpha = two_npz["alpha"]
            keyed = two_npz["key"] if "key" in two_npz.files else None
            assert plate.shape[:2] == (h, w) and alpha.shape == (c["frames"], h, w), f"{two[0].name} / {two[1].name} don't fit {Path(src).name}"
            nonlocal_model = depth_model()
            with torch.autocast("cuda", dtype=torch.float16):
                raw_plate = nonlocal_model.infer_image(plate, input_size=1022).astype(np.float32)
            # onto this clip's depth scale, fitted where neither she nor her things are in the first frame
            off = cv2.erode((alpha[0] < 10).astype(np.uint8), np.ones((15, 15), np.uint8)) > 0
            fa, fb = np.polyfit(raw_plate[off][::7], depth[0][off][::7], 1)
            alpha = layered_background(frames, depth, alpha, plate, np.clip(fa * raw_plate + fb, 0, 1).astype(np.float32), keyed,
                                       walk=walks(src))
            # Her outline for the depth shaping and the cut-out panel: the place as the plate shows it (still)
            # and her as the matte has her. The per-frame cut-out of the video made the shaped depth of the
            # boards and the rail move a little from frame to frame, still plate or not.
            lit_plate = cv2.GaussianBlur(plate.max(axis=2).astype(np.float32) / 255.0, (0, 0), 2.0) > BG_LUMA
            c["packed"] = np.packbits(np.stack([lit_plate | (alpha[i] > 127) for i in range(c["frames"])]), axis=2)
        elif c.get("who") is not None:
            steady_background(frames, depth, np.stack([unpack(c["who"], i, w) for i in range(c["frames"])]), walk=walks(src))
        part = out.with_suffix(".part")  # swapped in when done, so a running page never reads half a file
        enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h * 3}",
                                "-r", f"{c['fps']:g}", "-i", "-", "-c:v", "libx264", "-preset", "slow", "-crf", "14",
                                "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-f", "mp4", str(part)],
                               stdin=subprocess.PIPE)
        for i, bgr in enumerate(frames):
            d = cv2.bilateralFilter(depth[i], 9, 0.04, 5)
            person = drop_rim(d, unpack(c["packed"], i, w))
            d = extend_edges(shape_depth(d, person, focus, DETAIL), person)
            cut = cv2.GaussianBlur(person.astype(np.float32), (0, 0), 1.2)
            enc.stdin.write(np.vstack([bgr, gray(d), gray(cut)]).tobytes())
        enc.stdin.close()
        assert enc.wait() == 0, f"ffmpeg failed on {out.name}"
        part.replace(out)
        # Full-body clips play without lip sync (her face is too small to track, or turned away mid-twirl),
        # and so do clips on and off the glass; at a place she has it if her face can be found.
        mouths, found = ((np.zeros((0, 8)), 0) if start.split("@")[0] == "full" or "gone" in (start, end) else
                         mouth_track(landmarker, frames, required=not at_place(start, end)))
        del frames, depth
        meta_clips.append({"file": out.name, "frames": c["frames"], "source": name,
                           "moods": moods, "from": start, "to": end, "talk": "talk" in moods,
                           "built": [BUILD, round(lo, 6), round(hi, 6), round(focus, 6), c["stamp"], main_stamp] + (["lit"] if particles(src) else []) + (["joined"] if joined(src) else []) + ([("steadywalk6" if walks(src) else "steady5")] if steady(src) else []) + layer_tag(src),
                           "mouth": [[round(v, 5) for v in m] for m in mouths.tolist()], "track": TRACK})
        encoded += 1
        print(f"  wrote {out.name} ({out.stat().st_size / 1e6:.1f} MB), face found in {found}/{c['frames']} frames")
    del model
    torch.cuda.empty_cache()

    meta = {"fps": main_clip["fps"], "texSize": [w, h], "focus": round(focus, 4), "range": [lo, hi],
            "home": home,
            "rangeFrom": [Path(sources[0]).name, main_stamp, BUILD], "panels": ["color", "depth", "cut"],
            "mouthFields": ["u", "v", "halfWidth", "halfHeight", "chin", "tilt", "halfGap", "lift"], "clips": meta_clips}

    def keep_newer_tracks(now):
        """A re-track (--retrack) may have run during this build: its clips' newer tracks stay."""
        newer = {c["file"]: c for c in now.get("clips", []) if c.get("track", 1) > 1}
        for c in meta_clips:
            n = newer.get(c["file"])
            if n and n["track"] > c.get("track", 1):
                c["mouth"], c["track"] = n["mouth"], n["track"]
        return meta
    write_meta(meta_file, keep_newer_tracks)
    print(f"wrote alive.json: {len(meta_clips)} clips ({encoded} encoded), focus {focus:.3f}")
    if drop_depth:  # only now: a build stopped before alive.json is written finds them all again
        dropped = 0
        for src in sources[1:]:
            depth_file = files(src)[1]
            if depth_file.exists():
                dropped += depth_file.stat().st_size
                depth_file.unlink()
        print(f"dropped the depth caches of the clips built ({dropped / 1e9:.1f} GB); her main clip's stays")


if __name__ == "__main__":
    main()
