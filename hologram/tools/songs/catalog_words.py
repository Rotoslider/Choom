#!/usr/bin/env python3
"""The song list, step 2 of 2: the first lines of each fitting song's lyrics, so a Choom can choose by them
(she can't listen to a song). Whisper (faster-whisper large-v3) on the voice catalog_scan.py kept, the
first ~30 seconds of singing. Also writes catalog.md, the list for people: songs that fit, songs set aside
and why.

Run with the tower's Python (it has faster-whisper), after catalog_scan.py:
    <hologram>/.venv-ears/bin/python <hologram>/tools/songs/catalog_words.py
"""
import json
import os
import sys
import wave
from pathlib import Path

import numpy as np

from faster_whisper import WhisperModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "studio"))
from config import WORKSPACE  # noqa: E402

SONGS = WORKSPACE / "songs"
CATALOG = SONGS / "catalog.json"
VOICES = SONGS / "catalog_voices"


def first_lines(model, wav, seconds=45, lines=4):
    # The samples, not the file: this venv's PyAV is older than faster-whisper's file reader expects (the
    # tower's ears hand it samples too). catalog_scan.py wrote 16 kHz mono 16-bit.
    with wave.open(str(wav)) as w:
        audio = np.frombuffer(w.readframes(min(w.getnframes(), seconds * 3 * 16000)), np.int16).astype(np.float32) / 32768
    segments, _ = model.transcribe(audio, language="en", vad_filter=True, beam_size=5)  # the first stretch with singing in it
    out = []
    for s in segments:
        t = s.text.strip()
        if t and t.lower() not in ("thank you.", "thanks for watching!") and t not in out:
            out.append(t)
        if len(out) >= lines:
            break
    return out


def write_md(catalog):
    fit = sorted((e for e in catalog.values() if e.get("fit")), key=lambda e: e["title"].lower())
    out = ["# Songs for the glass", "", f"{len(fit)} of {len(catalog)} songs fit (one singer, 2 to 10 minutes). "
           "Made by tools/songs/catalog_scan.py and catalog_words.py. She sings them in her own voice, a man's song an octave up.", "", "## Songs that fit", ""]
    for e in fit:
        by = e.get("by") or ""
        notes = (["a man's song: she sings it an octave up"] if "octave" in by else []) + (["a bit gritty, worth a listen"] if "gritty" in by else []) \
            + (["decided by pitch only, worth a listen"] if by.startswith("pitch only") else [])
        octave = f" *({'; '.join(notes)})*" if notes else ""
        out.append(f"- **{e['title']}** ({int(e['seconds'] // 60)}:{int(e['seconds'] % 60):02d}){octave}: {e.get('about') or ''}")
        if e.get("words"):
            out.append(f"  - \"{' / '.join(e['words'])}\"")
    out += ["", "## Set aside", ""]
    for e in sorted((e for e in catalog.values() if not e.get("fit")), key=lambda e: (e["why"], e["title"].lower())):
        out.append(f"- {e['title']} ({int(e['seconds'] // 60)}:{int(e['seconds'] % 60):02d}): {e['why']}")
    (SONGS / "catalog.md").write_text("\n".join(out) + "\n")


def main():
    catalog = json.loads(CATALOG.read_text())
    todo = [k for k, e in catalog.items() if e.get("fit") and "words" not in e and (VOICES / f"{k}.wav").exists()]
    print(f"{len(todo)} songs to read", flush=True)
    model = WhisperModel("large-v3", device="cuda", compute_type="float16") if todo else None
    for n, k in enumerate(todo):
        catalog[k]["words"] = first_lines(model, VOICES / f"{k}.wav")
        part = CATALOG.with_suffix(".part")
        part.write_text(json.dumps(catalog, indent=1, ensure_ascii=False))
        os.replace(part, CATALOG)
        print(f"[{n + 1}/{len(todo)}] {catalog[k]['title'][:40]:40s} {' / '.join(catalog[k]['words'])[:90]}", flush=True)
    write_md(catalog)
    print(f"wrote {SONGS / 'catalog.md'}")


if __name__ == "__main__":
    main()
