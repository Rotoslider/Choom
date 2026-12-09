"""Build song.zip: the whole of "Just The Echo" on picture B in three pieces of about 90 s, run with wrap/run_wgp.py
(each window its own seed). Same recipe as tests I and J (Donny liked them, Dec 8): BASE + one line per window + TAIL.
  P1  0.00 s, 2253 frames (28 windows)  -> windows 1-11 are test I's lines
  P2 86.52 s, 2333 frames (29 windows)
  P3 176.12 s, 2173 frames (27 windows) -> windows 12-24 are test J's lines, then the sax to the end
Pieces join with a 1-second dissolve in the pauses at 87.0-88.0 s and 176.6-177.6 s.
usage: build_song.py [seed] [piece names...]   (default: 777, all three; used again for re-rolls)"""
import copy, json, sys, wave, zipfile
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import lines_justtheecho as bn   # BASE, SAX, TAIL, LINES_A, LINES_B, SAX_B

FPS = 25
P1 = [
    "Her hips sway slowly as she finishes the line and leans back a little from the microphone, her left hand loose on the stand, her right hand at her side.",
    "Her weight shifts onto one hip and her head tilts as she leans in and sings, her eyes looking out over the room, her left hand on the stand, her right hand rising slowly in front of her.",
    "Her shoulders roll slowly with the beat and her hips sway as she sings softly close into the microphone, her left hand light on the stand, her right hand drifting down to her side.",
    "In the pause she leans back from the microphone, shifting her weight onto her other hip and swaying with the band, her left hand loose on the stand, her right hand loose at her side.",
    "Her hips rock slowly and her head tilts back slightly as she leans in and sings with feeling, her left hand drawing the stand a little toward her, her right hand opening toward the room.",
    "She holds the last word, then sways back from the microphone, her shoulders dipping with the beat, her left hand on the stand, her right hand at her side.",
    "Her hips sway from side to side as she leans in close again and sings, her eyes half open, her left hand loose on the stand, her right hand rising slowly in front of her.",
    "Her shoulders lift as she pulls back a little from the microphone and sings out strongly, her left hand on the stand, her right hand opening toward the room.",
    "She holds the note, then shifts her weight onto her other hip and lets her right hand fall to her side, her left hand loose on the stand, swaying to the band.",
    "Her head bows slightly and her hips sway slowly as she sings softly close into the microphone, her left hand on the stand, her right hand at her side.",
    "Her hips sway slowly from side to side and her shoulders roll with the beat as she sings into the microphone, her eyes looking out over the room, her left hand loose on the stand, her right hand at her side.",
    "Her head tilts slowly to one side as she draws out the long word, her shoulders dipping and her hips rocking gently, her left hand sliding a little down the stand, her right hand drifting with the music.",
    "Her weight shifts from hip to hip as she sings, her left hand sliding slowly back up the stand, her right hand loose at her side.",
    "Her hips sway and her shoulders are loose as she leans back a little in the pause and then in again to sing, her left hand on the stand, her right hand at her side.",
    "Her head tilts and her hips sway slowly as she sings close into the microphone, her eyes half open, her left hand light on the stand, her right hand rising slowly in front of her.",
    "Her shoulders lift and her head tilts back slightly as she sings out the line, her left hand on the stand, her right hand opening toward the room.",
    "In the pause she lets her right hand fall to her side and shifts her weight onto her other hip, her left hand loose on the stand, then leans in to sing again.",
]
P2 = [
    "Her hips sway slowly to the music as she leans in to sing, her eyes looking out over the room, her left hand resting lightly on the stand and her right hand hanging loose at her side.",
    "Her weight shifts onto one hip and her head tilts as she sings softly close into the microphone, her left hand light on the stand, her right hand loose at her side.",
    "Her shoulders roll and dip slowly as she sings, her hips swaying from side to side, her left hand sliding slowly down the stand and back up, her right hand drifting with the music.",
    "She holds the word, then leans back a little and sways with the band, her left hand loose on the stand, her right hand falling to her side.",
    "Her hips sway slowly and her head tilts with the melody as she leans in and sings, her eyes half open, her left hand on the stand, her right hand at her side.",
    "Her shoulders lift as she pulls back a little from the microphone and sings out with feeling, her left hand on the stand, her right hand opening toward the room.",
    "In the pause she shifts her weight onto her other hip and rolls her shoulders with the band, her left hand loose on the stand, her right hand at her side, then leans back in.",
    "Her hips rock slowly as she leans in close and sings with feeling, her left hand drawing the stand a little toward her, her right hand rising slowly in front of her.",
    "Her head tilts back slightly and her hips sway as she sings, her left hand loose on the stand, her right hand drifting down to her side.",
    "She holds the last word, then sways back from the microphone with the beat, her shoulders dipping, her left hand on the stand, her right hand at her side.",
    "Her shoulders lift and her head tilts back as she sings out strongly on the big line, her left hand on the stand, her right hand opening toward the room.",
    "Her right hand falls slowly to her side and her hips sway as she leans in close and sings softly, her left hand loose on the stand.",
    "In the pause her weight shifts from hip to hip and her shoulders roll with the band, her left hand light on the stand, her right hand loose at her side.",
    "Her hips sway slowly and her head tilts to one side as she sings, her eyes looking out over the room, her left hand loose on the stand, her right hand drifting with the music.",
    "Her shoulders dip slowly as she leans in close for the soft line, her left hand sliding a little down the stand, her right hand at her side.",
    "Her weight shifts onto her other hip as she sings softly and then sways back with the band, her left hand sliding back up the stand, her right hand loose at her side.",
    "Her hips sway from side to side and her shoulders roll with the beat as she sings into the microphone, her eyes half open, her left hand on the stand, her right hand rising slowly in front of her.",
    "Her head tilts as she leans in close and sings, her left hand light on the stand, her right hand drifting down to her side.",
    "Her shoulders lift and she pulls back a little from the microphone, singing out strongly, her hips swaying, her left hand on the stand, her right hand opening toward the room.",
    "She closes her eyes, deep in the song, as she holds the long note, her shoulders dipping slowly and her hips rocking from side to side, her left hand loose on the stand, her right hand drifting with the music.",
    "She opens her eyes and her hips sway as she leans back in and sings with feeling, her left hand sliding slowly down the stand and back up, her right hand loose at her side.",
    "She holds the note, then shifts her weight to her other hip and lets her right hand fall to her side, her left hand loose on the stand, swaying to the band.",
    "Her hips sway slowly and her head tilts as she sings softly close into the microphone, her eyes looking out over the room, her left hand on the stand, her right hand at her side.",
    "Her weight shifts from hip to hip as she sings, her left hand light on the stand, her right hand rising slowly in front of her.",
    "Her shoulders roll and her head bows slightly as she sings the line softly, close into the microphone, her left hand on the stand, her right hand drifting down to her side.",
    "Her hips rock slowly as she leans in and sings with feeling, her left hand drawing the stand a little toward her, her right hand at her side.",
    "She holds the word, then sways back from the microphone with the beat, her shoulders dipping, her left hand loose on the stand, her right hand loose at her side.",
    "Her head tilts back slightly as she leans in close again and sings, her hips swaying, her left hand on the stand, her right hand rising slowly toward the room.",
    "Her shoulders lift as she sings, her left hand on the stand, her right hand opening toward the room.",
]
P3 = [
    "Her hips sway slowly to the music as she sings into the microphone, her eyes looking out over the room, her left hand resting lightly on the stand and her right hand hanging loose at her side.",
    "Her shoulders lift and her head tilts back slightly as she sings out the line, her left hand on the stand, her right hand opening toward the room.",
    "Her right hand falls slowly to her side and her hips sway as she sings softly close into the microphone, her left hand loose on the stand.",
    "In the pause she leans back a little and shifts her weight onto her other hip, rolling her shoulders with the band, her left hand light on the stand, her right hand at her side.",
    "Her hips sway slowly and her head tilts with the melody as she leans in and sings softly, her eyes half open, her left hand loose on the stand, her right hand at her side.",
    "Her weight shifts from hip to hip as she sings, her left hand sliding slowly down the stand and back up, her right hand drifting with the music.",
    "She holds the word, then sways back from the microphone with the band, her shoulders dipping, her left hand on the stand, her right hand loose at her side.",
    "Her hips sway from side to side as she leans in close and sings, her eyes looking out over the room, her left hand light on the stand, her right hand rising slowly in front of her.",
    "Her shoulders roll and her head tilts as she sings with feeling, her left hand on the stand, her right hand drifting down to her side.",
    "Her shoulders lift and she pulls back a little from the microphone, singing out strongly on the big line, her hips swaying, her left hand on the stand, her right hand opening toward the room.",
    "Her hips sway slowly as she leans back in and sings softly, her right hand falling to her side, her left hand loose on the stand.",
]
SAX_END = [
    "Her feet stay still and both arms hang loose at her sides, her eyes half closed. Her hips sway slowly and her shoulders dip with the saxophone, her lips closed.",
    "Her feet stay still and both arms hang loose at her sides. She sways gently to the last notes of the saxophone, her head tilting slowly, her lips closed.",
    "The music ends. She stands still at the microphone, both arms loose at her sides, her head bowing slightly, her eyes lowered, her lips closed.",
]
sung = lambda ls: [bn.BASE + l + bn.TAIL for l in ls]
sax = lambda ls: [bn.SAX + l + bn.TAIL for l in ls]
PIECES = {
    "P1": (0.00, 2253, sung(bn.LINES_A + P1)),
    "P2": (86.52, 2333, sung(P2)),
    "P3": (176.12, 2173, sung(P3 + bn.LINES_B) + sax(bn.SAX_B + SAX_END)),
}


def cut(src, dst, t0, t1):
    """Copy src from t0 to t1 seconds, padding with silence past its end."""
    w = wave.open(src); sr, ch, sw = w.getframerate(), w.getnchannels(), w.getsampwidth()
    w.setpos(min(int(t0 * sr), w.getnframes())); n = int((t1 - t0) * sr); d = w.readframes(n)
    d += b"\0" * max(0, n * ch * sw - len(d))
    o = wave.open(dst, "wb"); o.setnchannels(ch); o.setsampwidth(sw); o.setframerate(sr); o.writeframes(d); o.close()


if __name__ == "__main__":
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    names = sys.argv[2:] or list(PIECES)
    tmpl = json.load(open("queue_next.json"))
    warm = copy.deepcopy(tmpl[0]); warm["params"]["seed"] = seed
    tasks, files = [warm], {"eyes_start.png", "drive_warm.wav"}
    for name in names:
        t0, frames, lines = PIECES[name]
        nwin = 1 + (frames - 93) // 80
        assert (frames - 93) % 80 == 0 and nwin == len(lines), (name, nwin, len(lines))
        assert abs(t0 * FPS - round(t0 * FPS)) < 1e-6, name
        cut("drive_vocals.wav", f"drive_{name}.wav", t0, t0 + frames / FPS + 0.2)
        t = copy.deepcopy(tmpl[6])
        t["params"].update(prompt="\n".join(lines), video_length=frames, audio_guide=f"drive_{name}.wav", seed=seed,
                           image_start="eyes_start.png", image_refs=["eyes_start.png"], multi_prompts_gen_type="W")
        tasks.append(t); files.add(f"drive_{name}.wav")
        print(name, f"{t0:.2f}-{t0 + frames / FPS:.2f} s, {frames} frames, {nwin} windows, seed {seed}")
    for i, t in enumerate(tasks):
        t["id"] = i + 1
    tag = "song" if len(names) == 3 and seed == 777 else f"song_{seed}"
    json.dump(tasks, open(f"queue_{tag}.json", "w"), indent=1)
    with zipfile.ZipFile(f"{tag}.zip", "w") as z:
        z.write(f"queue_{tag}.json", "queue.json")
        for f in sorted(files):
            z.write(f)
    print("wrote", f"{tag}.zip", [t["params"]["video_length"] for t in tasks])
