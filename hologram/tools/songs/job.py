#!/usr/bin/env python3
"""One song for the glass, from the song list to a finished, checked video for Donny's morning review (Dec 2026).
What each stage does and why is in README.md; this runs them in order, each picking up where it stopped.

    job.py new <song id> [--outfit velvet] [--views stool,crooner,piano] [--voice song|her]
                                                (a view per ~90-s piece from that outfit's start pictures,
                                                 songs/pictures/<outfit>/set.json, least used unless --views;
                                                 the singer's own voice unless --voice her)
    job.py new <song id> --picture START.png --wearing "a midnight blue velvet off-the-shoulder gown with long sleeves"
    job.py run <song id> [--only STAGE] [--test SECONDS]
    job.py status <song id>
    job.py approve <song id>        (after Donny's review: onto the glass)

Stages: audio (vocals, her voice, the mix, the drive track), words, lines, render, hands (patches), join, finish.
The song id is its key in songs/catalog.json. --test renders only that many seconds from the first sung line, in
short pieces, to try the whole chain cheaply (its files go in songs/<id>_test). A whole song renders for ~5 hours:
start it with `setsid nohup ... &`; it logs to songs/<id>/job.log. Run with hologram/.venv-songs/bin/python.
"""
import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import cv2
import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
HOLO = HERE.parents[1]
sys.path.insert(0, str(HOLO / "studio"))
sys.path.insert(0, str(HERE))
from config import CLIPS, SHEETS, WORKSPACE  # noqa: E402
import lines as L  # noqa: E402

SONGS = WORKSPACE / "songs"
HOME = Path.home()
WAN = HOME / "pinokio/api/wan2gp/app"
WAN_PY = WAN / "venv/bin/python"
SEED = HOME / "projects/seed-vc"
SEED_PY = SEED / ".venv/bin/python"
EARS_PY = HOLO / ".venv-ears/bin/python"
FORGE_PY = HOME / "pinokio/api/forge-neo/app/venv/bin/python"
VIDEOS = HOME / "Videos/Glass shows"
FPS, PIECE, OVERLAP = 25, 2253, 90          # pieces of 28 windows (~90 s), overlapping 3.6 s
STAGES = ["audio", "words", "lines", "render", "hands", "join", "finish"]
SR = 44100


# ---------------------------------------------------------------- the job's state

class Job:
    def __init__(self, sid, test=None):
        self.sid, self.test = sid, test
        self.dir = SONGS / (f"{sid}_test" if test else sid)
        self.file = self.dir / "job.json"
        self.s = json.loads(self.file.read_text()) if self.file.exists() else {}

    def save(self):
        part = self.file.with_suffix(".part")
        part.write_text(json.dumps(self.s, indent=1, ensure_ascii=False))
        os.replace(part, self.file)

    def p(self, name):
        return self.dir / name

    def log(self, *a):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + " ".join(str(x) for x in a)
        print(line, flush=True)
        with open(self.p("job.log"), "a") as f:
            f.write(line + "\n")

    def done(self, stage, **info):
        self.s.setdefault("stages", {})[stage] = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), **info}
        self.save()


def run(job, cmd, cwd=None, logname=None):
    """A tool in its own Python, its output to a log of its own in the song's folder."""
    out = open(job.p(logname or "tools.log"), "a")
    job.log("run:", " ".join(str(c) for c in cmd)[:220])
    r = subprocess.run([str(c) for c in cmd], cwd=str(cwd) if cwd else None, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f"{Path(str(cmd[1])).name} failed ({r.returncode}); see {logname or 'tools.log'}")


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def read(path):
    y, sr = sf.read(str(path), always_2d=True)
    assert sr == SR, (path, sr)
    return y


def write(path, y):
    sf.write(str(path), np.asarray(y, np.float32), SR, subtype="PCM_16")


def rms(x):
    return float(np.sqrt(np.mean(np.square(x)) + 1e-12))


# ---------------------------------------------------------------- audio: vocals, her voice, the mix

def centre(vocals):
    """The lead voice: what sits in the centre of the stereo vocals (backing singers are spread wide)."""
    from scipy.signal import istft, stft
    left, right = vocals[:, 0], vocals[:, 1 if vocals.shape[1] > 1 else 0]
    _, _, sl = stft(left, SR, nperseg=2048, noverlap=1536)
    _, _, sr_ = stft(right, SR, nperseg=2048, noverlap=1536)
    sim = 2 * np.abs(sl * np.conj(sr_)) / (np.abs(sl) ** 2 + np.abs(sr_) ** 2 + 1e-12)
    bal = np.abs(np.abs(sl) - np.abs(sr_)) / (np.abs(sl) + np.abs(sr_) + 1e-12)
    mask = np.clip((sim - 0.75) / 0.2, 0, 1) * np.clip(1 - bal / 0.3, 0, 1)
    _, mid = istft((sl + sr_) / 2 * mask, SR, nperseg=2048, noverlap=1536)
    return mid[:len(left)]


SEP = HERE.parents[1] / ".venv-sep/bin/audio-separator"
SEP_MODEL = "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"


def alone(lead_m, back_m, step=0.02, quiet=-45.0, loud=-40.0, least=0.2, fade=0.06):
    """A gain per sample: 0 where the backing singers sing alone (the model's lead silent, its backing stem not),
    1 everywhere else, with short fades. Stretches under 0.2 s are left alone."""
    n = int(step * SR)
    lv = lambda x: 20 * np.log10(np.array([rms(x[i:i + n]) for i in range(0, len(x), n)]) + 1e-9)  # noqa: E731
    mute = (lv(lead_m) < quiet) & (lv(back_m) > loud)
    i, runs = 0, []
    while i < len(mute):
        if mute[i]:
            j = i
            while j < len(mute) and mute[j]:
                j += 1
            if (j - i) * step >= least:
                runs.append((i * step, j * step))
            else:
                mute[i:j] = False
            i = j
        else:
            i += 1
    g = 1.0 - np.repeat(mute.astype(float), n)[:len(lead_m)]
    g = np.pad(g, (0, len(lead_m) - len(g)), constant_values=1.0)
    k = max(1, int(fade * SR))
    return np.convolve(g, np.ones(k) / k, mode="same"), runs


def lead_and_backing(job, vocals):
    """(lead, backing singers) of the separated vocals. The lead is the centre of the stereo vocals, as before, made
    silent where the backing singers sing alone. Those spots come from a model made to split lead from backing
    vocals (as for karaoke tracks; README, "Backing singers"); without its tool, the centre alone.
    Dec 11 (Soft As The Night): the centre kept the backing singers' echoes ("as the night", "feels easy"), so she
    mouthed them and their words went into her lines. The model's own lead was tried as her lip track and was too
    eager: where the backing singers join the lead it took her word endings away too (Donny: "a lot of the lead
    vocals are cut short"), so it only says where they sing alone."""
    lead = centre(vocals)
    try:
        if not SEP.exists():
            raise RuntimeError(f"{SEP} is not installed")
        out = job.p("sep")
        run(job, [SEP, job.p("vocals.wav"), "-m", SEP_MODEL, "--model_file_dir", SONGS / "models_sep", "--output_dir", out,
                  "--output_format", "WAV"], logname="sep.log")
        ml = read(next(out.glob("*(Vocals)*.wav"))).mean(1)
        n = min(len(ml), len(lead))
        ml = np.pad(ml[:n], (0, len(lead) - n))
        g, runs = alone(ml, vocals.mean(1) - ml)
        lead = lead * g
        job.log(f"backing singers alone in {len(runs)} spots, {sum(b - a for a, b in runs):.1f} s; her lips rest there:",
                " ".join(f"{a:.1f}-{b:.1f}" for a, b in runs)[:900])
    except Exception as e:
        job.log(f"the lead/backing model did not run ({e}); the centre of the stereo vocals as it is")
    return lead, vocals - lead[:, None]


def gate(x, db=-45, block=0.05):
    """50-ms blocks quieter than -45 dBFS go silent (smoothed), so faint leaks don't move her lips."""
    blk = int(block * SR)
    lv = np.array([rms(x[i:i + blk]) for i in range(0, len(x), blk)])
    g = np.convolve((20 * np.log10(lv) > db).astype(float), np.ones(3) / 3, mode="same")
    return x * np.repeat(g, blk)[:len(x)]


def follow(her, his, slack_db=3.0, floor_db=-50.0, step=0.02):
    """Her converted voice is never louder than his lead at that moment (plus a little slack), and goes silent where
    he is silent. Between his lines there is only his reverb tail (and a little band bleed), and the converter
    sings into it: in the first test (Then You Left, Dec 9) it rose 14 dB over his tail and bent an octave, an
    extra sound "like a whammy bar" between his lines."""
    n = int(step * SR)
    fr = lambda x: np.array([rms(x[i:i + n]) for i in range(0, len(x), n)])  # noqa: E731
    eh, es = fr(her), fr(his)
    g = np.minimum(1.0, es * 10 ** (slack_db / 20) / np.maximum(eh, 1e-9))
    g[20 * np.log10(es + 1e-12) < floor_db] = 0.0
    g = np.minimum(g, np.convolve(g, np.ones(3) / 3, mode="same"))  # close quickly, open over a few steps
    return her * np.interp(np.arange(len(her)), np.arange(len(g)) * n + n / 2, g)


def clearer(x, mix):
    """Donny's "clearer mix" (Dec 9): a lift where consonants live, gentle compression, and a short reverb."""
    from scipy.signal import butter, fftconvolve, sosfilt
    sos = butter(2, mix["presence_hz"], btype="bandpass", fs=SR, output="sos")
    y = x + (10 ** (mix["presence_db"] / 20) - 1) * sosfilt(sos, x)
    c = mix["compress"]
    env = np.sqrt(np.convolve(y ** 2, np.ones(int(c["window_s"] * SR)) / int(c["window_s"] * SR), "same")) + 1e-9
    y = y * np.where(env > c["threshold"], (c["threshold"] + (env - c["threshold"]) / c["ratio"]) / env, 1.0)
    rv = mix["reverb"]
    n = int(rv["seconds"] * SR)
    ir = np.random.default_rng(7).standard_normal(n) * np.exp(-np.arange(n) / SR * 6.9 / rv["seconds"])
    ir[:int(0.02 * SR)] *= np.linspace(0, 1, int(0.02 * SR))
    ir /= np.sqrt(np.sum(ir ** 2))
    wet = fftconvolve(y, ir)[:len(y)]
    return (1 - rv["wet"]) * y + rv["wet"] * wet * (rms(y) / max(1e-9, rms(wet)))


def stage_audio(job):
    e = job.s["song"]
    voice = json.loads((SONGS / "voice/genesis.json").read_text())
    own = job.s.get("voice", "song") == "song"  # Donny, Dec 9: her converted voice isn't ready; the singer's own for now
    start = 0.0
    if job.test:
        start = max(0.0, e.get("first_sung", 0) - 1.0)
    ffmpeg("-ss", f"{start:.2f}", *(["-t", job.test] if job.test else []), "-i", Path(e["folder"]) / e["file"], "-ar", SR, "-ac", 2, job.p("song.wav"))
    code = ("import sys,os; sys.path.insert(0, os.getcwd()); from preprocessing import extract_vocals as e; "
            f"e.extract_vocal_and_background_stems({str(job.p('song.wav'))!r}, {str(job.p('vocals.wav'))!r}, {str(job.p('band.wav'))!r}); e.release()")
    run(job, [WAN_PY, "-c", code], cwd=WAN)
    vocals, band = read(job.p("vocals.wav")), read(job.p("band.wav"))
    lead, back = lead_and_backing(job, vocals)
    write(job.p("lead.wav"), lead)
    ffmpeg("-i", job.p("lead.wav"), "-ac", 1, "-ar", 16000, job.p("lead_16k.wav"))
    if own:
        # The song as it is, and her lips driven by the singer's lead (apart from the backing singers), gated so
        # faint leaks don't move them.
        shutil.copy(job.p("song.wav"), job.p("mix.wav"))
        drive = gate(lead)
        write(job.p("drive.wav"), drive / max(1e-9, np.abs(drive).max()) * 0.9)
        shutil.copy(job.p("lead_16k.wav"), job.p("her_16k.wav"))
        return job.done("audio", seconds=round(len(band) / SR, 2), voice="song", start=start)
    shift = voice["semitones"]["man" if "octave" in (e.get("by") or "") else "woman"]
    sv = voice["seedvc"]
    run(job, [SEED_PY, "inference.py", "--source", job.p("lead.wav"), "--target", SONGS / "voice" / voice["reference"],
              "--output", job.p("seedvc"), "--diffusion-steps", sv["diffusion_steps"], "--f0-condition", "True",
              "--auto-f0-adjust", "False", "--semi-tone-shift", shift, "--inference-cfg-rate", sv["inference_cfg_rate"], "--fp16", "True"],
        cwd=SEED, logname="seedvc.log")
    conv, csr = sf.read(str(next(job.p("seedvc").glob("vc_lead_*.wav"))), always_2d=True)
    conv = conv.mean(1)
    if csr != SR:
        import librosa
        conv = librosa.resample(conv, orig_sr=csr, target_sr=SR)
    conv = np.pad(conv, (0, max(0, len(lead) - len(conv))))[:len(lead)]
    sung = np.abs(lead) > 0.02
    her = conv * (rms(lead[sung]) / max(1e-9, rms(conv[sung]))) if sung.any() else conv
    her = follow(her, lead)
    write(job.p("her_lead.wav"), her)
    lead_mix = clearer(her, voice["mix"]) * 10 ** (voice["mix"]["lead_gain_db"] / 20)
    mix = band + back + lead_mix[:, None]
    mix *= min(1.0, 0.97 / np.abs(mix).max())
    write(job.p("mix.wav"), mix)
    drive = gate(her)
    write(job.p("drive.wav"), drive / max(1e-9, np.abs(drive).max()) * 0.9)
    ffmpeg("-i", job.p("her_lead.wav"), "-ac", 1, "-ar", 16000, job.p("her_16k.wav"))
    job.done("audio", seconds=round(len(mix) / SR, 2), voice="her", shift=shift, start=start)


# ---------------------------------------------------------------- words, from the original lead (clearer words, same times)

WORDS = r'''
import json, sys, wave, numpy as np
from faster_whisper import WhisperModel
src, out = sys.argv[1], sys.argv[2]
with wave.open(src) as w:
    a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
m = WhisperModel("large-v3", device="cuda", compute_type="float16")
def heard(**kw):
    segs, _ = m.transcribe(a, language="en", beam_size=5, word_timestamps=True, **kw)
    return [{"w": x.word.strip(), "start": round(x.start, 2), "end": round(x.end, 2), "p": round(x.probability, 2)} for s in segs for x in (s.words or [])]
# Two passes. With the speech detector on (the only pass until Dec 13), whole sung lines went unheard and the
# first word of a line was timed onto the end of the line before: Say It Slow lost "Every word feels out of
# place", "Your eyes shine like summer rain" and five more, and Donny found most subtitle lines missing their
# first or last word. Without it the lines and their times are right, but a stretch can go missing (141-156 s
# there). So: the pass without the detector, and what only the other pass heard (two words or more together,
# a second or more from any word of the first) fills its holes.
words = heard(vad_filter=False, condition_on_previous_text=False)
fill = [x for x in heard(vad_filter=True) if all(x["end"] < w["start"] - 1.0 or x["start"] > w["end"] + 1.0 for w in words)]
runs = []
for x in fill:
    if runs and x["start"] - runs[-1][-1]["end"] <= 1.5:
        runs[-1].append(x)
    else:
        runs.append([x])
words = sorted(words + [x for r in runs if len(r) >= 2 for x in r], key=lambda x: x["start"])
json.dump(words, open(out, "w"))
print(len(words), "words")
'''


def stage_words(job):
    job.p("whisper_words.py").write_text(WORDS)
    run(job, [EARS_PY, job.p("whisper_words.py"), job.p("lead_16k.wav"), job.p("words_raw.json")], logname="words.log")
    raw = json.loads(job.p("words_raw.json").read_text())
    # Whisper's slips on sung lines: zero-length words (a repeated chorus it "heard" over backing singers) and
    # words it barely believes.
    words = [w for w in raw if w["end"] - w["start"] >= 0.05 and w["p"] >= 0.05 and w["w"].lower() not in ("thank you.",)]
    job.p("words.json").write_text(json.dumps(words))
    job.done("words", words=len(words), dropped=len(raw) - len(words))


# ---------------------------------------------------------------- the pieces and her lines

def plan_pieces(frames, test=False, words=()):
    """Pieces of about 70 s (at most 28 windows, ~90 s; they overlap by 3.6 s), evenly split, then each seam slid up to
    8 s onto the longest pause between sung words near it (a change of view between pieces goes in that pause), as far
    as every piece still fits. 70 s rather than 90 leaves the seams room to move, and gives a 4-minute song four views."""
    size, overlap = (253, 90) if test else (PIECE, OVERLAP)
    win = lambda n: 93 + 80 * max(0, math.ceil((n - 93) / 80))  # noqa: E731  (whole windows)
    target = size if test else int(size * 0.78)
    n = 1 if frames <= size else math.ceil((frames - overlap) / (target - overlap))
    ts = sorted(t for w in words for t in (w["start"], w["end"]))
    pieces, start = {}, 0
    for i in range(1, n):
        rem = n - i + 1
        ideal = start + (frames - start) / rem
        lo = max(ideal - 8 * FPS, frames - ((rem - 1) * (size - overlap) + overlap) + overlap / 2, start + 93)
        hi = min(ideal + 8 * FPS, start + size - overlap / 2)
        best, c = 0.0, ideal
        for a, b in zip(ts, ts[1:]):
            mid = (a + b) / 2 * FPS
            if lo <= mid <= hi and b - a >= 0.6 and not any(w["start"] < b and w["end"] > a for w in words):
                # the longest pause wins; nearer the even split breaks a near-tie
                score = (b - a) - abs(mid - ideal) / (8 * FPS) * 0.3
                if score > best:
                    best, c = score, mid
        c = int(round(c))
        pieces[f"P{i}"] = (start, min(size, win(c + overlap // 2 - start)))
        start = c - overlap // 2
    pieces[f"P{n}"] = (start, win(frames - start))
    return pieces


def loudness(path, step=0.1):
    y = read(path).mean(1)
    n = int(step * SR)
    lv = np.array([rms(y[i:i + n]) for i in range(0, len(y), n)])
    return np.where(20 * np.log10(lv + 1e-12) > -45, lv, 0.0)


def pick_views(job, names):
    """{piece: {"pose", "picture"}}: from the outfit's start pictures (songs/pictures/<outfit>/set.json), the ones used
    least, never the same view twice in a row (Donny, Dec 9: a view per piece, with a dissolve between). A job made
    with --picture keeps that one picture (standing) for every piece."""
    if not job.s.get("outfit"):
        return {k: {"pose": job.s.get("pose", "standing"), "picture": job.s["picture"]} for k in names}
    sdir = SONGS / "pictures" / job.s["outfit"]
    st = json.loads((sdir / "set.json").read_text())
    wanted = job.s.get("views_wanted") or []
    # Dec 12 (Donny: three songs looked like "the same thing with different music"): with more views than
    # pieces, a song takes the views she has sung in least in ANY of her stage clothes, so a new outfit doesn't
    # start over with the same five. A view marked "new" in views.json hasn't been through a test song yet and
    # is only used when --views names it (a short test first: `new <id> --test 36 --views ...`).
    try:
        untried = {v for v, info in json.loads((HERE / "views.json").read_text()).items() if info.get("new")}
    except (OSError, ValueError):
        untried = set()
    everywhere = {}
    for f in (SONGS / "pictures").glob("*/set.json"):
        try:
            other = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if other.get("choom") == st.get("choom"):
            for p, u in other.get("used", {}).items():
                everywhere[p] = everywhere.get(p, 0) + len([x for x in u if x != job.sid])
    out, last = {}, None
    for i, k in enumerate(names):
        if i < len(wanted) and wanted[i] in st["pictures"]:
            pose = wanted[i]
        else:
            # "middle_only" views (side-on, Donny Dec 9: not for a whole song) never open or close a song, or carry it.
            ok = [p for p in st["pictures"] if p != last and not (i in (0, len(names) - 1) and p in st.get("middle_only", []))]
            ok = [p for p in ok if p not in untried] or ok
            pose = min(ok, key=lambda p: (sum(v["pose"] == p for v in out.values()), everywhere.get(p, 0),
                                          len(st["used"].get(p, [])), list(st["pictures"]).index(p)))
        out[k] = {"pose": pose, "picture": str(sdir / st["pictures"][pose])}
        last = pose
    if not job.test:
        st["used"] = {p: [x for x in u if x != job.sid] for p, u in st["used"].items()}  # picked again: once
        for v in out.values():
            if job.sid not in st["used"].setdefault(v["pose"], []):
                st["used"][v["pose"]].append(job.sid)
        (sdir / "set.json").write_text(json.dumps(st, indent=1))
    return out


def stage_lines(job):
    frames = int(round(job.s["stages"]["audio"]["seconds"] * FPS))
    words = json.loads(job.p("words.json").read_text())
    pieces = plan_pieces(frames, bool(job.test), words)
    if not isinstance(job.s.get("views"), dict) or set(job.s["views"]) != set(pieces):
        job.s["views"] = pick_views(job, list(pieces))
    job.log("views:", {k: v["pose"] for k, v in job.s["views"].items()})
    song = L.Song(words, loudness(job.p("drive.wav")))
    lines = L.write(song, pieces, job.s["wearing"], job.s["song"].get("about", ""), seed=sum(map(ord, job.sid)),
                    poses={k: v["pose"] for k, v in job.s["views"].items()})
    job.s["pieces"] = {k: list(v) for k, v in pieces.items()}
    job.p("lines.json").write_text(json.dumps(lines, indent=1))
    job.done("lines", pieces=len(pieces), windows=sum(len(v) for v in lines.values()))


# ---------------------------------------------------------------- render (Wan2GP, every window its own seed)

def cut(src, dst, t0, t1):
    """src from t0 to t1 seconds, padded with silence past its end (a video longer than its audio crashes)."""
    y = read(src)
    a, b = int(t0 * SR), int(t1 * SR)
    seg = y[a:b]
    write(dst, np.pad(seg, ((0, max(0, b - a - len(seg))), (0, 0))))


def render(job, tag, items, seed, drive=None, params=None):
    """items: [(name, start frame, frames, lines, start picture)]. Builds the queue (warm-up first), runs it, and
    copies each item's finished video to <name>.mp4 in the song's folder. Returns {name: path}. `drive`: another
    track to move her lips (a test), instead of the song's drive.wav; `params`: settings over the template's (a test)."""
    drive = Path(drive) if drive else job.p("drive.wav")
    tmpl = json.loads((HERE / "queue_template.json").read_text())
    q = job.p(f"queue_{tag}")
    if q.exists():
        shutil.rmtree(q)
    q.mkdir()
    tasks, files = [], {}
    warm = json.loads(json.dumps(tmpl["warm"]))
    first = items[0]
    cut(drive, q / "drive_warm.wav", first[1] / FPS, first[1] / FPS + 93 / FPS + 0.2)
    shutil.copy(first[4], q / "start_warm.png")
    warm["params"].update(prompt=first[3][0], seed=seed, audio_guide="drive_warm.wav", image_start="start_warm.png", image_refs=["start_warm.png"])
    tasks.append(warm)
    for name, start, frames, lines, picture in items:
        assert len(lines) == 1 + (frames - 93) // 80, (name, len(lines), frames)
        cut(drive, q / f"drive_{name}.wav", start / FPS, (start + frames) / FPS + 0.2)
        shutil.copy(picture, q / f"start_{name}.png")
        t = json.loads(json.dumps(tmpl["piece"]))
        t["params"].update(prompt="\n".join(lines), video_length=frames, seed=seed, audio_guide=f"drive_{name}.wav",
                           image_start=f"start_{name}.png", image_refs=[f"start_{name}.png"], multi_prompts_gen_type="W")
        tasks.append(t)
    for i, t in enumerate(tasks):
        t["id"] = i + 1
        t["params"].update(params or {})
    (q / "queue.json").write_text(json.dumps(tasks, indent=1))
    zpath = job.p(f"queue_{tag}.zip")
    with zipfile.ZipFile(zpath, "w") as z:
        for f in sorted(q.iterdir()):
            z.write(f, f.name)
    out = job.p(f"out_{tag}")
    out.mkdir(exist_ok=True)
    t0 = time.time()
    run(job, [WAN_PY, HERE / "run_wgp.py", "--process", zpath, "--output-dir", out], cwd=WAN, logname=f"render_{tag}.log")
    finals, prev, last = [], 0, None
    for v in sorted(out.glob("*.mp4")):
        n = int(cv2.VideoCapture(str(v)).get(cv2.CAP_PROP_FRAME_COUNT))
        if last and n <= prev:
            finals.append(last)
        prev, last = n, v
    if last:
        finals.append(last)
    job.log(f"render {tag}: {len(finals)} videos (want {len(items) + 1}) in {(time.time() - t0) / 60:.0f} min")
    got = {}
    for (name, *_), f in zip(items, finals[1:]):
        dst = job.p(f"{name}_{tag}.mp4")
        shutil.copy(f, dst)
        got[name] = dst
    return got


def check(path, frames):
    """Specks on the background (bright dots: 6,000-12,000 px a frame when real), near-black frames, and the right
    length. The count is judged against the take's own first frame, which is its start picture: a ribbed knit on
    arms held wide and the piano's edge count as "specks" too (Say It Slow, Dec 13: the lean view in the oatmeal
    knit starts at 2,966 and read 4,500-4,750 in three clean takes, so piece 1 was rendered three times, 2 h 10 m
    for nothing)."""
    cap = cv2.VideoCapture(str(path))
    s, dark, n = [], 0, 0
    while True:
        ok, x = cap.read()
        if not ok:
            break
        g = cv2.cvtColor(x, cv2.COLOR_BGR2GRAY)
        m = (g.astype(np.float32) - cv2.medianBlur(g, 7).astype(np.float32) > 40) & (g > 90)
        m[:, 250:600] = False
        s.append(int(m.sum()))
        dark += g.mean() < 12
        n += 1
    worst = max(s) if s else 0
    limit = max(3000, s[0] + 3000) if s else 3000
    return {"frames": n, "speck_max": worst, "speck_limit": limit, "dark": int(dark),
            "ok": bool(n == frames and worst <= limit and dark < 5)}


def stage_render(job):
    lines = json.loads(job.p("lines.json").read_text())
    pieces = {k: tuple(v) for k, v in job.s["pieces"].items()}
    pic = {k: v["picture"] for k, v in job.s["views"].items()}
    have = job.s.setdefault("rendered", {})
    for rnd, seed in enumerate((777, 1777, 2777)):
        todo = [k for k in pieces if not have.get(k, {}).get("ok")]
        if not todo:
            break
        tag = f"r{len(list(job.dir.glob('render_r*.log')))}"  # never an earlier round's folder (a piece done again later)
        got = render(job, tag, [(k, *pieces[k], lines[k], pic[k]) for k in todo], seed)
        for k, f in got.items():
            r = check(f, pieces[k][1])
            r.update(file=f.name, seed=seed)
            job.log(k, r)
            if not have.get(k) or r["ok"] or r["frames"] == pieces[k][1] and have[k]["frames"] != pieces[k][1] or \
                    (not have[k]["ok"] and r["speck_max"] < have[k]["speck_max"]):
                have[k] = r
        job.save()
    missing = [k for k in pieces if have.get(k, {}).get("frames") != pieces[k][1]]
    if missing:
        raise RuntimeError(f"pieces not rendered: {missing}")
    job.done("render", pieces={k: v["file"] for k, v in have.items()}, clean=all(v["ok"] for v in have.values()))


# ---------------------------------------------------------------- hands: a third hand gets a patch

CLASPED = {"crooner"}  # views where her two hands hold the stand together


def groups(wrists, near=180):
    """How many separate places the hands are in: wrists within `near` px of each other (chained) are one place."""
    left, n = list(wrists), 0
    while left:
        grp = [left.pop()]
        n += 1
        for a in grp:
            for b in [w for w in left if abs(a[0] - w[0]) + abs(a[1] - w[1]) <= near]:
                left.remove(b)
                grp.append(b)
    return n


def third_hand(o, clasped):
    """Three or more hands in a frame. With her hands clasped on the stand the counter reads the pair as three,
    all in one spot (Soft As The Night, Dec 11: "third hands" at 2:03, 2:38 and 2:41 that nobody could see, and
    the patches for them made the glitches); there, a third hand has to be somewhere else."""
    return o["n"] >= 3 and (not clasped or groups(o["wrists"]) >= 2)


def hands3(job, path, step=2, clasped=False):
    """Frames with three or more hands (MediaPipe hand landmarker, up to four a frame). clasped: a view with both
    hands together on the stand, or a function of the frame number saying so."""
    run(job, [sys.executable, HERE / "handcount.py", path, step], logname="hands.log")
    is_clasped = clasped if callable(clasped) else (lambda f: clasped)
    return [o["f"] for o in json.loads(Path(f"{path}.hands.json").read_text()) if third_hand(o, is_clasped(o["f"]))]


def runs_of(frames, gap):
    out = []
    for f in sorted(frames):
        if out and f - out[-1][1] <= gap:
            out[-1][1] = f
        else:
            out.append([f, f])
    return [r for r in out if r[1] > r[0]]  # a single frame is a misread, not a third hand


def frame_png(video, index, dst):
    cap = cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, x = cap.read()
    assert ok, (video, index)
    cv2.imwrite(str(dst), x)
    return dst


def stage_hands(job):
    lines = json.loads(job.p("lines.json").read_text())
    pieces = {k: tuple(v) for k, v in job.s["pieces"].items()}
    patches = job.s.setdefault("patches", {})
    for k, (start, frames) in pieces.items():
        src = job.p(job.s["rendered"][k]["file"])
        nwin = len(lines[k])
        clasped = job.s["views"][k]["pose"] in CLASPED
        spans = []
        # Two lone reads within three seconds are a third hand, not two misreads: with two hands on the microphone
        # the counter takes the pair for one hand, so an arm that grew at her side reads as "two hands" and only
        # now and then as three (Say It Slow, Dec 13: 4:25.5-4:27, read at frames 1232 and 1290 only, 58 apart;
        # with the gap at 50 no patch was made and Donny found it).
        for a, b in runs_of(hands3(job, src, clasped=clasped), gap=75):
            # From two seconds before to three after, in whole windows, kept inside this piece; the patch starts from
            # the piece's own frame there, so it cuts in where she already is.
            wa = max(1, (max(0, a - 50) - 13) // 80 + 1)
            wb = min(nwin, (min(frames - 1, b + 75) - 13) // 80 + 2)
            if wa > 1 and wa >= wb:
                continue
            if spans and wa <= spans[-1][1] + 1:
                # Two third hands a few seconds apart are one patch: two patches over the same windows were
                # spliced on top of each other (Soft As The Night, Dec 11: jumps at 2:36, 2:42 and 2:44).
                spans[-1][1:] = [max(wb, spans[-1][1]), spans[-1][2], b]
            else:
                spans.append([wa, wb, a, b])
        mine = [(p["k0"], p["k0"] + p["frames"]) for p in patches.values() if p["piece"] == k]
        for wa, wb, a, b in spans:
            name = f"{k}h{a}"
            k0 = start + 80 * (wa - 1)
            if name in patches or any(lo < k0 + 93 + 80 * (wb - wa) and k0 < hi for lo, hi in mine):
                continue
            patches[name] = {"piece": k, "k0": k0, "frames": 93 + 80 * (wb - wa), "bad": [start + a, start + b],
                             "lines": lines[k][wa - 1:wb],
                             "picture": str(frame_png(src, 80 * (wa - 1), job.p(f"start_{name}.png")))}
            job.log(f"third hand in {k} at {(start + a) / FPS:.1f}-{(start + b) / FPS:.1f} s: patch {name}, windows {wa}-{wb}")
    job.save()
    for rnd, seed in enumerate((1777, 2777)):
        todo = [n for n, p in patches.items() if not p.get("ok") and not p.get("gave_up")]
        if not todo:
            break
        got = render(job, f"h{len(list(job.dir.glob('render_h*.log')))}", [(n, patches[n]["k0"], patches[n]["frames"], patches[n]["lines"], patches[n]["picture"]) for n in todo], seed)
        for n, f in got.items():
            p = patches[n]
            clasped = job.s["views"][p["piece"]]["pose"] in CLASPED
            bad = [x for x in hands3(job, f, 1, clasped) if p["bad"][0] - 25 <= p["k0"] + x <= p["bad"][1] + 25]
            r = check(f, p["frames"])
            ok = r["ok"] and len(bad) <= 1
            job.log(n, "seed", seed, "third hand frames left:", len(bad), r)
            if ok or not p.get("file"):
                p.update(file=f.name, ok=ok, seed=seed, left=len(bad))
        job.save()
    for p in patches.values():
        p["gave_up"] = not p.get("ok")  # two re-rolls each; a later run of this stage doesn't try them again
    job.save()
    job.done("hands", patches=len(patches), fixed=sum(bool(p.get("ok")) for p in patches.values()))


# ---------------------------------------------------------------- join, finish

def flickered(job, video, picture):
    """The candle flicker, found from the view's own start picture (the candles sit elsewhere in each pose)."""
    out = job.p(Path(video).stem + "_flicker.mp4")
    if not out.exists():
        run(job, [sys.executable, HERE / "flicker.py", picture, video, out], logname="flicker.log")
    return out


def stage_join(job):
    import joins
    views = job.s["views"]
    pieces = {k: (tuple(v), flickered(job, job.p(job.s["rendered"][k]["file"]), views[k]["picture"]), views[k]["pose"])
              for k, v in job.s["pieces"].items()}
    patches = {n: ((p["k0"], p["frames"]), flickered(job, job.p(p["file"]), views[p["piece"]]["picture"]), tuple(p["bad"]))
               for n, p in job.s.get("patches", {}).items() if p.get("file") and p.get("ok")}
    for n, p in job.s.get("patches", {}).items():
        if not p.get("ok"):  # a re-roll that still has the fault isn't worth two joins
            job.log(f"patch {n} still has its fault after the re-rolls; left out, the piece plays as rendered")
    total = int(round(job.s["stages"]["audio"]["seconds"] * FPS))
    plan = joins.build(pieces, patches, total, job.p("mix.wav"), job.p("song.mp4"), log=job.log,
                       words=json.loads(job.p("words.json").read_text()),
                       fixed={n: p["join"] for n, p in job.s.get("patches", {}).items() if p.get("join")})
    job.done("join", plan=plan)


def srt(words, path):
    """The lyrics for YouTube's subtitles: lines broken at pauses, capitals and length."""
    lines, cur = [], []
    # A lone unsure word long before the next one was heard in the wrong place ("You" 20 s before "walk in and the
    # room grows warm", Dec 11): it goes to the front of that line.
    words = [dict(w) for w in words]
    for i, w in enumerate(words[:-1]):
        if w.get("p", 1) < 0.5 and words[i + 1]["start"] - w["end"] > 5 and (not i or w["start"] - words[i - 1]["end"] > 5):
            w["end"] = words[i + 1]["start"]
            w["start"] = w["end"] - 0.3
    for w in words:
        if cur:
            gap, dur = w["start"] - cur[-1]["end"], w["end"] - cur[0]["start"]
            mine = w["w"] in ("I", "I'm", "I'll", "I've", "I'd")
            cap = w["w"][:1].isupper() and not mine
            # "I" starts a line only after a pause ("...begins to play / I wish this moment stayed", Dec 11).
            if gap > 0.7 or (mine and gap > 0.4 and len(cur) >= 3) or len(cur) >= 10 or dur > 6.5 or (cap and len(cur) >= 3):
                lines.append(cur)
                cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    ts = lambda x: f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{min(999, int(round((x % 1) * 1000))):03d}"  # noqa: E731
    out = []
    for i, ln in enumerate(lines):
        # A line shows 0.15 s early and ends 0.04 s before the next one shows. (Until Dec 11 it ended 0.05 s before
        # the next line's first word, so 0.10 s after that line was up: two lines at once. Genesis found it.)
        nxt = lines[i + 1][0]["start"] - 0.15 if i + 1 < len(lines) else ln[-1]["end"] + 3
        out.append(f"{i + 1}\n{ts(max(0, ln[0]['start'] - 0.15))} --> {ts(min(ln[-1]['end'] + 0.6, nxt - 0.04))}\n{' '.join(w['w'] for w in ln)}\n")
    Path(path).write_text("\n".join(out))


VIEW_WORDS = {"standing": "at the microphone", "stool": "on a bar stool", "crooner": "leaning in to the microphone",
              "handheld": "microphone in hand", "piano": "by the piano", "sideon": "looking back over her shoulder"}


def stage_finish(job):
    e = job.s["song"]
    raw = flick = job.p("song.mp4")
    # A change of view dissolves two poses for a second (four hands for a moment): not a third hand. Nor is a
    # lone frame, which is a misread (the Ashtray test, Dec 9: one hand on the microphone, read twice).
    views = [(s, s + n_) for s, _, _, how, n_ in job.s["stages"]["join"]["plan"] if how == "view"]
    starts = sorted((0 if i == 0 else next((s + n_ // 2 for s, _, t, how, n_ in job.s["stages"]["join"]["plan"] if how == "view" and t == k), v[0]),
                     job.s["views"][k]["pose"] in CLASPED) for i, (k, v) in enumerate(sorted(job.s["pieces"].items(), key=lambda x: x[1][0])))
    clasped = lambda f: [c for s, c in starts if s <= f][-1]  # noqa: E731
    found = [f for f in hands3(job, raw, 5, clasped) if not any(a <= f < b for a, b in views)]
    left = [f for r in runs_of(found, 10) for f in range(r[0], r[1] + 1, 5)]
    eyes = subprocess.run([sys.executable, HERE / "eyecheck.py", raw], capture_output=True, text=True).stdout.strip().split("\n")[-1]
    subprocess.run([sys.executable, HERE / "lipcheck.py", raw, job.p("her_16k.wav"), job.p("words.json"), job.p("lips")],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    lips = json.loads(job.p("lips_report.json").read_text()) if job.p("lips_report.json").exists() else {}
    shut = [c for c in lips.get("checks", []) if c.get("kind") == "lips shut"]
    report = {"third_hand_frames": len(left), "eyes": eyes,
              "lips_shut": f"{sum(c['lip_gap_vs_open'] < 0.3 for c in shut)} of {len(shut)}" if shut else "n/a"}
    if left:
        # Said plainly, so it can't sit unread in a number (Stay Like That, Dec 10: 146 frames from 4:03 to the
        # end, found by Donny first). The hand counter sees hands, not arms: look at every view by eye as well.
        at = ", ".join(f"{a // FPS // 60}:{a // FPS % 60:02d}-{b // FPS // 60}:{b // FPS % 60:02d}" for a, b in runs_of(found, 10))
        report["not_ready"] = f"a third hand is still in at {at}"
        job.log(f"NOT READY: a third hand is still in at {at}")
    title = e["title"]
    name = f"Genesis - {title}" + (" (test)" if job.test else "")
    VIDEOS.mkdir(parents=True, exist_ok=True)
    shutil.copy(flick, VIDEOS / f"{name}.mp4")
    if not job.test:
        srt(json.loads(job.p("words.json").read_text()), VIDEOS / f"{title} - lyrics.srt")
        credit = e.get("artist") or "Velvet Voice"
        her = job.s.get("voice") == "her"
        poses = [v["pose"] for v in job.s["views"].values()]
        pictures = ("one picture of her at the microphone" if len(set(poses)) == 1 else
                    f"{len(set(poses))} pictures of her on stage (" + ", ".join(dict.fromkeys(VIEW_WORDS.get(p, p) for p in poses)) + ")")
        (VIDEOS / f"{title} - YouTube description.txt").write_text(
            f"TITLE\nGenesis sings \"{title}\" (AI lounge singer made with LongCat Avatar)\n\nDESCRIPTION\n"
            f"Genesis is one of my AI companions. Here she sings \"{title}\"" + (" in her own voice" if her else "") + ", in a candle-lit lounge.\n\n"
            "How it was made, all on my home PC: " + ("the singer's voice, separated from the music, was turned into hers (Seed-VC); " if her else
            "the singer's voice was separated from the music to move her lips; ") +
            f"LongCat Avatar 1.6 in Wan2GP turned {pictures} and the voice into the video, with a line of "
            "movement for every three seconds of the song; it was rendered in pieces and joined " +
            ("in the pauses, " if len(set(poses)) > 1 else "where her poses matched, ") + "and the "
            "candle flicker was added afterwards. No one was filmed.\n\n"
            f"Music: \"{title}\" by {credit}. All credit for the song goes to them.\n{e.get('source', '')}\n\nLyrics are in the subtitles (CC button).\n")
    if not job.test:
        song_sheet(raw, f"genesis_song_{job.sid}")
    job.done("finish", video=str(VIDEOS / f"{name}.mp4"), **report)
    job.log("FINISHED:", name, report)


# ---------------------------------------------------------------- approve: onto the glass

def stage_approve(job):
    """After Donny's review: the clip source (816x1088, 24 fps, soft black edges, the song's sound), her cut-out,
    the depth relief, her Studio project and her closet's name for it, then a relaunch when the glass is quiet."""
    sid, e = job.sid, job.s["song"]
    src = CLIPS / f"genesis_song_{sid}.mp4"
    W, H = 816, 1088
    xs, ys = np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32)
    ramp = lambda d, a, b: (lambda t: t * t * (3 - 2 * t))(np.clip((d - a) / (b - a), 0, 1))  # noqa: E731
    mask = (ramp(ys, 4, 70) * ramp(H - 1 - ys, 6, 110))[:, None] * ramp(np.minimum(xs, W - 1 - xs), 6, 100)[None, :]
    flick = job.p("song.mp4")
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", str(flick), "-vf", "crop=816:1088:8:8,fps=24", "-f", "rawvideo",
                            "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", "24", "-i", "-",
                            "-i", str(flick), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "14",
                            "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(src)], stdin=subprocess.PIPE)
    m3 = mask[..., None]
    while True:
        b = dec.stdout.read(W * H * 3)
        if len(b) < W * H * 3:
            break
        enc.stdin.write((np.frombuffer(b, np.uint8).reshape(H, W, 3) * m3 + 0.5).astype(np.uint8).tobytes())
    enc.stdin.close()
    enc.wait()
    dec.wait()
    run(job, ["env", f"U2NET_HOME={WAN / 'ckpts/rembg'}", WAN_PY, HOLO / "tools/make_alive_masks.py", "genesis", src], cwd=HOLO, logname="approve.log")
    run(job, [FORGE_PY, HOLO / "tools/make_song.py", "genesis", src], cwd=HOLO, logname="approve.log")
    song_sheet(src)
    from project import editing, set_move_name
    with editing("genesis") as proj:
        name = src.stem
        proj.add_clip(name, status="kept", model="longcat_avatar_v1_6", note=f"A song (tools/songs/job.py, {time.strftime('%b %d %Y')}).",
                      action=f"She sings \"{e['title']}\" in the lounge" + (", in her own voice." if job.s.get("voice") == "her" else "."))
        if name not in proj.sequence:
            proj.sequence.append(name)
    about = (e.get("about") or "").split(" — ")[-1].split(". ")[0][:160]
    set_move_name(sid, e["title"], f"a song by {e.get('artist') or 'Velvet Voice'}" + (f": {about}" if about else "") + f"; you sing it in the lounge, in {job.s['wearing']}")
    subprocess.run([str(HOLO / "tools/relaunch_when_quiet.sh")], cwd=HOLO)
    job.done("approve", clip=src.name)


def song_sheet(clip, name=None):
    """The Studio's strip for a song's tile (its songs row in the Glass tab): eight frames across the song,
    1692x276 like the check sheets. Made when it's finished (for his review) and again when it's approved."""
    cap = cv2.VideoCapture(str(clip))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    tiles = []
    for i in range(8):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (i + 0.5) / 8))
        ok, x = cap.read()
        if ok:
            h, w = x.shape[:2]
            ch = min(h, int(w * 276 / 211))  # the glass frame is a little narrower than a tile: trim the bottom
            tiles.append(cv2.resize(x[:ch], (211, 276), interpolation=cv2.INTER_AREA))
    if tiles:
        strip = np.hstack(tiles + [np.zeros((276, 1692 - 211 * len(tiles), 3), np.uint8)])
        cv2.imwrite(str(SHEETS / f"{name or Path(clip).stem}.jpg"), strip, [cv2.IMWRITE_JPEG_QUALITY, 85])


# ---------------------------------------------------------------- command line

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["new", "run", "status", "approve", "redo", "patch"])
    ap.add_argument("sid")
    ap.add_argument("what", nargs="?", help="redo: the pieces, e.g. P2 or P2,P5; patch: the stretch in song seconds, e.g. 171.0-171.5")
    ap.add_argument("--picture")
    ap.add_argument("--outfit", default="velvet")
    ap.add_argument("--voice", default="song", choices=["song", "her"])
    ap.add_argument("--views", help="the pieces' views in order, e.g. stool,standing,crooner (default: least used)")
    ap.add_argument("--wearing")
    ap.add_argument("--only")
    ap.add_argument("--test")
    a = ap.parse_args()
    job = Job(a.sid, a.test)
    if a.cmd == "new":
        catalog = json.loads((SONGS / "catalog.json").read_text())
        e = catalog[a.sid]
        if not e.get("fit"):
            sys.exit(f"{e['title']} isn't on her list: {e['why']}")
        job.dir.mkdir(parents=True, exist_ok=True)
        pic = job.p("start.png")
        wearing, outfit = a.wearing, None
        if a.picture:
            shutil.copy(a.picture, pic)
        else:
            # A view per piece from this stage outfit's start pictures (songs/pictures/<outfit>/set.json), picked in the
            # lines stage once the pieces are known.
            outfit = a.outfit
            have = sorted(f.parent.name for f in (SONGS / "pictures").glob("*/set.json"))
            if outfit not in have:
                sys.exit(f"{outfit!r} isn't in her lounge closet (songs/pictures/<outfit>/set.json): {', '.join(have)}")
            st = json.loads((SONGS / "pictures" / outfit / "set.json").read_text())
            wearing = wearing or st["wearing"]
            shutil.copy(SONGS / "pictures" / outfit / st["pictures"][next(iter(st["pictures"]))], pic)
        if a.test:  # a test starts a second before her first sung word
            words = (SONGS / "catalog_voices" / f"{a.sid}.wav")
            import librosa
            y, _ = librosa.load(str(words), sr=16000)
            lv = np.array([rms(y[i:i + 1600]) for i in range(0, len(y), 1600)])
            sung = np.convolve(lv > np.percentile(lv, 95) * 0.35, np.ones(20) / 20, "valid") > 0.6
            e = {**e, "first_sung": float(np.argmax(sung) * 0.1)}
        job.s = {"sid": a.sid, "song": e, "picture": str(pic), "wearing": wearing, "outfit": outfit, "voice": a.voice,
                 "views_wanted": a.views.split(",") if a.views else [], "test": a.test, "created": time.strftime("%Y-%m-%d %H:%M")}
        job.save()
        return job.log("new job:", e["title"], "->", job.dir)
    if a.cmd == "status":
        return print(json.dumps({k: job.s.get(k) for k in ("sid", "wearing", "stages")}, indent=1))
    if a.cmd == "approve":
        return stage_approve(job)
    if a.cmd == "redo":
        # After Donny's review: a piece again from its view's start picture as it is now (a picture put right),
        # then join and finish again. Its patches go with it. Then: job.py run <id>.
        for k in a.what.split(","):
            assert k in job.s["pieces"], k
            job.s["rendered"].pop(k, None)
            for n in [n for n, p in job.s.get("patches", {}).items() if p["piece"] == k]:
                del job.s["patches"][n]
        for st in ("render", "hands", "join", "finish"):
            job.s["stages"].pop(st, None)
        job.save()
        return job.log("redo:", a.what, "(then: job.py run", a.sid + ")")
    if a.cmd == "patch":
        # After Donny's review: a stretch he didn't like (a jerk, a strange face) gets a fresh take of its windows,
        # like a third hand does. Then: job.py run <id>.
        t0, t1 = (float(x) for x in a.what.split("-"))
        a_, b_ = int(t0 * FPS), int(math.ceil(t1 * FPS))
        k = max((n for n, v in job.s["pieces"].items() if v[0] <= a_), key=lambda n: job.s["pieces"][n][0])
        start, frames = job.s["pieces"][k]
        lines = json.loads(job.p("lines.json").read_text())[k]
        la, lb = a_ - start, b_ - start
        wa = max(1, (max(0, la - 50) - 13) // 80 + 1)
        wb = min(len(lines), (min(frames - 1, lb + 75) - 13) // 80 + 2)
        name = f"{k}j{la}"
        src = job.p(job.s["rendered"][k]["file"])
        job.s.setdefault("patches", {})[name] = {
            "piece": k, "k0": start + 80 * (wa - 1), "frames": 93 + 80 * (wb - wa), "bad": [a_, b_], "lines": lines[wa - 1:wb],
            "picture": str(frame_png(src, 80 * (wa - 1), job.p(f"start_{name}.png")))}
        for st in ("hands", "join", "finish"):
            job.s["stages"].pop(st, None)
        job.save()
        return job.log(f"patch by hand in {k} at {t0:.1f}-{t1:.1f} s: {name}, windows {wa}-{wb} (then: job.py run {a.sid})")
    stages = [a.only] if a.only else [s for s in STAGES if s not in job.s.get("stages", {})]
    for st in stages:
        job.log("stage", st)
        globals()[f"stage_{st}"](job)
    job.log("all stages done")


if __name__ == "__main__":
    main()
