"""Song v3: the same pieces and patches as v2, joined better (Donny's notes on v2, Dec 9: two hands blending at 2:20,
small glitches at 2:58, 3:06, 3:21).
Every join (the two piece joins and each patch's way in and way out) is a 19-frame sliding dissolve, placed where the
two takes agree best over the WHOLE dissolve, both her face (mouth, glasses) and her arms. A single matching frame
isn't enough: at 2:20 her hand was rising in the song and falling in the patch. Ways in start at least 10 frames into
a patch, because a patch starts from a still picture and barely moves for its first frames (the hitch at 3:06).
Writes song_v4_raw.mp4 and song_v4_flicker.mp4, then hands, eyes and lips checks. Log ends with V4DONE."""
import json, os, subprocess, sys
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from songwork import WORK, tool; L = str(WORK)
os.chdir(L); sys.path.insert(0, L)
from after_patch import morph, small, log, PY

TOTAL, N = 6557, 19
SRC = {"P1": ("song_P1.mp4", 0), "P2": ("song_P2.mp4", 2163), "P3": ("song_P3.mp4", 4403)}
best = json.load(open("patch/patches.json"))
SRC.update({"A": (best["A"]["file"], 2323), "BC": (best["BC"]["file"], 3523), "D": (best["D"]["file"], 4643)})
# (name, from, to, first allowed start, last allowed start): the dissolve runs start .. start+18
JOINS = [("1:27 piece join", "P1", "P2", 2173, 2234),
         ("1:33 patch in", "P2", "A", 2333, 2350), ("1:43 patch out", "A", "P2", 2475, 2636),
         ("2:21 patch in", "P2", "BC", 3533, 3615), ("2:46 patch out", "BC", "P2", 4125, 4316),
         ("2:58 piece join", "P2", "P3", 4413, 4477),
         ("3:06 patch in", "P3", "D", 4653, 4725), ("3:21 patch out", "D", "P3", 4870, 5036)]


def load_small(name):
    cap, out = cv2.VideoCapture(SRC[name][0]), []
    while True:
        ok, x = cap.read()
        if not ok: break
        out.append(small(x))
    return out


def main():
    sm = {n: load_small(n) for n in SRC}
    log("frames", {n: len(v) for n, v in sm.items()})
    at = lambda n, k: sm[n][k - SRC[n][1]]
    whole = lambda a, b: float(np.abs(a - b).mean())
    face = lambda a, b: float(np.abs(a[5:90, 70:140] - b[5:90, 70:140]).mean())
    arms = lambda a, b: float(np.abs(a[110:250, :] - b[110:250, :]).mean())   # arms AND her hands on the stand (3:19 in v3)
    # typical sizes, to weigh face and whole frame equally
    ref = [(whole(at(f, k), at(t, k)), face(at(f, k), at(t, k)), arms(at(f, k), at(t, k)))
           for _, f, t, lo, hi in JOINS for k in range(lo, hi + N)]
    mw, mf, ma = (np.median([r[i] for r in ref]) for i in range(3))
    plan = []
    keep = {}
    if "--only" in sys.argv:   # re-place one join, keep the others where v3 put them (Donny passed them)
        only = sys.argv[sys.argv.index("--only") + 1]
        keep = {j[0]: p for j, p in zip(JOINS, json.load(open("patch/plan_v3_first.json"))) if j[0] != only}
    for name, f, t, lo, hi in JOINS:
        if name in keep:
            plan.append(tuple(keep[name])); log(f"{name}: kept at {keep[name][0] / 25:.2f} s"); continue
        per = {k: (whole(at(f, k), at(t, k)) / mw, face(at(f, k), at(t, k)) / mf, arms(at(f, k), at(t, k)) / ma)
               for k in range(lo, hi + N)}
        # the worst moment in the dissolve counts too: one bad stretch of arms is what shows
        score = {s: float(np.mean([sum(per[k]) for k in range(s, s + N)]) + 0.5 * max(per[k][2] for k in range(s, s + N)))
                 for s in range(lo, hi + 1)}
        s = min(score, key=score.get)
        plan.append((s, f, t))
        log(f"{name}: dissolve {s / 25:.2f}-{(s + N) / 25:.2f} s, score {score[s]:.2f} (median {np.median(list(score.values())):.2f})")
    json.dump(plan, open("patch/plan_v4.json", "w"))
    if "--plan" in sys.argv: return
    del sm

    caps = {n: cv2.VideoCapture(SRC[n][0]) for n in SRC}; pos = {n: 0 for n in SRC}; last = {}

    def frame(n, k):
        i = k - SRC[n][1]
        while pos[n] <= i:
            last[n] = caps[n].read()[1]; pos[n] += 1
        return last[n].astype(np.float32)

    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "832x1104", "-r", "25",
                            "-i", "-", "-i", "echo_full.wav", "-map", "0:v", "-map", "1:a",
                            "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=260.8:d=1.45",
                            "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k", "-shortest", "song_v4_raw.mp4"], stdin=subprocess.PIPE)
    cur = "P1"
    for k in range(TOTAL):
        x = None
        for s, f, t in plan:
            if s <= k < s + N:
                x = morph(frame(f, k), frame(t, k), (k - s + 1) / (N + 1))
            elif k == s + N:
                cur = t
        if x is None:
            x = frame(cur, k)
        enc.stdin.write(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close(); enc.wait()
    log("built song_v4_raw.mp4")
    subprocess.run([PY, tool("flicker.py"), "eyes_start.png", "song_v4_raw.mp4", "song_v4_flicker.mp4"], stdout=subprocess.DEVNULL)
    log("built song_v4_flicker.mp4")
    subprocess.run([PY, tool("handcount.py"), "song_v4_raw.mp4", "5"], stderr=subprocess.DEVNULL)
    e = subprocess.run([PY, tool("eyecheck.py"), "song_v4_raw.mp4"], capture_output=True, text=True).stdout.strip().split("\n")[-1]
    log("eyes:", e[:120])
    subprocess.run([PY, tool("lipcheck.py"), "song_v4_raw.mp4", "vocals_full_16k.wav", "words_full_clean.json", "song_v4"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists("song_v4_report.json"):
        r = json.load(open("song_v4_report.json"))
        shut = [c for c in r["checks"] if c["kind"] == "lips shut"]
        log(f"lips shut on p/b/m: {sum(c['lip_gap_vs_open'] < 0.3 for c in shut)} of {len(shut)}")
    log("V4DONE")


if __name__ == "__main__":
    main()
