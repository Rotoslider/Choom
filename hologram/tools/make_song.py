#!/usr/bin/env python3
"""Build one of a Choom's songs for the glass (the lounge shows, Dec 2026): <choom>_song_<title>.mp4, a
whole song in one clip with its own sound, from the empty glass and back to it (tools/clip_roles.py).

make_alive.py holds a whole clip in memory (frames, cut-out and depth at once): fine for a loop of a few
seconds, but a 4:22 song would need over 60 GB. This makes the same moving relief a frame at a time:
her cut-out (U2-Net, from make_alive_masks.py) plus everything lit around her (the lounge is a scene
that fades to black before the edges), Depth Anything V2 lined up frame to frame and mapped onto her
main clip's depth range, the same depth shaping as her other clips, and the song's sound in the video.
Her dark velvet gown stays whole: the rule make_alive.py uses for clips on and off the empty glass keeps
only what is lit (or next to it), which took most of the gown away.

Run with Forge Neo's Python from the hologram folder, after make_alive_masks.py has made her cut-out:
    U2NET_HOME=~/pinokio/api/wan2gp/app/ckpts/rembg ~/pinokio/api/wan2gp/app/venv/bin/python \\
        tools/make_alive_masks.py genesis CLIPS/genesis_song_justtheecho.mp4
    ~/pinokio/api/forge-neo/app/venv/bin/python tools/make_song.py genesis CLIPS/genesis_song_justtheecho.mp4
It adds the clip to alive.json with the build stamp make_alive.py checks, so later Glass Studio builds
keep it as it is (make_alive.py never builds a song itself: it keeps the entry, or says to run this).
The song must also be in her Studio sequence, or the next build leaves it out of alive.json.

Its entry carries a face track too (where her face is, 4 times a second): while she sings, the glass keeps
Genesis's motes off her face, where they took her teeth for glitter (Dec 10). For a song built before:
    ~/pinokio/api/forge-neo/app/venv/bin/python tools/make_song.py genesis CLIPS/<song>.mp4 --face-only
(a minute or so, no GPU). A song without one plays with no motes at all.
"""
import json
import os
import subprocess
import sys
from collections import deque
from pathlib import Path

import cv2
import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_alive as M  # noqa: E402  (also patches Depth Anything's attention)


FACE_EVERY = 6  # frames between looks for her face (4 a second at 24 fps)


def face_at(landmarker, bgr):
    """Her face in one frame: [u, v (texture UV, v up, like the mouth tracks), radius (a share of the
    frame's height)], or None. A small face (the stool, the piano) is looked for in a square about it."""
    h, w = bgr.shape[:2]
    box = (0, 0, w, h)
    if M.mouth_at(landmarker, bgr) is None:
        sq = M.face_box(landmarker, bgr)
        if sq is None:
            return None
        box = (sq[0], sq[1], sq[2], sq[2])
    x0, y0, cw, ch = box
    lms = landmarker.detect(M.mp.Image(image_format=M.mp.ImageFormat.SRGB, data=np.ascontiguousarray(
        cv2.cvtColor(bgr[y0:y0 + ch, x0:x0 + cw], cv2.COLOR_BGR2RGB)))).face_landmarks
    if not lms:
        return None
    xs = np.array([x0 + p.x * cw for p in lms[0]])
    ys = np.array([y0 + p.y * ch for p in lms[0]])
    r = 0.5 * max(xs.max() - xs.min(), ys.max() - ys.min())
    return [round((xs.min() + xs.max()) / 2 / w, 4), round(1 - (ys.min() + ys.max()) / 2 / h, 4), round(r / h, 4)]


def face_track(src):
    """Where her face is through a song, every FACE_EVERY frames: the glass keeps Genesis's motes off it
    (living.js), since they take her teeth for glitter and move them about (Dec 10, Stay Like That).
    Looks that miss her face take the nearest one found within two seconds, else null."""
    landmarker = M.vision.FaceLandmarker.create_from_options(
        M.vision.FaceLandmarkerOptions(base_options=M.BaseOptions(model_asset_path=str(M.MODEL)), num_faces=1))
    cap, faces, i = cv2.VideoCapture(str(src)), [], 0
    while True:
        ok, bgr = cap.read()
        if not ok:
            break
        if i % FACE_EVERY == 0:
            faces.append(face_at(landmarker, bgr))
        i += 1
    reach = int(2 * 24 / FACE_EVERY)
    known = [k for k, f in enumerate(faces) if f]
    near = lambda k: min(known, key=lambda j: abs(j - k)) if known else None  # noqa: E731
    filled = [f or (faces[near(k)] if known and abs(near(k) - k) <= reach else None) for k, f in enumerate(faces)]
    print(f"  face found in {len(known)}/{len(faces)} looks", flush=True)
    return filled


def add_face(cid, src):
    """make_song.py <id> CLIPS/<song>.mp4 --face-only: the face track for a song built before it had one."""
    faces = face_track(src)

    def add(now):
        for c in now.get("clips", []):
            if c.get("source") == src.name:
                c["face"], c["faceEvery"] = faces, FACE_EVERY
        return now
    M.write_meta(M.PORTRAITS / cid / "alive.json", add)
    print(f"added the face track of {src.name} to alive.json", flush=True)


def main():
    cid, src = sys.argv[1], Path(sys.argv[2])
    if "--face-only" in sys.argv:
        return add_face(cid, src)
    keep_depth = "--keep-depth" in sys.argv
    folder = M.PORTRAITS / cid
    meta = json.loads((folder / "alive.json").read_text())
    moods, start, end = M.clip_role(cid, src.name, meta.get("home"))
    assert moods == ["song"], f"{src.name} isn't a song by its name (<choom>_song_<title>.mp4)"
    lo, hi = meta["range"]
    focus = meta["focus"]
    main_entry = meta["clips"][0]
    main_stamp = main_entry["built"][5]
    tex_w, tex_h = meta["texSize"]
    stem = src.stem
    cut_file, depth_file = folder / f"alive_masks_{stem}.npz", folder / f"alive_depth_{stem}.npy"
    assert cut_file.exists() and cut_file.stat().st_mtime >= src.stat().st_mtime, f"make {cut_file.name} first (make_alive_masks.py)"

    cap = cv2.VideoCapture(str(src))
    fps, n = cap.get(cv2.CAP_PROP_FPS), int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    assert (w, h) == (tex_w, tex_h), f"{src.name} is {w}x{h}, her clips are {tex_w}x{tex_h}"
    assert abs(fps - meta["fps"]) < 0.01, f"{src.name} runs at {fps:g} fps, her clips at {meta['fps']:g}"
    u2 = np.load(cut_file)["masks"]
    assert u2.shape[1:] == (h, w), (u2.shape, (h, w))
    n = min(n, len(u2))
    print(f"{src.name}: {n} frames {w}x{h} at {fps:g} fps", flush=True)

    # 1. Depth for every frame (Depth Anything V2, half precision), to a cache on disk; and what's lit.
    model = M.DepthAnythingV2(encoder="vitl", features=256, out_channels=[256, 512, 1024, 1024])
    model.load_state_dict(torch.load(M.WEIGHTS, map_location="cpu"))
    model = model.to("cuda").eval()
    part = depth_file.with_name(depth_file.name + ".part")
    raw = np.lib.format.open_memmap(part, mode="w+", dtype=np.float16, shape=(n, h, w))
    lit = np.zeros((n, h, (w + 7) // 8), np.uint8)
    with torch.autocast("cuda", dtype=torch.float16):
        for i in range(n):
            ok, bgr = cap.read()
            assert ok, f"frame {i} unreadable"
            raw[i] = model.infer_image(bgr, input_size=1022)
            lit[i] = np.packbits(cv2.GaussianBlur(bgr.max(axis=2).astype(np.float32) / 255.0, (0, 0), 2.0) > M.BG_LUMA, axis=1)
            if i % 500 == 0:
                print(f"  depth {i}/{n}", flush=True)
    raw.flush()
    del raw, model
    torch.cuda.empty_cache()
    os.replace(part, depth_file)
    raw = np.load(depth_file, mmap_mode="r")

    # 2. Her cut-out: U2-Net's, with a vote over seven frames against its one-frame dropouts, plus
    # everything lit (the lounge around her).
    unpack = lambda a: np.unpackbits(a, axis=1, count=w).astype(bool)  # noqa: E731
    masks = np.zeros_like(lit)
    win = 3
    for i in range(n):
        votes = u2[max(0, i - win):i + win + 1].sum(axis=0)
        masks[i] = np.packbits((votes * 2 > min(i + win + 1, n) - max(0, i - win)) | unpack(lit[i]), axis=1)
    del u2, lit

    # 3. Depth Anything's scale drifts frame to frame: each frame is lined up (a scale and an offset) with
    # one picture of the song (2.5 s in, the lounge fully up) on the pixels in both cut-outs, and the
    # song's depth range is mapped onto her main clip's, as make_alive.py does for clips framed wider.
    r = min(n - 1, int(2.5 * fps))
    ref, ref_mask = raw[r].astype(np.float32), unpack(masks[r])
    fits = []
    for i in range(n):
        sel = (unpack(masks[i]) & ref_mask)[::2, ::2]
        fits.append(np.polyfit(np.asarray(raw[i, ::2, ::2])[sel].astype(np.float32), ref[::2, ::2][sel], 1) if sel.sum() >= 500 else None)
    known = [i for i, f in enumerate(fits) if f is not None]
    fits = [f if f is not None else (fits[min(known, key=lambda k: abs(k - i))] if known else np.array([1.0, 0.0])) for i, f in enumerate(fits)]
    main_raw = np.load(folder / f"alive_depth_{Path(main_entry['source']).stem}.npy", mmap_mode="r")
    main_mask = np.load(folder / f"alive_masks_{Path(main_entry['source']).stem}.npz")["masks"][0]
    ref_lo, ref_hi = np.percentile(np.asarray(main_raw[0]).astype(np.float32)[main_mask], [2, 99.5])
    vals = np.concatenate([(fits[i][0] * np.asarray(raw[i, ::2, ::2]).astype(np.float32) + fits[i][1])[unpack(masks[i])[::2, ::2]]
                           for i in range(0, n, 8)])
    own_lo, own_hi = np.percentile(vals, [2, 99.5])
    del vals
    scale = (ref_hi - ref_lo) / max(own_hi - own_lo, 1e-6)

    def norm(i):
        i = min(max(i, 0), n - 1)
        a, b = fits[i]
        d = (a * np.asarray(raw[i]).astype(np.float32) + b - own_lo) * scale + ref_lo
        return np.clip((d - lo) / max(hi - lo, 1e-6), 0, 1)

    # 4. The relief video: her color, her depth, her cut-out stacked, as make_alive.py writes them, with
    # the song's sound. A new file name if one is there already (the page may be playing it).
    out, v = folder / f"alive_{stem}.mp4", 1
    while out.exists():
        v += 1
        out = folder / f"alive_{stem}_v{v}.mp4"
    part = out.with_suffix(".part")
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h * 3}",
                            "-r", f"{fps:g}", "-i", "-", "-i", str(src), "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
                            "-preset", "slow", "-crf", "14", "-pix_fmt", "yuv420p", "-c:a", "copy",
                            "-movflags", "+faststart", "-f", "mp4", str(part)], stdin=subprocess.PIPE)
    gray = lambda a: cv2.cvtColor(np.round(np.clip(a, 0, 1) * 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)  # noqa: E731
    cap = cv2.VideoCapture(str(src))
    near = deque([norm(-1), norm(0)], maxlen=3)
    for i in range(n):
        ok, bgr = cap.read()
        near.append(norm(i + 1))
        depth = (0.25 * near[0] + 0.5 * near[1] + 0.25 * near[2]).astype(np.float32)
        d = cv2.bilateralFilter(depth, 9, 0.04, 5)
        person = M.drop_rim(d, unpack(masks[i]))
        d = M.extend_edges(M.shape_depth(d, person, focus, M.DETAIL), person)
        cut = cv2.GaussianBlur(person.astype(np.float32), (0, 0), 1.2)
        enc.stdin.write(np.vstack([bgr, gray(d), gray(cut)]).tobytes())
        if i % 500 == 0:
            print(f"  relief {i}/{n}", flush=True)
    enc.stdin.close()
    assert enc.wait() == 0, f"ffmpeg failed on {out.name}"
    part.replace(out)

    # 5. Into alive.json with the stamp make_alive.py expects, so later builds keep it as it is.
    depth_time = round(depth_file.stat().st_mtime)
    stamp = [round(src.stat().st_mtime), depth_time, round(cut_file.stat().st_mtime)]
    entry = {"file": out.name, "frames": n, "source": src.name, "moods": moods, "from": start, "to": end, "talk": False,
             "built": [M.BUILD, round(lo, 6), round(hi, 6), round(focus, 6), stamp, main_stamp], "mouth": [], "track": M.TRACK,
             "face": face_track(src), "faceEvery": FACE_EVERY}

    def add(now):
        now["clips"] = [c for c in now.get("clips", []) if c.get("source") != src.name] + [entry]
        return now
    M.write_meta(folder / "alive.json", add)
    print(f"wrote {out.name} ({out.stat().st_size / 1e6:.0f} MB) and its alive.json entry", flush=True)
    if not keep_depth:
        depth_file.unlink()
        print(f"dropped its depth cache ({depth_file.name})")


if __name__ == "__main__":
    main()
