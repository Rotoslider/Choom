"""Fix the whole song's hiccups (Donny's review, Dec 9): render the three patches (build_patch.py), check each one for
specks, black frames and a third hand, re-roll a bad patch (seed 2777 then 3777, both with "Only her left hand holds
the stand."), then rebuild the song from song_P1-3.mp4 with the patches laid in: a 7-frame blend in at the patch's
first frame (the song's own frame), a 19-frame dissolve out where the patch and the song match best.
Writes song_v2_raw.mp4 and song_v2_flicker.mp4 (not copied to Videos: I look first). Log ends with PATCHDONE."""
import json, os, shutil, subprocess, sys
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from songwork import WORK, tool; L = str(WORK)
os.chdir(L); sys.path.insert(0, L)
import after_song as S
from build_patch import spec, PATCH

PY, FPS, log = sys.executable, 25, S.log
BAD = {"A": (2375, 2450), "BC": (3640, 4100), "D": (4750, 4845)}   # song frames Donny flagged (hand counter agrees)
TRIES = [(1777, False), (2777, True), (3777, True)]


def hands3(path):
    subprocess.run([PY, tool("handcount.py"), path, "1"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    h = json.load(open(path + ".hands.json"))
    return [o["f"] for o in h if o["n"] >= 3]


def rank(r):
    return (r["frames_ok"], r["ok"], -len(r["three_hand_frames"]), -r["speck_max"])


def small(x):
    return cv2.GaussianBlur(cv2.resize(cv2.cvtColor(x, cv2.COLOR_BGR2GRAY), (208, 276)), (5, 5), 0).astype(np.float32)


def morph(p, b, w):
    """Dissolve from p to b (w = how far toward b), sliding both along the optical flow between them, so a small
    difference in where her face is moves across instead of showing twice."""
    gp = cv2.cvtColor(np.clip(p, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(np.clip(b, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY)
    F = cv2.calcOpticalFlowFarneback(gp, gb, None, 0.5, 4, 31, 5, 7, 1.5, 0)
    gy, gx = np.mgrid[0:gp.shape[0], 0:gp.shape[1]].astype(np.float32)
    pw = cv2.remap(p, gx - w * F[..., 0], gy - w * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    bw = cv2.remap(b, gx + (1 - w) * F[..., 0], gy + (1 - w) * F[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    return (1 - w) * pw + w * bw


def main():
    best = json.load(open("patch/patches.json")) if "--splice" in sys.argv else {}   # --splice: patches already made
    for seed, one in ([] if best else TRIES):
        redo = [n for n in PATCH if n not in best or not best[n]["ok"]]
        if not redo: break
        subprocess.run([PY, tool("build_patch.py"), str(seed)] + (["--one-hand"] if one else []) + redo, check=True,
                       stdout=subprocess.DEVNULL)
        tag = f"patch_{seed}" + ("_1h" if one else "")
        fin = S.render(tag)
        log(tag, "finals", len(fin), "want", 1 + len(redo))
        for name, f in zip(redo, fin[1:]):
            dst = f"patch/{name}_{seed}.mp4"; shutil.copy(f, dst)
            r = S.check(dst); h = hands3(dst)
            r.update(seed=seed, one_hand=one, file=dst, frames_ok=r["frames"] == spec(name)[4], three_hand_frames=h)
            r["ok"] = bool(r["ok"] and r["frames_ok"] and len(h) <= 1)
            log(name, {k: v for k, v in r.items() if k != "three_hand_frames"}, "3 hands at",
                [round((spec(name)[3] + f) / FPS, 2) for f in h][:12])
            if name not in best or rank(r) > rank(best[name]):
                best[name] = r
    json.dump(best, open("patch/patches.json", "w"), indent=1)
    use = {n: r for n, r in best.items() if r["frames_ok"]}
    log("using", {n: (r["seed"], r["ok"]) for n, r in use.items()})

    # the song's own frame k, exactly as the first join built it
    caps = {n: cv2.VideoCapture(f"song_{n}.mp4") for n in S.OFFSET}; pos = {n: 0 for n in caps}; last = {}

    def piece(n, i):
        while pos[n] <= i:
            last[n] = caps[n].read()[1]; pos[n] += 1
        return last[n]

    def base(k):
        cur = "P1" if k < S.DISSOLVE[0][0] else "P2" if k < S.DISSOLVE[1][0] else "P3"
        x = piece(cur, k - S.OFFSET[cur]).astype(np.float32)
        for start, a, b, n in S.DISSOLVE:
            if start <= k < start + n:
                w = (k - start + 1) / (n + 1)
                x = (1 - w) * piece(a, k - S.OFFSET[a]).astype(np.float32) + w * piece(b, k - S.OFFSET[b]).astype(np.float32)
        return x

    # where to leave each patch: the frame after the flagged stretch where patch and song look most alike
    pf = {n: [] for n in use}
    for n, r in use.items():
        cap = cv2.VideoCapture(r["file"])
        while True:
            ok, x = cap.read()
            if not ok: break
            pf[n].append(x)
    plan, rows = {}, {}
    for n in use:
        k0, frames = spec(n)[3], spec(n)[4]
        lo, hi = BAD[n][1] + 25, k0 + frames - 20
        rows[n] = (k0, lo, hi)
    diffs = {n: {} for n in use}
    for k in range(S.TOTAL):
        b = None
        for n, (k0, lo, hi) in rows.items():
            if k == k0 or lo <= k < hi:
                b = small(np.clip(base(k) + 0.5, 0, 255).astype(np.uint8)) if b is None else b
                diffs[n][k] = float(np.abs(b - small(pf[n][k - k0])).mean())   # whole frame: arms must match too
                # (weighting her face picked moments with her arms apart -> ghost hands; the sliding dissolve fixes the face)
    for n, (k0, lo, hi) in rows.items():
        out = min(range(lo, hi), key=lambda k: diffs[n][k])
        plan[n] = (k0, out - 9)
        log(n, f"in at {k0 / FPS:.2f} s (diff {diffs[n][k0]:.1f}), out at {out / FPS:.2f} s (diff {diffs[n][out]:.1f}; "
               f"median over the search {np.median(list(v for kk, v in diffs[n].items() if kk != k0)):.1f})")
    json.dump(plan, open("patch/plan.json", "w"))

    caps = {n: cv2.VideoCapture(f"song_{n}.mp4") for n in S.OFFSET}; pos = {n: 0 for n in caps}; last.clear()
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "832x1104", "-r", "25",
                            "-i", "-", "-i", "echo_full.wav", "-map", "0:v", "-map", "1:a",
                            "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=260.8:d=1.45",
                            "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k", "-shortest", "song_v2_raw.mp4"], stdin=subprocess.PIPE)
    for k in range(S.TOTAL):
        x = base(k)
        for n, (k0, j) in plan.items():
            if k0 <= k < j + 19:
                p = pf[n][k - k0].astype(np.float32)
                if k < k0 + 7:                                  # blend in (patch starts on this very frame)
                    w = (k - k0 + 1) / 8; x = (1 - w) * x + w * p
                elif k < j: x = p
                else: x = morph(p, x, (k - j + 1) / 20)         # dissolve out, sliding
        enc.stdin.write(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close(); enc.wait()
    log("built song_v2_raw.mp4")
    subprocess.run([PY, tool("flicker.py"), "eyes_start.png", "song_v2_raw.mp4", "song_v2_flicker.mp4"], stdout=subprocess.DEVNULL)
    log("built song_v2_flicker.mp4")
    subprocess.run([PY, tool("handcount.py"), "song_v2_raw.mp4", "5"], stderr=subprocess.DEVNULL)
    e = subprocess.run([PY, tool("eyecheck.py"), "song_v2_raw.mp4"], capture_output=True, text=True).stdout.strip().split("\n")[-1]
    log("eyes:", e)
    subprocess.run([PY, tool("lipcheck.py"), "song_v2_raw.mp4", "vocals_full_16k.wav", "words_full_clean.json", "song_v2"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists("song_v2_report.json"):
        r = json.load(open("song_v2_report.json"))
        shut = [c for c in r["checks"] if c["kind"] == "lips shut"]
        log(f"lips shut on p/b/m: {sum(c['lip_gap_vs_open'] < 0.3 for c in shut)} of {len(shut)}",
            [(d["seconds"], d["jaw_follows"]) for d in r["drift"]])
    log("PATCHDONE")


if __name__ == "__main__":
    main()
