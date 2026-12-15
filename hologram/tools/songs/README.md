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

Mixes, collections and albums (over 10 minutes), instrumentals and duets are set aside, each with the
reason. Men's songs are set aside too: the songs keep the singer's own voice (below), and her converted
voice an octave up sounded hollow and warbly. `catalog_scan.py --reclassify` decides every song again after
a rule changes, without separating the vocals again. On Dec 9, of Velvet Voice's 211:
- 165 fit, all sung by women;
- 19 are mixes or albums, 9 are instrumentals or nearly so;
- 4 are duets, for later. Duets are for later: LongCat 1.6 can drive two
people in one frame from two voice tracks (`speakers_locations`), and Wan2GP can split two singers.

## The overnight job (job.py, Dec 9)

One song from the list to a finished, checked video for Donny's morning review, in stages that pick up
where they stopped (state in `songs/<id>/job.json`, log in `job.log`). Run with `hologram/.venv-songs`
(OpenCV, MediaPipe, SciPy, soundfile, librosa). It calls Wan2GP, Seed-VC, Whisper (the tower's venv) and
Forge in their own Pythons.

    .venv-songs/bin/python tools/songs/job.py new <id>                       # velvet gown, views picked for her
    .venv-songs/bin/python tools/songs/job.py new <id> --views stool,piano,crooner   # or the views in order
    setsid nohup .venv-songs/bin/python tools/songs/job.py run <id> > /dev/null 2>&1 &
    .venv-songs/bin/python tools/songs/job.py status <id>
    .venv-songs/bin/python tools/songs/job.py approve <id>      # after his review: onto the glass

After his review, before `approve`, two ways to put a fault right without the whole night again (each ends
with `job.py run <id>`, which renders only what's missing, then joins and checks again):

    .venv-songs/bin/python tools/songs/job.py patch <id> 171.1-171.4    # a fresh take of that stretch (song seconds): a jerk, a strange face
    .venv-songs/bin/python tools/songs/job.py redo <id> P2              # a whole piece again, after its start picture was put right (~1 h)

A patch's joins can be set by hand after a look at them: in the song's job.json, under the patch, add
`"join": {"in": [start frame, frames, how], "out": [...]}` (song frames at 25 a second; how is `flow` or
`lined`, with `-eased` for a slow start and end), take `join` and `finish` out of `stages`, and run the job
again (8 minutes, no rendering). Say It Slow, Dec 13: the automatic way in (2.6 s into the patch, her head
34 px apart in the two takes) lurched and smeared the microphone. A way in over the patch's first 16 frames
(`[k0 + 1, 16, "flow-eased"]`) was clean, because the patch starts from the piece's own frame and the two
takes are still almost the same there. The rule "at least 10 frames in" did not hold for this one.

**Look at the hands of every new start picture, enlarged, before a song uses it:**
`tools/songs/handcrops.py` writes a sheet of close-ups per stage outfit. "Soft As The Night" (Dec 11) sang
a minute on the stool with six fingers on one hand; the picture had them and nobody saw it at sheet size.
The fix was a Klein edit of that one hand ("redraw the hand that rests on her knee ... a thumb and four
fingers only", four takes, pick by eye; settings in `songs/pictures/oxblood_hand/`), then `redo`.

The same night taught two more things, both fixed in `job.py`. In the view with both hands on the stand
(`crooner`) the hand counter reads her clasped hands as three, so there a third hand only counts when it's
somewhere else (`CLASPED`, `third_hand`). And two third hands a few seconds apart got two patches over the
same windows, which the joiner dissolved into each other (jumps at 2:36, 2:42, 2:44): they're one patch
now, the joiner refuses overlapping patches, and a patch that still has its fault after both re-rolls is
left out instead of joined in.

**Hands that aren't there (You Only Get One, Dec 15).** The Studio said "NOT READY: a third hand is still in at
1:43" and the night spent 90 minutes on two patches (both refused), but the song had no third hand. The
counter had taken the lamp by the piano and the glasses on the bar for hands, once her hair, and had read one
hand twice (a moving hand, the hand round the microphone). `handcount.py` now gives every frame with three or
more hands a second look: a hand has to lie on her (her outline from MediaPipe's selfie segmenter,
`~/.cache/mediapipe/selfie_multiclass_256x256.tflite`; without that file the check is skipped and it says so),
has to have skin under it when her other hands do, and two skeletons over the same fingers are one hand.
`hands.log` ends with what was taken out ("not hands after a second look: 6 not on her, 3 read twice").
Checked on the older songs: Stay Like That's real third hand (4:03 to the end) is still found; the patches
for Stay Like That P1 (0:31) and the lone reads in Say It Slow were one hand read twice.
What the counter still can't see: a grown hand lying exactly on a real one, and the arm at her side in Say It
Slow 4:26 (both hands on the microphone read as one, so the arm made "two"). Donny's eye is the check for those.

1. **audio:** the song as it is, in the singer's own voice. The vocals are separated, then the lead is taken
   apart from the backing singers by a second model (below, "Backing singers"); gated, it drives her lips. (`--voice her`
   converts the lead to her voice with Seed-VC instead; not good enough yet, below.)
2. **words:** Whisper large-v3 word timings, from the original lead (clearer words, the same timing).
   Two passes since Dec 13: one without Whisper's speech detector (right lines and times), and the old one
   with it, which only fills stretches the first missed. The detector alone dropped whole sung lines and
   put first words on the line before (Say It Slow: 47 subtitle lines, most missing a first or last word).
   The subtitles still need a read before they go on YouTube: Whisper mishears sung words.
3. **lines:** the song is split into pieces of about 70 s (90 s at most), overlapping 3.6 s, each seam slid
   up to 8 s onto the longest pause in the singing. Each piece gets a view (below), and `lines.py` writes
   one line per window by the rules from "Just The Echo", worded for that view's hands.
4. **render:** every window its own seed (`run_wgp.py`), a warm-up job first, each piece's voice 0.2 s past
   its video. A piece with specks or black frames is rendered again with a new seed (twice at most). Specks are
   counted against the take's own first frame (its start picture): the ribbed oatmeal knit on arms held wide
   counts as specks too, and on Dec 13 that had piece 1 of Say It Slow rendered three times for nothing.
5. **hands:** the hand counter on every piece. A third hand gets a patch from the piece's own frame, from
   two seconds before to three after, re-rolled once if needed.
6. **join:** the candle flicker on each piece (found from its own picture), then `joins.py`. Between two
   views: a 1.2-s dip through dark in the pause (the lounge lights dim and come up on the new view). A
   cross-fade showed both poses' hands at once for half a second (the Ashtray test, Dec 9). A patch, or two pieces in the same view: placed where the
   takes agree over the whole dissolve, with the sliding blend, face-lined where her head sits differently.
   A patch whose bad stretch runs to the piece's end (or the song's) has no way back out: it stays on from
   its way in, and the next join leaves from it. Until Dec 10 such a patch was "left out" (Stay Like That:
   the clean 4:03-to-the-end patch was rendered, then dropped, and Donny found the third hand).
7. **finish:**
   - the hand, eye and lip checks; a third hand still in is logged as `NOT READY: ... at m:ss-m:ss`
     (the hand counter sees hands, not arms, so every view gets a look by eye too);
   - `~/Videos/Glass shows/Genesis - <title>.mp4`, the lyrics `.srt` and a YouTube description.

**Views (start pictures).** LongCat is made for talking heads and barely moves her, so her pose, eyes and
framing follow the start picture for a whole piece. Songs in the same stage outfit would all look alike
(Donny, Dec 9), and a new hairdo or light wasn't enough: the four first variations looked like one picture.
So every piece of a song gets a physically different view, with a dissolve between them, like a music
video cutting between cameras. `variations.py --poses` makes them with Klein from the outfit's full-size
lounge picture: same gown, same amber lounge, her eyes open and her face calm (a smiling picture keeps her
smiling all song), her face placed where the first song's picture has it. The kept set lives in
`songs/pictures/<outfit>/set.json`. For the velvet gown there are six, his picks of Dec 9:

| View | Pose | Her hands, as every line says |
|---|---|---|
| standing | at the stand, Just The Echo's picture | left on the stand, right free (gestures) |
| stool | seated on a tall bar stool, the stand lowered | left on her knee, right on her thigh (gestures) |
| crooner | leaning in, the stand tilted toward her | both on the stand (no gestures) |
| handheld | the microphone off the stand, at her chin | right holds the microphone, left free (gestures) |
| piano | beside a grand piano | left on its lid, right free (gestures) |
| ~~sideon~~ | taken out Dec 9: its picture reads as three arms and two hands (`velvet/old/`) | |

A line that says a hand is somewhere the picture doesn't have it grows a third hand, so the hands for each
view are fixed in `lines.py` (`POSES`). A new view needs a profile there with the same name. A view listed
in `middle_only` never opens or closes a song (side-on was, before it was taken out). `job.py` gives each piece
the view used least, never the same twice in a row, unless `--views` names them. She can't stand up from
the stool in LongCat; going from the stool to standing is a change of view.

**Lip sync by view (Stay Like That, Dec 10).** Donny found the lips more off than in Just The Echo. Measured
(`lipcheck.py`, how well her mouth follows the voice, 1 = perfectly): Just The Echo 0.56, Stay Like That
0.38. Not a timing shift (under a frame either way), not the prompts (every sung window had a singing line),
not the settings (same queue as Just The Echo), not the start pictures (same face size; Just The Echo's has
parted lips too). It goes by view: handheld 0.59 (the best of either song), stool 0.30 (her mouth opens
about a third less), crooner and piano 0.29-0.30 (her lips don't close between lines), standing 0.40.
"Stay like that" read as "stay right back": LongCat shuts her lips on the short silences of k and t (and in
the singer's pauses), where a real singer's stay open. Two 10-second tests of 1:03-1:13 (`render(...,
drive=, params=)`), Dec 10: the drive with those stops held open (1 of 5 better, 2 worse), and audio
guidance 2.0 (clearer vowels, 2¼ times the render time). Donny: not worth it; the glass's resolution hides
most of it, and the glass is the goal. The songs keep guidance 1.0 and the drive as it is.

**Her lounge closet.** Each folder in `songs/pictures/` is one stage outfit, and together they're her lounge
closet (Donny, Dec 9: stage clothes get their own closet, apart from the clothes she wears on the glass).
`set.json` says whose it is (`choom`), what she calls it (`name`), what it is (`wearing`), the views and her
words for them (`pictures`, `view_words`), the songs sung in it (`used`, filled in by `job.py`), and
`regular`: the outfit of the same clothes in her regular closet, once one is built in the Studio, so it
shows up in both. The glass reads the folders (`tools/closet.py lounge`): `glass_closet` lists them, and
asking about "lounge" gives the closet, its views and her songs. A new stage outfit: a full-size lounge
picture of her in it, `variations.py --poses` for the views, his pick of the takes, and a `set.json` like
velvet's.

Klein couldn't put one hand on her hip: it put both there every time. The hair, turn and blue-light edits
he turned down are in `velvet/old/` (the blue light didn't fit the amber lounge).

`approve` makes the glass clip (816x1088, 24 fps, soft edges), her cut-out and depth relief
(`make_song.py`). It adds the clip to her Studio project with its name in her closet, then relaunches the
glass when it's quiet.

`--test SECONDS` runs the whole chain on that many seconds from her first sung line, in short pieces, to
`songs/<id>_test` and `Genesis - <title> (test).mp4`.

## Her pick, overnight (built Dec 10)

Donny, Dec 9: "driven by code so she picks and the next day there is a proper video". The glass is the goal;
his channel is for the ones that come out well enough.

1. **Her pick.** On the glass she wishes for a song from her list (`glass_wish`, "sing Soft As The Night in my
   slip dress"). The wish is a song wish with the song's id, and the outfit if she named one from her lounge
   closet (`tools/closet.py lounge_outfit`: the telling words of its name, "slip", "oxblood", "velvet").
2. **The night's song.** Glass Studio (`studio/songs.py`, `jobs.py nightly_songs`) looks at 22:30: the song she
   wished for most recently and that isn't made yet starts, in the outfit she named, else the one she has sung
   in least. It's a "song" job in the Studio's work list (GPU lane: it takes turns with renders and builds, can
   be cancelled, Run next works). Not that night if any other GPU job runs or waits by then (his renders come
   first), or while a song waits for his review (one at a time). One song a night. Settings in studio.json:
   `"songs": {"auto": true, "at": "22:30", "choom": "genesis"}`; what it decided is in
   `<workspace>/studio/songs_nightly.json` and on the songs row.
3. **The job** (`job.py run`, all its stages, about seven hours for a 4-minute song): views, lines, render, the
   hand patches, joins, checks, the video in `~/Videos/Glass shows`, and its strip for the Studio.
4. **The morning.** The Studio's Signal note ("the work is done", after the quiet hours) names the song and says
   whether it's ready for review or NOT READY (a third hand still in). In the Studio, Glass > songs: "Made,
   waiting for your review": double-click to watch, **On the glass** to approve (`job.py approve` as a Studio
   job: the glass clip, cut-out, relief, then the glass reloads when she's quiet).

A song by hand: `POST /api/song {"sid": ..., "outfit": ..., "at": epoch}` on the Studio, or `job.py new` +
`job.py run` as before.

**New stage clothes** (in Glass Studio since Dec 12; `studio/stage.py`): her wish for clothes "for the lounge" is
a stage wish. On the Studio's Places tab, the lounge card:

1. **Make it** beside her wish (or **+ New stage outfit**): a name and what she wears, worded for Klein (things to
   see: colour, cloth, length, sleeves, neckline). Klein changes only her clothes on the velvet gown's full
   picture (`variations.py --swap`), three drafts. Pick the one with two arms and her left hand on the stand. It is
   the outfit's `full.png` and its standing view. None right: change the wording, three more.
2. Tick views, **Make takes** (`--poses`, two takes each), and pick one of each. Open them full size for her arms;
   the link under the takes is a sheet of every hand enlarged (`handcrops.py --files`): count the fingers.
3. **Add to her lounge closet** writes `set.json`. She can name it in a song wish from then on.

An outfit she has gets more views, or a new take of one, under "More views" on its row (a replaced view goes to
its `old/` folder). What's being made is in `songs/pictures/<outfit>/making.json`; a discarded new outfit goes
to `songs/pictures/discarded/`.

**More views (Dec 12).** Donny, after three songs: "the only thing that changes is the music and the outfit. It's
like watching the same thing with different music." Five more views, in `views.json` (the list the Studio
offers), `variations.py` (Klein's wording) and `lines.py` (her hands):

| View | Pose | Her hands, as every line says |
|---|---|---|
| lean | leaning back against the piano, the stand in front of her | both on the piano's edge (no gestures) |
| bar | on a stool at the lounge's bar, bottles behind | right holds the microphone, left forearm on the bar (no gestures) |
| bench | on the piano bench, turned to the room | right holds the microphone, left on her knee (no gestures) |
| edge | sitting on the front edge of the stage | right holds the microphone, left flat on the stage (no gestures) |
| closeup | the camera close: head and shoulders | none in the picture |

Test pictures in the velvet gown: `songs/pictures/velvet_newviews/` (sheet in Videos > Glass shows).

**Switched on Dec 12, 2026.** Two 36-second test songs (velvet gown with all five, oatmeal knit with lean,
edge and closeup) ended with no third-hand frames, and Donny said the velvet one looked good, so the
`"new": true` marks came off `views.json` and `job.py` picks these views like the first five. A view marked
`"new"` again is left out unless `--views` names it.

**Test a new outfit before a night uses it.** The view test above says the pose and its hand lines hold; it
says nothing about another outfit's own pictures (the six-finger stool hand was only in the oxblood set). So:
`job.py new <song id> --test 36 --outfit <outfit key> --views <its views>`, then
`job.py run <song id> --test 36`. About 75 to 95 minutes; the video lands in Videos > Glass shows as
"<Choom> - <Title> (test).mp4" and the real song's job is not touched. Each view gets only 6 to 8 seconds, so
it does not show drift over a 70-second piece.

`job.py` now gives each piece the view she has sung in least across **all** her stage clothes (it counted per
outfit, so a new outfit would start again with the same five).

**Not caught by any check yet:** a white puff like the one at 1:35 of Just The Echo; lips that read as other
words (LongCat shuts her lips on the short silences of k and t).

## Her own voice (Dec 9): not ready, the songs keep the singer's

**Where it stands:** a minute of "Then You Left" in her voice, an octave up, sounded "hollow… the range all
over the place, like a poor filter or a cassette left in the sun" (Donny, Dec 9), and a minute of a woman's
song ("Ashtray Confessions", no shift) was made to compare; he judged the voice not ready. So `job.py` keeps
the singer's own voice, and the men's songs are off her list. What follows is how it was tried, for another
day (a better singing model, or a longer sample of her).

Seed-VC (`~/projects/seed-vc`, its own venv, torch 2.10 cu130) converts a singer's separated vocals into
another voice, keeping the melody, from a short sample. Its `inference.py` saves with soundfile here,
because torchaudio 2.10 wants TorchCodec to save.

The sample is 29 s of her voice as the glass plays it (`/speak`), in `songs/voice/genesis_reference.wav`.
Five takes of the first verse of "Just The Echo":
- **A:** her original voice sample. A warble, and only hints of her.
- **B to E:** her glass voice as the sample, varying the diffusion steps (50, 100) and the guidance (0.5,
  0.7, 1.0). Donny found C and E close and both good.

E is the setting kept (`songs/voice/genesis.json`): 100 steps, guidance 1.0 (the strongest pull toward her
voice), melody kept.

A man's song goes up 12 semitones. Tested on "Then You Left": 99.6% of her sung moments land within a
semitone of his melody an octave up.

A song converts in under a minute. The mix that came out clear ("Then You Left, clearer mix", Dec 9) puts
her converted lead over the band:
- a +4 dB lift from 2 to 6 kHz, where consonants live;
- gentle compression;
- her lead 2 dB above the original lead's level;
- only a short reverb (0.5 s, 5% wet). The first mix's long reverb made her words muddy, and her voice
  followed his reverb tails like a whammy bar until it was kept under his lead (`follow()`).

The recipe is in `songs/voice/genesis.json` too. Even so, Whisper misses about twice as many of her words
as the original singer's (13% against 6% in the full mix).

A gravelly lead doesn't work: "That's My Kind of Night" came out strained in her voice, even though its
description says "smooth lounge blues". The song list measures how rough each voice is (`--grit`: pYIN
voicing and spectral flatness over the loud stretches):
- under 0.3 is marked "a bit gritty, worth a listen". Under 0.2 used to set a song aside, while songs were
  sung in her converted voice; with the singer's own voice it's only a note (Dec 9);
- songs Donny has scratched by ear go in `songs/skip.json`, and who sings a song by his ear (woman, man,
  duet or instrumental: Rain Blues has no vocals at all) in `songs/heard.json`. His ear beats the
  description and the pitch.

## Backing singers (Dec 11, 2026)

Donny, after Soft As The Night: "she does mouth the words from the background singers sometimes still". Cause:
the lead was taken as the centre of the stereo vocals, on the idea that backing singers are spread wide. In that
song their echoes ("as the night", "feels easy") sat near the centre too: about 29 s in 31 spots where her lips
followed them, and Whisper wrote their words into her lines as well.

A model made for exactly this splits the vocals into lead and backing singers (the kind used to make karaoke
tracks: `mel_band_roformer_karaoke_aufr33_viperx`, run by the `audio-separator` tool, 38 s for a whole song).

First try: the model's lead as her lip track. Donny listened: "a lot of the lead vocals are cut short... it never
finishes some of the words", and some backing was still there at 0:47.5. Where the backing singers join the
lead, the model gives her word endings to them.

So now (`job.py` `lead_and_backing()` and `alone()`): her lip track is still the centre of the vocals, and the
model only says where the backing singers sing ALONE (its lead silent, its backing stem not, for 0.2 s or more);
her lips rest there. Where they sing with her, nothing changes. The job log lists the spots. If the tool is
missing or fails, the job logs that and uses the centre as it is, so a night's song never stops on it.

Donny listened to this version on Dec 11: "much better completion... use that process in the future". It is the
way for all songs from now on. Not yet seen in a render: if she visibly stops short where her own layered voice
finishes a line, raise `least` in `alone()`.

Setup (once, already done on the NUC): a small Python environment that borrows Wan2GP's PyTorch, so nothing big
is downloaded. If Wan2GP is reinstalled with another Python version, make it again:

    W=~/pinokio/api/wan2gp/app
    $W/venv/bin/python -m venv --without-pip .venv-sep
    echo "$W/venv/lib/python3.11/site-packages" > .venv-sep/lib/python3.11/site-packages/wan2gp.pth
    uv pip install --python .venv-sep/bin/python --no-deps audio-separator==0.49.1

The model file (about 900 MB) downloads itself on first use into `renders/alive/songs/models_sep/`.

To hear the difference for a song: `vocals.wav` in its folder is all the voices, `lead.wav` what drives her lips.

## Subtitles (Dec 11, 2026)

Genesis measured the lyrics file of Soft As The Night: 39 of 79 lines ended 0.10 s after the next began (two lines
on screen at once), one line was two merged ("Another song begins to play I wish this moment"), and a lone "You"
sat 20 s before the first line. `srt()` now ends a line 0.04 s before the next shows, starts a line at "I" after a
pause, and moves a lone unsure word to the front of the line it belongs to. Rewrite a song's file with
`job.py run <sid> --only finish`, or call `srt()` on its `words.json`.
