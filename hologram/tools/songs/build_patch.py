"""Patches for the whole song after Donny's review (Dec 9): re-render only the stretches with hiccups.
  A   1:35-1:38  a white puff by her right hand        P2 windows 3-6   (song 92.92-106.24 s)
  BC  2:26-2:28 and 2:39-2:45  a third hand            P2 windows 18-27 (song 140.92-173.44 s)
  D   3:10-3:14  a third hand                          P3 windows 4-8   (song 185.72-202.24 s)
Each patch starts from the song's own frame at its first window, so it cuts in where she already is, and keeps that
window's lines and song timing; only the seed changes. --one-hand adds "Only her left hand holds the stand." to every line.
usage: build_patch.py seed [--one-hand] [patch names...]   -> patch_<seed>[_1h].zip"""
import copy, json, subprocess, sys, zipfile
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import build_song as bs
import lines_justtheecho as bn

FPS = 25
OFFSET = {"P1": 0, "P2": 2163, "P3": 4403}
PATCH = {"A": ("P2", 3, 6), "BC": ("P2", 18, 27), "D": ("P3", 4, 8)}
ONE_HAND = " Only her left hand holds the stand."


def spec(name):
    """piece, first window, last window, first song frame, frame count"""
    piece, w0, w1 = PATCH[name]
    return piece, w0, w1, OFFSET[piece] + 80 * (w0 - 1), 93 + 80 * (w1 - w0)


if __name__ == "__main__":
    args = sys.argv[1:]
    seed = int(args.pop(0)); one = "--one-hand" in args
    names = [a for a in args if a != "--one-hand"] or list(PATCH)
    tmpl = json.load(open("queue_next.json"))
    warm = copy.deepcopy(tmpl[0]); warm["params"]["seed"] = seed
    tasks, files = [warm], {"eyes_start.png": "eyes_start.png", "drive_warm.wav": "drive_warm.wav"}
    for name in names:
        piece, w0, w1, k0, frames = spec(name)
        start = f"patch/start_{name}.png"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", f"song_{piece}.mp4", "-vf",
                        f"select=eq(n\\,{k0 - OFFSET[piece]})", "-frames:v", "1", start], check=True)
        lines = bs.PIECES[piece][2][w0 - 1:w1]
        if one:
            lines = [l.replace(bn.TAIL, ONE_HAND + bn.TAIL) for l in lines]
            assert all(ONE_HAND in l for l in lines)
        bs.cut("drive_vocals.wav", f"patch/drive_{name}.wav", k0 / FPS, k0 / FPS + frames / FPS + 0.2)
        t = copy.deepcopy(tmpl[6])
        t["params"].update(prompt="\n".join(lines), video_length=frames, audio_guide=f"drive_patch_{name}.wav", seed=seed,
                           image_start=f"start_patch_{name}.png", image_refs=[f"start_patch_{name}.png"],
                           multi_prompts_gen_type="W")
        tasks.append(t)
        files[f"start_patch_{name}.png"] = start; files[f"drive_patch_{name}.wav"] = f"patch/drive_{name}.wav"
        print(name, f"{piece} windows {w0}-{w1}, song {k0 / FPS:.2f}-{(k0 + frames) / FPS:.2f} s, {frames} frames, seed {seed}"
              + (", one hand" if one else ""))
    for i, t in enumerate(tasks):
        t["id"] = i + 1
    tag = f"patch_{seed}" + ("_1h" if one else "")
    json.dump(tasks, open(f"queue_{tag}.json", "w"), indent=1)
    with zipfile.ZipFile(f"{tag}.zip", "w") as z:
        z.write(f"queue_{tag}.json", "queue.json")
        for arc, src in sorted(files.items()):
            z.write(src, arc)
    print("wrote", f"{tag}.zip", [t["params"]["video_length"] for t in tasks])
