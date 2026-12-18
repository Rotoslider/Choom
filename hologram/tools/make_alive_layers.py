"""Her place in two layers, for make_alive.py (Dec 18, 2026; first done by hand for Aloy's porch, Dec 17).

At a place that fills the whole glass, the background used to come from the rendered video, guessed frame by
frame (what was her, what was the place); the guesses showed as jiggle. Two layers instead: the place is one
still picture with her erased (the look's "plate", made once per spot and sky), and only she comes from the video.

    make_alive_layers.py <choom> <spec.json>

The Studio's build writes the spec (studio/build.py layers_spec) and runs this before the cut-outs, in Wan2GP's
Python (SAM3, MatAnyone). For each clip it writes, beside her clips:
    alive_plate_<clip>.png   the plate, lined up with the clip's first frame, its light matched once
    alive_matte_<clip>.npz   "alpha": her and what she holds, in every frame (MatAnyone from SAM3 on frame 0)
A clip whose matte is newer than its video and its pictures is left alone, so a build only does new clips.

Two kinds of clip:
- "spot": she stays at one spot (its loop, its moves). Every clip of a look shares one plate, lined up with the
  look's loop's first frame, so there is no jump between them. The things in look "held" (a mug) are followed
  in a pass of their own when they are within 40 px of her in the first frame, and those in "touching" (a
  blanket wrapped on her) join her.
- "walk": from one spot to another, filmed from one of them (the clip has its own start or end picture: Aloy in
  the chair as the post's camera sees her). The plate is that spot's, with the things she carries (held, from
  either look) taken off it where they stand, from the clip's own picture (made on the plate): the video brings
  them, in her hands or set down, so there is never a second one. They are followed wherever they are in frame 0.

Clips made by hand (the binoculars, whose strap to its hook can't be followed: clip "layers": "own") aren't in
the spec."""
import json
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

os.environ.setdefault("TQDM_DISABLE", "1")  # MatAnyone's progress bars would fill the build log
APP = Path(os.environ.get("WAN2GP_APP") or Path(sys.executable).resolve().parents[2])
ARGS = [os.path.abspath(a) if i == 2 else a for i, a in enumerate(sys.argv)]  # before the chdir below
sys.path.insert(0, str(APP))
os.chdir(APP)  # Wan2GP's modules find their checkpoints from its folder
import torch  # noqa: E402
from PIL import Image  # noqa: E402
from omegaconf import OmegaConf  # noqa: E402
from mmgp import offload  # noqa: E402
from preprocessing.sam3.preprocessor import load_sam3_mask_predictor, encode_sam3_keyword_prompts  # noqa: E402
from preprocessing.matanyone.matanyone.model.matanyone import MatAnyone  # noqa: E402
from preprocessing.matanyone.matanyone.inference.inference_core import InferenceCore  # noqa: E402
from preprocessing.matanyone.matanyone_wrapper import matanyone  # noqa: E402

PORTRAITS = Path(os.environ.get("HOLOGRAM_PORTRAITS") or Path(__file__).resolve().parents[1] / "portraits")

_sam, _words, _mat = None, {}, None


def _bf16(v):
    if torch.is_tensor(v):
        return v.to(dtype=torch.bfloat16) if v.is_floating_point() else v
    if isinstance(v, dict):
        return {k: _bf16(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return type(v)(_bf16(x) for x in v)
    return v


def find(rgb, word):
    """SAM3 by word on one picture: a mask for each thing it finds."""
    global _sam
    if _sam is None:
        _sam = load_sam3_mask_predictor(include_text_encoder=False, postprocess_batch_size=1, use_batched_grounding=True,
                                        manual_model_loading=True)
        _sam.load_model_to_gpu()
    if word not in _words:
        _words[word] = _bf16(encode_sam3_keyword_prompts([word], keep_text_encoder_loaded=True)[word])
    h, w = rgb.shape[:2]
    sid = _sam.handle_request({"type": "start_session", "resource_path": [Image.fromarray(rgb)], "offload_video_to_cpu": False})["session_id"]
    try:
        with torch.autocast(device_type="cuda", dtype=torch.bfloat16):
            r = _sam.handle_request({"type": "add_prompt", "session_id": sid, "frame_index": 0, "text": word,
                                     "preencoded_text_outputs": _words[word]})
    finally:
        _sam.handle_request({"type": "close_session", "session_id": sid})
    o = r.get("outputs") or {}
    if "out_binary_masks" not in o:
        return []
    m = o["out_binary_masks"]
    m = m.detach().cpu().numpy() if torch.is_tensor(m) else np.asarray(m)
    if m.size == 0:
        return []
    m = m.reshape((-1, *m.shape[-2:]))
    return [cv2.resize(x.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0 if x.shape != (h, w) else x.astype(bool)
            for x in m]


def things(rgb, words, near=None):
    """The small things SAM3 finds for these words (a mug: under 1% of the picture), all or only those mostly
    within `near`."""
    out = np.zeros(rgb.shape[:2], bool)
    for word in words:
        for m in find(rgb, word):
            if m.sum() < 0.01 * m.size and (near is None or (m & near).sum() > 0.5 * m.sum()):
                out |= m
    return out


def her_and_hers(rgb, held=(), touching=(), anywhere=False):
    """Her (the biggest person), plus what she wears wrapped round her (`touching`: overlapping her grown 8 px),
    and the `held` things within 40 px of her (or anywhere). Returns (her, held), or (None, None)."""
    people = find(rgb, "person")
    if not people:
        return None, None
    her = max(people, key=lambda m: m.sum())
    for word in touching:
        touch = cv2.dilate(her.astype(np.uint8), np.ones((17, 17), np.uint8)) > 0
        for m in find(rgb, word):
            if (m & touch).sum() > 0.2 * m.sum():
                her = her | m
    near = None if anywhere else cv2.dilate(her.astype(np.uint8), np.ones((81, 81), np.uint8)) > 0
    return her, things(rgb, held, near)


def read(src):
    """The clip's frames as make_alive.py crops them (3:4 from the middle)."""
    cap = cv2.VideoCapture(str(src))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        h, w = f.shape[:2]
        cw = min(w, int(round(h * 0.75 / 2)) * 2)
        x0 = (w - cw) // 2
        frames.append(f[:, x0:x0 + cw])
    return frames


def track(frames, mask):
    """MatAnyone: the mask on frame 0 followed through the clip, 0-255 per frame."""
    global _mat
    if _mat is None:
        cfg = json.loads((APP / "ckpts" / "mask" / "config.json").read_text())
        _mat = MatAnyone(OmegaConf.create(cfg["cfg"]), single_object=cfg.get("single_object", True)).eval()
        offload.load_model_data(_mat, str(APP / "ckpts" / "mask" / "matanyone.safetensors"), writable_tensors=False, default_dtype=None)
        _mat = _mat.to("cuda")
    proc = InferenceCore(_mat, cfg=_mat.cfg)
    _, ph = matanyone(proc, [cv2.cvtColor(f, cv2.COLOR_BGR2RGB) for f in frames], (mask * 255).astype(np.uint8),
                      r_erode=0, r_dilate=0, n_warmup=10)
    return np.stack([p[..., 0] for p in ph]).astype(np.uint8)


def line_up(picture, plate, f0, hers0):
    """The plate onto a clip's first frame: the picture it was made from (it sits on the plate pixel for pixel)
    matched to the frame (SIFT, an affine fit: the renderer resized and cropped it), then the plate's light
    matched to the frame's away from her, once, smoothly (a still plate can't flicker). Returns (plate, inliers,
    how far it differs from the frame away from her)."""
    sift = cv2.SIFT_create(4000)
    s = f0.shape[1] / picture.shape[1]
    small = cv2.resize(picture, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    k1, d1 = sift.detectAndCompute(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), None)
    k2, d2 = sift.detectAndCompute(cv2.cvtColor(f0, cv2.COLOR_BGR2GRAY), None)
    good = [m for m, n in cv2.BFMatcher().knnMatch(d1, d2, k=2) if m.distance < 0.75 * n.distance]
    A, inl = cv2.estimateAffine2D(np.float32([k1[m.queryIdx].pt for m in good]), np.float32([k2[m.trainIdx].pt for m in good]),
                                  method=cv2.RANSAC, ransacReprojThreshold=1.5)
    A = A @ np.array([[s, 0, 0], [0, s, 0], [0, 0, 1]])
    out = cv2.warpAffine(cv2.GaussianBlur(plate, (0, 0), 0.6), A, (f0.shape[1], f0.shape[0]), flags=cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    off = cv2.erode((~hers0).astype(np.uint8), np.ones((31, 31), np.uint8)).astype(np.float32)
    bl = lambda x: cv2.GaussianBlur(x, (0, 0), 25)  # noqa: E731
    gain = (bl(f0.astype(np.float32) * off[..., None]) + 2) / (bl(out * off[..., None]) + 2)
    gain = np.where(bl(off)[..., None] > 0.05, gain, 1.0)
    gain = cv2.GaussianBlur(np.clip(gain, 0.7, 1.4).astype(np.float32), (0, 0), 15)
    out = np.clip(out * gain, 0, 255).astype(np.uint8)
    d = np.abs(out.astype(np.float32) - f0).max(axis=2)[off > 0]
    return out, int(inl.sum()), float(d.mean())


def fresh(c, folder):
    """Whether a clip's two layers are already made from its video and pictures as they are now."""
    plate, matte = folder / f"alive_plate_{c['name']}.png", folder / f"alive_matte_{c['name']}.npz"
    if not (plate.exists() and matte.exists()):
        return False
    made = min(plate.stat().st_mtime, matte.stat().st_mtime)
    inputs = [c["source"], c["plate"], c["picture"]] + ([c["bare_from"]] if c.get("bare_from") else [])
    return all(made >= Path(p).stat().st_mtime for p in inputs)


def main(cid, spec_file):
    folder = PORTRAITS / cid
    spec = json.loads(Path(spec_file).read_text())["clips"]
    todo = [c for c in spec if not fresh(c, folder)]
    print(f"two layers for {len(todo)} of {len(spec)} clips", flush=True)
    for c in spec:
        if c not in todo:
            print(f"  {c['name']}: already made", flush=True)
    # a look's loop first: its plate, lined up with its first frame, is shared by the look's other clips
    todo.sort(key=lambda c: (c["mode"] != "spot", c["name"] != c.get("anchor")))
    shared = {}
    for c in todo:
        began = time.time()
        frames = read(c["source"])
        if not frames:
            raise SystemExit(f"{c['source']}: no frames")
        rgb0 = cv2.cvtColor(frames[0], cv2.COLOR_BGR2RGB)
        walk = c["mode"] == "walk"
        her, held = her_and_hers(rgb0, c.get("held", ()), c.get("touching", ()), anywhere=walk)
        if her is None:
            raise SystemExit(f"{c['name']}: SAM3 found no one in its first frame")
        picture, plate = cv2.imread(c["picture"]), cv2.imread(c["plate"])
        if walk:
            # the things she carries off the plate where they stand, from the clip's own picture (made on the plate)
            own = cv2.imread(c["bare_from"])
            on_plate = things(cv2.cvtColor(plate, cv2.COLOR_BGR2RGB), c.get("held", ()))
            if on_plate.any():
                k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31))
                soft = cv2.GaussianBlur(cv2.dilate(on_plate.astype(np.uint8), k).astype(np.float32), (0, 0), 4)[..., None]
                plate = (own * soft + plate * (1 - soft)).astype(np.uint8)
            lined, inl, diff = line_up(picture, plate, frames[0], her | held)
        else:
            anchor = c.get("anchor") or c["name"]
            done = folder / f"alive_plate_{anchor}.png"
            if anchor in shared:
                lined, inl, diff = shared[anchor], -1, -1.0
            elif anchor != c["name"] and done.exists() and done.stat().st_mtime >= Path(c["plate"]).stat().st_mtime:
                lined, inl, diff = cv2.imread(str(done)), -1, -1.0
            elif anchor != c["name"]:
                f0 = read(c["anchor_source"])[0]
                a_her, a_held = her_and_hers(cv2.cvtColor(f0, cv2.COLOR_BGR2RGB), c.get("held", ()), c.get("touching", ()))
                lined, inl, diff = line_up(picture, plate, f0, a_her | a_held)
            else:
                lined, inl, diff = line_up(picture, plate, frames[0], her | held)
            shared[anchor] = lined
        if lined.shape[:2] != frames[0].shape[:2]:
            raise SystemExit(f"{c['name']}: the plate came out {lined.shape[1]}x{lined.shape[0]}, the clip is "
                             f"{frames[0].shape[1]}x{frames[0].shape[0]}")
        alpha = track(frames, her)
        if held.any():
            alpha = np.maximum(alpha, track(frames, held))
        cv2.imwrite(str(folder / f"alive_plate_{c['name']}.png"), lined)
        np.savez_compressed(folder / f"alive_matte_{c['name']}.npz", alpha=alpha)
        how = "shared with its look's loop" if inl < 0 else f"lined up: {inl} inliers, {diff:.1f} off the first frame away from her"
        print(f"  {c['name']} ({c['mode']}): plate {how}; her {(alpha[0] > 127).mean():.3f} of the frame at the start, "
              f"{(alpha[-1] > 127).mean():.3f} at the end; {time.time() - began:.0f} s", flush=True)
        print(f"layers -> alive_matte_{c['name']}.npz", flush=True)


if __name__ == "__main__":
    if len(ARGS) != 3:
        raise SystemExit(__doc__)
    main(ARGS[1], ARGS[2])
