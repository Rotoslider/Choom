"""Song v5 = v4 with the 3:20.9 join (patch D back to the song) re-blended with her face lined up first (facemorph.py):
in v4 her head sat at a different tilt in the two takes and her face showed twice (Donny, Dec 9). Every other join is
exactly v4's. Writes song_v5_raw.mp4 / song_v5_flicker.mp4, then hands, eyes, lips. Log ends with V5DONE."""
import json, os, subprocess, sys
import cv2
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from songwork import WORK, tool; L = str(WORK)
os.chdir(L); sys.path.insert(0, L)
from after_patch import morph, log, PY
from facemorph import morph_face
import splice_v3 as V
TOTAL, N = V.TOTAL, V.N
plan = [tuple(p) for p in json.load(open("patch/plan_v4.json"))]
FACE = (5023, "D", "P3")
assert FACE in plan, plan
caps = {n: cv2.VideoCapture(V.SRC[n][0]) for n in V.SRC}; pos = {n: 0 for n in V.SRC}; last = {}
def frame(n, k):
    i = k - V.SRC[n][1]
    while pos[n] <= i:
        last[n] = caps[n].read()[1]; pos[n] += 1
    return last[n].astype(np.float32)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "832x1104", "-r", "25",
                        "-i", "-", "-i", "echo_full.wav", "-map", "0:v", "-map", "1:a",
                        "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=260.8:d=1.45",
                        "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                        "-c:a", "aac", "-b:a", "192k", "-shortest", "song_v5_raw.mp4"], stdin=subprocess.PIPE)
cur, lined = "P1", 0
for k in range(TOTAL):
    x = None
    for s, f, t in plan:
        if s <= k < s + N:
            if (s, f, t) == FACE:
                x, ok = morph_face(frame(f, k), frame(t, k), (k - s + 1) / (N + 1)); lined += ok
            else:
                x = morph(frame(f, k), frame(t, k), (k - s + 1) / (N + 1))
        elif k == s + N:
            cur = t
    if x is None:
        x = frame(cur, k)
    enc.stdin.write(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes())
enc.stdin.close(); enc.wait()
log(f"built song_v5_raw.mp4 (face lined up in {lined} of {N} frames of the 3:20.9 join)")
subprocess.run([PY, tool("flicker.py"), "eyes_start.png", "song_v5_raw.mp4", "song_v5_flicker.mp4"], stdout=subprocess.DEVNULL)
log("built song_v5_flicker.mp4")
subprocess.run([PY, tool("handcount.py"), "song_v5_raw.mp4", "5"], stderr=subprocess.DEVNULL)
subprocess.run([PY, tool("lipcheck.py"), "song_v5_raw.mp4", "vocals_full_16k.wav", "words_full_clean.json", "song_v5"],
               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
if os.path.exists("song_v5_report.json"):
    r = json.load(open("song_v5_report.json")); shut = [c for c in r["checks"] if c["kind"] == "lips shut"]
    log(f"lips shut on p/b/m: {sum(c['lip_gap_vs_open'] < 0.3 for c in shut)} of {len(shut)}")
log("V5DONE")
