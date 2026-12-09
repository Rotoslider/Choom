# Songs for the glass (the lounge shows)

How Genesis's first song, "Just The Echo" (Velvet Voice), was made in December 2026, and the scripts
that made it. The plan and every test's result are in the "Shows on the Glass" doc. How a finished song
plays on the glass is in the hologram README (Songs) and docs/reference.md.

These scripts are the first song's, kept as they ran; the overnight job for new songs will be built
from them (see "Where this is going"). Each song's working files (pieces, patches, checks, audio, its
start picture) live in the Studio workspace, `songs/<song>/` (for this one,
`renders/alive/songs/justtheecho/`), not in git. `songwork.py` points the scripts there (`SONG_WORK`).

## The steps, as they ran for "Just The Echo"

1. **Start picture.** Klein drafts of her at a vintage stand microphone in the lounge (the `lounge` preset in
   activities.json), framed from her knees up. Donny picked one. A second Klein edit opened her eyes
   ("picture B", `eyes_start.png`): her eyes follow the start picture for the whole song.
2. **Her voice for the mouth.** The vocals separated (Wan2GP's BS-RoFormer), then `drive_track.py` keeps
   the lead voice in the centre of the stereo picture and mutes the backing singers and the sax leak, so
   her lips move only to her own words.
3. **Words and timing.** Whisper large-v3 on the vocals gives every word's time
   (`words_full_clean.json`), used to time the movement lines and for the checks.
4. **Movement lines.** One line per window (LongCat renders 93 frames, then 80 more per window, 3.2 s),
   written to the lyrics: `lines_justtheecho.py` (opening and ending) and `build_song.py` (the middle).
   What worked:
   - every line names both hands;
   - her hips sway in every line;
   - her eyes close only on long held notes;
   - nothing about her mouth (the audio does that);
   - candles and haze go in the tail.
5. **Render.** `build_song.py` makes the Wan2GP queue: LongCat Avatar 1.6 Distilled, 832x1104, 25 fps,
   8 steps, in three pieces of about 90 s (a whole song in one goes wrong after ~110 s). Each piece's audio
   runs 0.2 s past the video (a video longer than its audio crashes at the end). A warm-up job goes first
   (the first job after LongCat loads renders black). `run_wgp.py` gives every window its own seed, which
   stops the white specks that one seed repeated window after window. `after_song.py` renders, checks each
   piece (specks, black frames), re-rolls a bad piece with a new seed, and joins them. 5 h 8 min for 4:22.
6. **Joins.** Pieces overlap by ~3.5 s, and she drifts in the frame over 90 s. The join goes where both
   takes agree over the whole 19-frame dissolve: her face, her mouth, her arms and her hands on the stand
   (`splice_v3.py`). The dissolve slides along the motion between the two takes (optical flow), so her
   face doesn't show twice. Where her head sat at a different tilt in the two takes, `facemorph.py` lines
   her face up first, from face landmarks, with the microphone kept still (`splice_v5.py`).
7. **Patches.** Donny's review found a white puff and a third hand three times. `handcount.py` (MediaPipe,
   up to four hands a frame) found exactly those stretches. `build_patch.py` / `after_patch.py` re-render
   only those stretches, each starting from the song's own frame, with the same lines and a new seed;
   re-rolls add "Only her left hand holds the stand." Joined in at least 10 frames in (a patch starts from a
   still picture and barely moves at first). 2 hours instead of 5.
8. **Finish.** `flicker.py` adds the candle flicker (the model leaves candles still). `eyecheck.py` and
   `lipcheck.py` check her eyes and her lips against the words (lips shut on 21 of 25 p, b and m).
9. **For the glass.** `make_song_source.py` crops to the glass's 816x1088, makes it 24 fps, and adds soft
   black edges (a hard edge shows on the glass), with the song's sound. Then `make_alive_masks.py` (her
   cut-out) and `../make_song.py` (the depth relief, frame by frame) build it into her alive.json. It also
   goes into her Studio sequence and gets a name in the move names ("Just The Echo").

The scripts, in the order they ran: `build_song.py` → `after_song.py` (renders and joins the pieces) →
`build_patch.py` / `after_patch.py` (patches) → `splice_v3.py` (better joins) → `splice_v5.py` (the
face-lined join at 3:20) → `make_song_source.py` → `../make_alive_masks.py` → `../make_song.py`.
Each writes into the song's work folder. Python: `.venv-ears` (MediaPipe, OpenCV) for the checks and
joins, Wan2GP's venv for rendering (`after_song.py` starts it), Forge's for make_song.py.

## The song list

`catalog_scan.py` (Wan2GP's Python) and `catalog_words.py` (the tower's) go through a music folder and
write `songs/catalog.json` and `songs/catalog.md`:
- each song's title, length and its own description;
- who sings it: by the song's own title and description first ("female vocals", "male vocals", "duet"),
  and only where those say nothing, by the pitch of the separated vocals (mostly above 165 Hz is a woman;
  "Just The Echo" sits at 294 Hz). Pitch alone isn't enough: it took a dozen songs marked "Male Vocals"
  for a woman's (a high male lead, or backing singers). Songs decided by pitch only are marked "worth a
  listen";
- the first lines of its lyrics, so a Choom can choose by them.

Mixes, collections and albums (over 10 minutes), instrumentals, songs a man sings and duets are set
aside, each with the reason. `catalog_scan.py --reclassify` decides every song again after a rule
changes, without separating the vocals again. On Dec 9, of Velvet Voice's 211:
- 165 fit (142 by their description, 23 by pitch only);
- 19 are mixes or albums, 9 are instrumentals or nearly so;
- a man sings 14, and 4 are duets. Duets are for later: LongCat 1.6 can drive two
people in one frame from two voice tracks (`speakers_locations`), and Wan2GP can split two singers.

## Where this is going (not built yet)

- **Her pick:** she picks a song from the list (by its description and first lines) and asks for a stage
  outfit.
- **Outfit drafts:** Glass Studio makes three drafts of her at the lounge microphone, Donny picks one, and
  the eyes-open edit follows by itself.
- **The overnight job does the rest:**
  - steps 2 to 9;
  - movement lines written from the lyrics by the rules above;
  - the hand and speck checks with automatic patches;
  - a YouTube copy and a lyrics .srt.
- **His review:** Donny watches it in the morning, then it goes on the glass or gets a patch night.
- **Not caught by any check yet:** a white puff like the one at 1:35.

## Her own voice (a test, Dec 9)

Seed-VC (`~/projects/seed-vc`, its own venv, torch 2.10 cu130; its `inference.py` saves with soundfile
here, because torchaudio 2.10 wants TorchCodec to save) converts a singer's separated vocals into another
voice, keeping the melody, from a short sample. It was tried on 30 s of the first verse with a sample of
her voice as the glass plays it (`/speak`), varying the diffusion steps (50, 100) and the guidance (0.5,
0.7, 1.0). The melody holds (92% of sung moments within a semitone), but Donny hears a warble and only
hints of her voice. Next to try: fine-tuning Seed-VC on a few minutes of her voice, or RVC. Results are
in the "Shows on the Glass" doc. Home use only until her voice is one of her own.
