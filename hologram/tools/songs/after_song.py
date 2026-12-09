"""The whole of "Just The Echo": render song.zip (three pieces), check each piece for specks and black frames,
re-render a bad piece with a new seed (up to twice), join the pieces with 1-second dissolves in two pauses,
put the song back on, fade in and out, add the candle flicker, check eyes and lips, copy to Videos.
Runs detached (setsid); writes song_run.log and ends with SONGDONE."""
import glob, json, os, shutil, subprocess, sys, time
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from songwork import WORK, tool; L = str(WORK)
APP = os.path.expanduser("~/pinokio/api/wan2gp/app")
V = os.path.expanduser("~/Videos/Glass shows")
PY = sys.executable
os.chdir(L)
sys.path.insert(0, L)
FPS, TOTAL = 25, 6557                      # the song is 262.27 s
OFFSET = {"P1": 0, "P2": 2163, "P3": 4403}  # first song frame of each piece
FRAMES = {"P1": 2253, "P2": 2333, "P3": 2173}
DISSOLVE = [(2193, "P1", "P2", 19), (4444, "P2", "P3", 19)]  # 87.72-88.48 s and 177.76-178.52 s: where her poses in the two pieces match best


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def render(tag):
    out = f"{L}/out_{tag}"; os.makedirs(out, exist_ok=True)
    log("render", tag, "start")
    with open(f"{L}/render_{tag}.log", "w") as f:
        subprocess.run(["venv/bin/python", tool("run_wgp.py"), "--process", f"{L}/{tag}.zip", "--output-dir", out],
                       cwd=APP, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    tail = open(f"{L}/render_{tag}.log", errors="replace").read().replace("\r", "\n")
    log("render", tag, "end;", [l for l in tail.split("\n") if "Queue completed" in l or "Error" in l][-3:])
    finals, prev, last = [], 0, None
    for v in sorted(glob.glob(out + "/*.mp4")):
        n = int(cv2.VideoCapture(v).get(cv2.CAP_PROP_FRAME_COUNT))
        if last and n <= prev: finals.append(last)
        prev, last = n, v
    if last: finals.append(last)
    return finals


def check(path):
    """Speck pixels per frame (white dots on the background; real specks ran 6,000-12,000, her arms and sleeves
    stay under 1,600) and near-black frames."""
    cap = cv2.VideoCapture(path); s, dark, n = [], 0, 0
    while True:
        ok, x = cap.read()
        if not ok: break
        g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY); bg = cv2.medianBlur(g, 7).astype(np.float32)
        m = (g.astype(np.float32) - bg > 40) & (g > 90); m[:, 250:600] = False
        s.append(int(m.sum())); dark += g.mean() < 12; n += 1
    s = np.array(s); bad = np.where(s > 3000)[0]
    return {"frames": n, "speck_max": int(s.max()), "speck_from": (round(bad[0] / FPS, 2) if len(bad) else None),
            "dark_frames": int(dark), "ok": bool(not len(bad) and dark < 5)}


def main():
    pieces, report = {}, {}
    if sys.argv[1:] == ["--join"]:   # pieces already rendered and saved as song_P1-3.mp4
        for name in ["P1", "P2", "P3"]:
            pieces[name] = f"song_{name}.mp4"; report[name] = check(pieces[name]); report[name]["seed"] = 777
            log(name, report[name])
        finals = []
    else:
        finals = render("song")
    if finals: log("finals", len(finals), "(want 4: warm + P1-P3)")
    for name, f in zip(["P1", "P2", "P3"], finals[1:4]):
        shutil.copy(f, f"song_{name}.mp4"); r = check(f"song_{name}.mp4"); r["seed"] = 777
        log(name, r); pieces[name] = f"song_{name}.mp4"; report[name] = r
    for name in ["P1", "P2", "P3"]:
        if name not in report:
            report[name] = {"ok": False, "frames": 0, "speck_max": 0, "seed": None}
    for seed in (1777, 2777):
        redo = [n for n in ["P1", "P2", "P3"] if not report[n]["ok"] or report[n]["frames"] != FRAMES[n]]
        if not redo: break
        log("re-render", redo, "with seed", seed)
        subprocess.run([PY, tool("build_song.py"), str(seed)] + redo, check=True, stdout=subprocess.DEVNULL)
        fin = render(f"song_{seed}")
        for name, f in zip(redo, fin[1:]):
            dst = f"song_{name}_{seed}.mp4"; shutil.copy(f, dst); r = check(dst); r["seed"] = seed
            log(name, "seed", seed, r)
            have = name in pieces and report[name]["frames"] == FRAMES[name]
            if r["frames"] == FRAMES[name] and (not have or r["ok"] or (not report[name]["ok"] and r["speck_max"] < report[name]["speck_max"])):
                pieces[name], report[name] = dst, r
    json.dump(report, open("song_pieces.json", "w"), indent=1)
    if any(n not in pieces or report[n]["frames"] != FRAMES[n] for n in FRAMES):
        log("a piece is missing or short, not joining:", report); log("SONGDONE"); return

    # join: song frame k comes from the piece that covers it, blended across the two dissolves
    caps = {n: cv2.VideoCapture(p) for n, p in pieces.items()}
    pos = {n: 0 for n in caps}

    def frame(n, i):
        while pos[n] <= i:
            ok, x = caps[n].read(); pos[n] += 1
            frame.last[n] = x
        return frame.last[n]
    frame.last = {}
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "832x1104", "-r", "25",
                            "-i", "-", "-i", "echo_full.wav", "-map", "0:v", "-map", "1:a",
                            "-vf", "fade=t=in:st=0:d=1,fade=t=out:st=260.8:d=1.45",
                            "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k", "-shortest", "song_raw.mp4"], stdin=subprocess.PIPE)
    for k in range(TOTAL):
        cur = "P1" if k < DISSOLVE[0][0] else "P2" if k < DISSOLVE[1][0] else "P3"
        x = frame(cur, k - OFFSET[cur]).astype(np.float32)
        for start, a, b, n in DISSOLVE:
            if start <= k < start + n:
                w = (k - start + 1) / (n + 1)
                x = (1 - w) * frame(a, k - OFFSET[a]).astype(np.float32) + w * frame(b, k - OFFSET[b]).astype(np.float32)
        enc.stdin.write(np.clip(x + 0.5, 0, 255).astype(np.uint8).tobytes())
    enc.stdin.close(); enc.wait()
    log("joined song_raw.mp4", subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                               "song_raw.mp4"], capture_output=True, text=True).stdout.strip(), "s")
    subprocess.run([PY, tool("flicker.py"), "eyes_start.png", "song_raw.mp4", "song_flicker.mp4"], stdout=subprocess.DEVNULL)
    shutil.copy("song_flicker.mp4", f"{V}/Genesis velvet - Just The Echo - whole song.mp4")
    log("copied to Videos: Genesis velvet - Just The Echo - whole song.mp4")
    e = subprocess.run([PY, tool("eyecheck.py"), "song_raw.mp4"], capture_output=True, text=True).stdout.strip().split("\n")[-1]
    log("eyes:", e)
    subprocess.run([PY, tool("lipcheck.py"), "song_raw.mp4", "vocals_full_16k.wav", "words_full_clean.json", "song"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if os.path.exists("song_report.json"):
        r = json.load(open("song_report.json"))
        log("lips:", r.get("open_lip_gap_median"), [(d["seconds"], d["jaw_follows"], d["lips_follow"]) for d in r["drift"]])
        shut = [c for c in r["checks"] if c["kind"] == "lips shut"]
        log(f"lips shut on p/b/m: {sum(c['lip_gap_vs_open'] < 0.3 for c in shut)} of {len(shut)}")
    log("pieces:", json.dumps(report))
    log("SONGDONE")


if __name__ == "__main__":
    main()
