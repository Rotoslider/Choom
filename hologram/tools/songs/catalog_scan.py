#!/usr/bin/env python3
"""The song list, step 1 of 2: which songs in a music folder could be a show on the glass (Dec 9, 2026).

For every mp3: its title, length and its own description (the file's tags). Mixes, collections and albums
(over 10 minutes) and anything under 2 minutes are left out by length, instrumentals by name and then by how
little voice the separated vocals hold. Who sings it goes by the song's own description first ("female vocals",
"male vocals", "duet"); the pitch decides only where it says nothing, and those are marked "worth a listen". For the rest, Wan2GP's vocal separator (BS-RoFormer) takes out the
voice and its pitch is measured over the stretches where it sings: a woman's lead sits mostly above 165 Hz, a
man's mostly below; a song with a lot of both is probably a duet (set aside for later, Donny's call). The
voice is kept as 16 kHz mono for step 2 (catalog_words.py: the first lyric lines, from Whisper).

Writes <workspace>/songs/catalog.json, one entry per song, and skips songs already in it (run again after
new songs arrive). Run with Wan2GP's Python from its app folder:
    cd ~/pinokio/api/wan2gp/app && venv/bin/python <hologram>/tools/songs/catalog_scan.py "~/Music/YouTube_Music/Velvet Voice" [--limit N]
    ... catalog_scan.py --reclassify   (decide every song again from what is stored, after a rule changes)
    ... catalog_scan.py --grit         (measure how rough each kept voice is, then decide them all again)
Songs Donny has heard and scratched go in songs/skip.json ({id: why}); who sings a song, by his ear, in
songs/heard.json ({id: "woman" | "man" | "duet" | "instrumental"}).
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf

sys.path.insert(0, os.getcwd())  # Wan2GP's app folder
if sys.argv[1:] != ["--reclassify"]:
    from preprocessing import extract_vocals  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "studio"))
from config import WORKSPACE  # noqa: E402

SONGS = WORKSPACE / "songs"
CATALOG = SONGS / "catalog.json"
VOICES = SONGS / "catalog_voices"
MIN_S, MAX_S = 120, 600
INSTRUMENTAL = re.compile(r"instrumental|piano|guitar|\bmix\b|collection|best of|playlist|album|vol\.?\s*\d", re.I)
LOW_HZ = 165  # below: a man's voice (or a woman's lowest notes)


def song_id(title):
    return re.sub(r"[^a-z0-9]", "", title.lower())[:40] or "song"


def tags(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    fmt = json.loads(out or "{}").get("format", {})
    t = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    about = (t.get("description") or t.get("synopsis") or t.get("comment") or "").strip()
    return float(fmt.get("duration") or 0), {"title": t.get("title") or path.stem, "artist": (t.get("artist") or "").strip(),
                                             "about": about.split("\n")[0][:300], "text": about[:2000],
                                             "source": t.get("purl") or t.get("source") or ""}


def said(entry):
    """Who sings it, by the song's own title and description ("female vocals", "male vocals", "duet"), or None.
    Pitch alone took a dozen songs marked "Male Vocals" for a woman's (a high male lead, backing singers)."""
    text = f"{entry.get('title', '')} {entry.get('text') or entry.get('about') or ''}".lower()
    if re.search(r"\bduet", text):
        return "duet"
    male = re.search(r"(?<!fe)male vocals?|(?<!fe)male voice|\bman's voice|#malevocal", text)
    female = re.search(r"female vocals?|female voice|woman's voice|#femalevocal", text)
    if male and female:
        return "duet"
    return "man" if male else "woman" if female else None


SKIP = SONGS / "skip.json"  # {song id: why}: songs Donny has heard and taken off her list
HEARD = SONGS / "heard.json"  # {song id: "woman" | "man" | "duet" | "instrumental"}: by Donny's ear (beats the description and pitch)


def verdict(entry, skip=None):
    """fit, why and how it was decided, from its length, name, description and voice."""
    skip = skip if skip is not None else (json.loads(SKIP.read_text()) if SKIP.exists() else {})
    if entry.get("id") in skip:
        return False, skip[entry["id"]], "Donny"
    heard = json.loads(HEARD.read_text()) if HEARD.exists() else {}
    if entry["seconds"] > MAX_S:
        return False, "too long: a mix, collection or album", "length"
    if entry["seconds"] < MIN_S:
        return False, "too short", "length"
    if INSTRUMENTAL.search(entry["title"]):
        return False, "instrumental, by its name", "name"
    who = heard.get(entry.get("id")) or said(entry)
    if who == "instrumental":
        return False, "no vocals, by Donny's ear", "Donny's ear"
    if who == "duet":
        return False, "a duet (for later)", "description"
    # A rough voice set a song aside while songs were sung in her converted voice (she came out strained in
    # it). With the singer's own voice it only earns a note (Donny, Dec 9).
    pitched = entry.get("pitched")
    rough = pitched is not None and pitched < 0.3
    if who == "man":
        # Her voice an octave up on a man's song stays on his notes (Then You Left: 99.6% within a semitone), but a
        # minute of it sounded hollow, with the range wandering "like a cassette left in the sun" (Donny, Dec 9).
        return False, "a man sings it (her voice an octave up sounded hollow and warbly)", "description"
    if entry.get("voice") == "instrumental":
        return False, "hardly any voice", "voice"
    if who == "woman":
        how = "Donny's ear" if entry.get("id") in heard else "description"
        return True, "", f"{how} (a bit gritty, worth a listen)" if rough else how
    if entry.get("voice") == "woman":
        return True, "", "pitch only (worth a listen)"
    if entry.get("voice") == "man":
        return False, "a man sings it, by pitch (her voice an octave up sounded hollow and warbly)", "pitch"
    return False, {"man": "a man sings it (by pitch, worth a listen)",
                   "both (a duet?)": "a man and a woman by pitch: probably a duet (for later, worth a listen)"}.get(entry.get("voice"), "unknown"), "pitch"


def voice_of(vocals_path):
    """How much she sings and in what range: (share of the song with voice, median pitch, share below LOW_HZ)."""
    y, sr = librosa.load(vocals_path, sr=16000, mono=True)
    rms = librosa.feature.rms(y=y, frame_length=1024, hop_length=256)[0]
    loud = rms > max(0.02, np.percentile(rms, 95) * 0.15)
    sung = float(loud.mean())
    f0 = librosa.yin(y, fmin=65, fmax=1000, sr=sr, frame_length=1024, hop_length=256)
    n = min(len(f0), len(loud))
    f = f0[:n][loud[:n]]
    if len(f) < 50:
        return y, sung, None, None
    return y, sung, float(np.median(f)), float((f < LOW_HZ).mean())


def grit(vocals_path):
    """How rough the voice is, as (pitched, noisy): pYIN's mean voicing probability and the median spectral
    flatness over the loudest stretches of the first 150 s. A gravelly voice is poorly pitched and noisy, and
    her converted voice copies the rasp: That's My Kind of Night (pitched 0.15) came out strained, Then You
    Left (0.53) clean (Dec 9). Women's songs measured 0.41 to 0.66."""
    y, sr = librosa.load(vocals_path, sr=16000, duration=150)
    _, _, prob = librosa.pyin(y, fmin=65, fmax=800, sr=sr, frame_length=2048, hop_length=320)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=320)[0]
    n = min(len(rms), len(prob))
    loud = rms[:n] > np.percentile(rms, 70)
    flat = librosa.feature.spectral_flatness(y=y, n_fft=2048, hop_length=320)[0][:n]
    return round(float(np.nanmean(prob[:n][loud])), 3), round(float(np.median(flat[loud])), 4)


def kind(sung, median, low):
    if median is None or sung < 0.12:
        return "instrumental"
    if low < 0.25:
        return "woman"
    if low > 0.6:
        return "man"
    return "both (a duet?)"


def reclassify(catalog):
    """Decide every song again from what's stored (after a rule changes), reading its description afresh."""
    for k, e in catalog.items():
        e["id"] = k
        _, info = tags(Path(e["folder"]) / e["file"])
        e.update(text=info["text"])
        e["fit"], e["why"], e["by"] = verdict(e)


def main():
    if sys.argv[1:] == ["--grit"]:
        # The roughness of every song that has its voice kept, then decide them all again.
        catalog = json.loads(CATALOG.read_text())
        todo = [k for k, e in catalog.items() if "pitched" not in e and (VOICES / f"{k}.wav").exists()]
        for n, k in enumerate(todo):
            catalog[k]["pitched"], catalog[k]["noisy"] = grit(VOICES / f"{k}.wav")
            print(f"[{n + 1}/{len(todo)}] {catalog[k]['title'][:40]:40s} pitched {catalog[k]['pitched']}  noisy {catalog[k]['noisy']}", flush=True)
            if n % 10 == 9 or n == len(todo) - 1:
                CATALOG.write_text(json.dumps(catalog, indent=1, ensure_ascii=False))
        reclassify(catalog)
        CATALOG.write_text(json.dumps(catalog, indent=1, ensure_ascii=False))
        return print(f"{sum(e['fit'] for e in catalog.values())} of {len(catalog)} fit")
    if sys.argv[1:] == ["--reclassify"]:
        catalog = json.loads(CATALOG.read_text())
        reclassify(catalog)
        CATALOG.write_text(json.dumps(catalog, indent=1, ensure_ascii=False))
        return print(f"{sum(e['fit'] for e in catalog.values())} of {len(catalog)} fit")
    folder = Path(os.path.expanduser(sys.argv[1]))
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    SONGS.mkdir(parents=True, exist_ok=True)
    VOICES.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(CATALOG.read_text()) if CATALOG.exists() else {}
    done = {e["file"] for e in catalog.values()}
    todo = sorted(p for p in folder.glob("*.mp3") if p.name not in done)[:limit]
    print(f"{len(todo)} songs to scan ({len(done)} already in {CATALOG})", flush=True)
    for k, path in enumerate(todo):
        t0 = time.time()
        seconds, info = tags(path)
        sid = song_id(info["title"])
        while sid in catalog and catalog[sid]["file"] != path.name:
            sid += "_"
        entry = {"id": sid, "file": path.name, "folder": str(folder), "seconds": round(seconds, 1), **info}
        if verdict(entry)[2] not in ("length", "name") and said(entry) not in ("duet", "man"):
            tmp = VOICES / f"{sid}_vocals.wav"
            extract_vocals.get_vocals(str(path), str(tmp))
            y, sung, median, low = voice_of(tmp)
            sf.write(str(VOICES / f"{sid}.wav"), y, 16000, subtype="PCM_16")  # for catalog_words.py
            entry["pitched"], entry["noisy"] = grit(VOICES / f"{sid}.wav")
            tmp.unlink()
            who = kind(sung, median, low)
            entry.update(voice=who, sung=round(sung, 3), pitch_hz=round(median, 1) if median else None,
                         low_share=round(low, 3) if low is not None else None)
        entry["fit"], entry["why"], entry["by"] = verdict(entry)
        catalog[sid] = entry
        part = CATALOG.with_suffix(".part")
        part.write_text(json.dumps(catalog, indent=1, ensure_ascii=False))
        os.replace(part, CATALOG)
        print(f"[{k + 1}/{len(todo)}] {info['title'][:40]:40s} {seconds / 60:5.1f} min  {entry.get('voice', '-'):15s} "
              f"{entry.get('pitch_hz') or '':>6} Hz  {'FIT' if entry['fit'] else entry['why']}  ({time.time() - t0:.0f} s)", flush=True)
    extract_vocals.release()


if __name__ == "__main__":
    main()
