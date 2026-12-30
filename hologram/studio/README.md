# Glass Studio

Glass Studio makes and manages everything that brings a Choom to life on the Looking Glass Portrait:
her pictures, her outfits, and the short clips she plays. It plans clips from a library of actions
that work on the glass, renders them with Wan2GP, checks each one for the usual failures, lets you
keep or drop them, and builds her chosen clips onto the glass. It also brings new Chooms to the glass.

![On the glass: Optic's clips, look by look, with a clip's description on hover](docs/images/glass.jpg)

Open it at **http://127.0.0.1:8767** on the computer the Portrait is plugged into. `launch.sh` starts
it with the hologram (set `HOLOGRAM_STUDIO=0` to skip it), and Choom's Settings → Camera links to it.
To run it on its own, from the hologram folder: `python3 studio/studio.py serve`. Every button and
field explains itself when you hover over it.

**Tutorials**
- [Your first Choom on the glass](docs/tutorial-new-choom.md): from a fresh install to a Choom living
  in the glass, with her own moves.
- [A new outfit for a Choom you have](docs/tutorial-outfit.md): her picture in new clothes, its clips,
  its full body, and onto the glass.
- [Changes of clothes, new moves and new looks](docs/tutorial-changes.md): a nightie slipping to the
  floor, a flannel coming off, a coat for cold days, a move of her own, and clothes she wears only
  when she chooses them.
- [Activities and places with a setting](docs/tutorial-activities.md): Genesis on a stone patio under
  the stars and Eve working out with dumbbells, from the ready-made ideas; an idea of your own; the
  other tools from November 9 (her own moves in every look, re-roll from the glass, the full-body
  slider, asking her for ideas); and clothes she wears only at a place (Genesis's cardigan and blanket
  on the patio, Eve's tee at her workouts).

## How a Choom is made

A Choom on the glass is a set of short clips that all start and end on the same picture of her, so
the glass can play them in any order without a seam. Each clip has depth on every frame, so she
stands in the glass in 3D, and her lips follow her voice over any clip she talks in.

- **Looks.** A look is one picture of her, named `<pose>` or `<pose>@<outfit>`:
  - her main pose (`main`), and a second waist-up pose if she has one (Aloy's hand-down `relaxed`)
  - outfits in a waist-up pose (`main@evening`, `relaxed@cold`)
  - other looks in her usual clothes (Genesis without her motes, `main@plain`)
  - full body (`full`), and an outfit's own full body (`full@dayspandex`)
  - asleep (`asleep`), and asleep in a night outfit (`asleep@nightcold`) or one she chooses (`asleep@chosenunder`)
  - places, named by you: somewhere she goes and stays a while (Genesis's `campfire`, sitting on the
    ground by a fire), framed wide like her full body
  - the empty glass (`gone`), a black picture she walks off into and on from
- **Clips.** A clip's name says what it's for, using the roles in `tools/clip_roles.py`:
  - `idle_glance`: a quiet moment
  - `listen`: listening
  - `talk_nod`: a calm loop to talk over
  - `pose_wink`: a move for a selfie
  - `evening-idle_glance`: the same quiet moment in her evening outfit
  - `eveningdress-change_nightcold_melt`: a change of clothes on screen, from one look to another
  - `nightwarm-fullchange_chosenunder_slip`: the same in her whole figure, from one full body to another
  - `campfire`, `campfire_glance`, `campfirelisten`: her loop at a place, a quiet moment there, listening
  - `to_campfire`, `from_campfire`: sitting down there from her full body, and getting up again
  - `walkoff`, `walkon`, `vanish`, `appear`: off the glass and back on, from her full body (walking)
    or her waist-up look (vanishing)

  The Studio names the clips it plans, so you never have to.
- **Her project file** (`studio/<id>.json` in the workspace) keeps every look and every clip, with its
  prompt, seed, status and older takes, plus her sequence: the list of clips on the glass, her main
  idle first.

A clip moves through five statuses: **planned**, **queued** (in a render), **rendered** (waiting for
review), then **kept** or **dropped**. Only kept clips can go on the glass.

## The page

Each Choom has a button at the top. The number on it is how many clips her glass plays now; it
changes when a build finishes, not when you place clips. Under her name, a line sums her up: clips on
the glass (and how many once the waiting changes are built), looks, clips to review, planned and
rendering. **Work** at the top right is the work list. The address keeps the view
(`#genesis/review/kept`), so a view can be bookmarked or reloaded.

Beside them, **Model** picks the video model new clips render with ([Video models](#video-models)), and
**↻ Restart the glass** closes the glass page and opens it again, for when it hangs or looks wrong. It
asks first and says what a restart would cut off: a Choom talking or about to, a conversation at the
tower, a page that hasn't reported for a while (stuck). The glass goes dark for about 15 seconds and
whoever was on it carries on; switched off with the Glass button, it stays off. It doesn't wait for a
quiet moment the way the reload after a build does. If that reload is already waiting, it goes now
instead, and still tidies up after the build. The restart is a job in the glass lane, so the work list
shows how it went. `launch.sh` kills a page that won't close (Nov 15 2026, the page hung and had to be
killed by hand), and a server that won't let go of its port.

**↻ Restart the Studio** starts the Studio program itself again. Restart the glass and reloading the page
do not do that, so a code fix only loads after this button. It turns amber and says "new code waiting"
when the code is newer than the running program. Renders, builds, pictures and songs carry on and are
picked up again; the glass is not touched. The page reloads by itself when the Studio is back.

### Review

![Review: a new clip flagged by the checks, with what the flag means](docs/images/review.jpg)

Every new clip arrives as a contact sheet, eight frames from first to last; click it to watch the
clip. The automatic checks flag the ways clips go wrong on the glass:

| Flag | What it means |
|---|---|
| **background** | the black around her lifts: fog, a glow, a flash |
| **push-in** | she grows in the frame: the camera moved |
| **color** | her light or colour drifts (sometimes on purpose: Genesis's motes fading) |
| **seam** | the last frame doesn't come back to the first |
| **cut** | a sudden jump: a new shot |

The limits were set on the four Chooms' first 784 clips: they flag 38 of the 46 clips dropped by
eye (the other 8 were dropped for taste) and about 5% of the keepers. Clips that move a lot on
purpose (full body, wind, particles, a look changing on screen) are checked with looser limits.
A clip that walks on or appears from the empty glass is measured backwards, against the frame she's
in. Clips on or off the glass skip **color** and **cut**, because she goes to black on purpose.
Going to or from a place skips **color**, because the light on her changes (a fire flickering up).
About one clip in six fails, so watch them all.

- **Keep** (K), **Drop** (D) or **Re-roll** (R). Space plays the clip; the arrow keys move between
  cards. The note field records why a clip was dropped or what to fix.
- **Re-roll** puts the clip back in the plan under the same name with a new seed. You can change its
  wording or length there before rendering it again. The old take is kept in the clip's history and
  its file in `clips/takes/`. If it was on the glass, keeping the new take puts it back on.
- **Earlier takes** shows on a re-rolled clip's card once the new take has landed: **▶** watches an
  old one, **Use it** brings it back. The old take becomes the clip again, with its seed, status
  (kept, dropped or to review) and note, and goes back on the glass if it was on the glass when it
  was re-rolled. The take it replaces moves to the earlier takes in its place, so you can swap back.
  Its sheet is made again, and its file counts as new, so the next build remakes its depth and
  cut-out. Before the re-roll has rendered, **Keep the old take** in Plan & render does the same.
- After **K**, **D** or **R** the keyboard stays on the next card, and a refresh while you work
  (a render landing a clip) keeps the card you're on and leaves a note you're typing alone.
- The filters show what is **To review**, **Flagged** (rendered and kept clips the checks were unsure
  about), **Kept**, **Dropped** or **All**, for one look or all of them.
- **Make missing sheets** makes sheets and checks for clips that have none.

![The Flagged filter on Aloy's kept clips](docs/images/flagged.jpg)

### On the glass

Each look lists its clips on the glass and its kept clips that aren't, with how many minutes of
quiet moments she has in it before one repeats.

- Drag a clip in to add it, out to take it off, or onto another to swap them. Her main idle always
  stays first.
- Or tap the **+** on a clip to put it on the glass, **−** to take it off (it shows on hover, and
  always on a phone or tablet, where there's no drag and drop).
- **↻** (top right of a clip, on hover) re-rolls it, as **R** does in Review, and opens it in Plan &
  render with its wording ready to change. A clip on the glass comes off at the next build and goes
  back on by itself when you keep its new take; **Keep the old take** there undoes the re-roll.
- **Put all on the glass** adds a look's kept clips at once.
- Hover over a clip to play it; double-click to watch it large.
- The bar at the top says what changed since the last build, and anything that has to be fixed
  first: every waist-up look on the glass needs a loop she can talk over (its base loop), and every
  clip needs its file.
- **Build and put on the glass** makes cut-outs, depth and reliefs for the new clips only. The glass
  reloads at its next quiet moment (no Choom talking), and after that the videos and caches of clips
  that aren't hers any more are cleared away. A build can also wait: **Schedule** builds at a time
  (11 pm, say), and **After the render** builds as soon as the render waiting or running now has
  finished. A build reads her sequence when it starts, so there is never more than one waiting build
  per Choom: clicking again while one waits adds nothing (a new time replaces the old one), and changes
  made while a build runs go into the next one.
- **Full body while she's quiet** (on each full-body look with quiet clips on the glass): how much of her
  quiet time the glass shows her whole figure in it, and so how long she stays there. Left alone, the
  glass cuts to it on about one quiet clip in fourteen and straight back after one clip. At 30% she stays
  about two clips at a time, from 50% about four; the line under it says how soon her quiet clips there
  come round again (an outfit's full body with only a few clips repeats fast at a high setting).
  Talking or listening always cuts back to waist-up, and the stage in a group room never cuts to it.
  It's saved in her project and in `portraits/<id>/prefs.json`, which the glass reads again every
  minute, so it needs no build. **As before** goes back to the glass's own.
- **Home pose** (for a Choom with a relaxed look): the pose she falls asleep from, wakes into and
  changes clothes in. Aloy's is relaxed, hand down. It's kept in her project (`"home"`); clips planned
  from then on take it, and the next build puts it on the glass.

An outfit can only be worn once its waist-up look has a loop she can talk over on the glass. Its full
body (`full@<outfit>`) plays only while she wears the outfit, so build the outfit's waist-up clips
before or with its full-body clips.

Under each look's name a line says how far it is from the glass: kept clips, how many are placed,
how many a build still has to make, and for an outfit whether it has a talk loop placed and about how
long the build of its new clips takes (about 2.5 minutes a clip). The bar warns about the two easy
misses, each with its fix:
- **a look whose kept clips are none of them on the glass** (`main@dayshop: 49 kept clips, none on
  the glass yet`), with **Put them on the glass**: its own clips, the change back out of it and the
  change into it (that one starts in another look, and until Nov 19 2026 it was left off, so Genesis's
  sunset came on with a camera cut instead of its glow);
- **an outfit's full body or asleep look on the glass while she can't wear the outfit**, because its
  waist-up look has no talk loop placed: those clips would never play.

The same line shows on each look's card under Looks.

### Plan & render

![The clip library for a new outfit, with Essentials and eight quiet moments ticked](docs/images/outfit-4-plan.jpg)

Choose a look and pick actions from the library; the packs shown are the ones that suit the look.
Clips she already has are marked, and **Pick the N she doesn't have** ticks the rest of a pack.
Actions marked **uses a hand** need a word about how she frees the hand and puts it back if her pose
holds something (Optic's heart, crossed arms).

| Pack | What's in it |
|---|---|
| Essentials | the loop she talks over, listening, thinking, a long calm loop, a smile, three talking loops |
| Quiet moments | about 40 small things she does while nobody talks |
| Expressions | happy, surprised, sad, concerned (main look and outfits; an outfit without them borrows its nearest smile, raised brows or head tilt) |
| Oops | her face at her own mishap |
| Sleep | dozing off, sleeping, waking, a yawn; needs an asleep look; offered for night and chosen outfits too |
| Windy days | her hair and clothes in the wind, on windy days only; each outfit needs its own |
| Selfie moves | look-at-me moves for a picture she made (her usual looks and outfits; an outfit without them has only its full body's moves, if it has a full body) |
| Full body | moves and twirls for a full-body look |
| Big moves | longer full-body moves, 7 to 15 seconds: dances, turning her back to you, a curtsy, tai chi |
| Picture looks | turning to a picture beside her (usual looks and outfits; an outfit without them glances its way with a quiet clip) |
| Pose changes | moving between her two waist-up poses; shown only for a Choom with a second pose (Aloy's `relaxed`), which the Studio can't make yet |
| A place | in a place look: her loop there (she can talk in it), listening, quiet moments, and the clips to sit down from her full body (`to_`) and get up (`from_`); edit those two to say what appears and goes (the fire flickering up as she sits) |
| This activity's own clips | in a place started from a ready-made idea: its own loop, getting there and back (picking up the dumbbells, the patio fading in around her) and what she does there; they stand in for the place pack's clips by the same name |
| Same clips as her other looks | the clips she has in her other looks in the same frame, to make again here with their wording as it was, one fold for each look. In clothes for a place: everything she has at that place in her other clothes (**Pick the ones she doesn't have** makes the patio in her cardigan in one step), her own moves there too. In an outfit or a full body: only the ones the packs don't offer (her first clips, re-worded ones). Words about the clothes they were made in are marked `check:`; a clip ticked here and in a pack is planned once |
| Walking on and off | in her full body (walk off, walk on) and main look (vanish, appear), once she has the empty glass; her usual clothes only |
| Campfire circle | in a seat look (`circleside`, `circle`): her loop to talk over, listening (toward the middle; a facing seat each way), and quiet moments by the fire (warming her hands palms down, a sip from her mug). Everyone in a group room needs at least the loop for the room to sit around the fire |

**Her own moves** (at the top of the library) are the moves written for her by hand, with Write your
own clip or by Claude through the Studio (Genesis's whisper and beckon, Eve's goodnight kiss), offered in
every look they fit: a waist-up move in her waist-up looks and outfits, a full-body one in her full
bodies. They're listed newest first; each says when it was made and in which looks, or which clip she
has for it here. The wording is the one from her usual clothes when there is one, so it fits most
outfits; a move made for one outfit's clothes says so (`check: sweater`, `check: collar, jacket`) where
the words name something this look doesn't have. Plan it, then **Edit** it in the planned list to make it
fit. Its length and pictures come along.

**Her sisters' moves** (at the bottom, folded away, one fold per sister) are the other Chooms' moves
written by hand, to borrow. Words about something only that sister has are marked the same way (Optic's
kiss: `check: heart, agate`). If she has a move of her own by the same name, the sister's isn't listed.

**Plan for many looks at once** plans the same library actions in many looks in one step, for
instance Expressions and Oops in every outfit. Tick actions (a pack's box ticks all of it) and looks
(**her outfits** and **every Choom's outfits** tick the waist-up outfits), then **Preview**: each
look shows how many clips it would get, how many of those actions it already has, and any it can't
have yet for want of a picture, with the total and its render time. Nothing is planned until you
click **Plan N clips**. A look never gets an action it already has (no numbered copies), so planning
the same set again plans only what's new. Each Choom's own moves are listed there too
(*Genesis's own moves*): tick whisper and her outfits to give her the whisper in all of them, or tick
another Choom's looks to give it to her, with Genesis's wording. The clips then sit in each Choom's Planned list; render
them from there.

**Write your own clip** takes any move that ends where it began: a dance, turning her back to you and
turning around again, a kiss. Choose what the glass uses it for (quiet moment, look-at-me move,
talking loop, oops face, or **Windy day**, which plays only when it's windy) and a length of 5 to 15
seconds. A line under Length says when the wording looks like a lot for the length chosen and may look
rushed (a full turn in five seconds did); it never changes the length, because a guess from the wording
matched only 6 of 14 hand-written moves.

![Writing your own clip: a ten-second dance](docs/images/custom-clip.jpg)

**Pictures for the clip** bring in something she holds or uses, looking the way it really does: a
mug, a flower, a gift. Add up to four from your computer and say which picture holds what, as in New
look: picture 1 is her, and the ones you add are picture 2, 3 and so on, in the order you chose them
(*She lifts the blue fox mug from picture 2 up into view from below the frame, takes a slow sip, and
lowers it back down out of the frame again*). Whatever she takes from them has to leave the frame
again before the end, so the clip ends on her picture. In a waist-up look, up from below the frame
and back down works.

- **How it renders:** a clip with pictures renders with H3's reference model
  (`minimax_h3_ref2va_pdd`), which copies the thing from its picture. Words alone get a lookalike:
  Aloy's fox mug, described in detail, came out a generic one with a black rim, and its rim peeked in
  at the bottom edge at the start and end.
- **Which pictures work best:** one thing on a plain background, filling most of the picture.
- **Where they're kept:** in `clean/` (`<choom>_ref_<when>_<n>.png`). They stay with the clip
  through **Edit** and **Re-roll**, and its planned card shows them.
- **Render order:** clips with pictures go last in a render, so Wan2GP changes models only once
  (loading a model takes about a minute). They take about as long as other clips.

![Write your own clip with a picture: Aloy's sip from a fox mug](docs/images/custom-clip-pictures.jpg)

**Change of clothes** plans a clip from one waist-up look to another in the same pose, rendered from
the first look's picture to the second's (`genesis_eveningdress-change_nightcold_melt`). The glass
plays it instead of the camera cut when she changes between them. Make one each way (into her night
look, and back to her usual clothes for the morning). One motion in five to seven seconds works
best, and a change by magic renders more reliably than clothes moved by hand.

A change can also go from one of her full bodies to another (`genesis_nightwarm-fullchange_chosenunder_slip`),
for one that needs her feet in the frame: a nightie slipping off and pooling on the floor. The glass
cuts to her whole figure for it, as for her other full-body clips, and after it cuts back to her
waist-up look in the new clothes. It plays only while she's on the glass by herself (not in a group
room); otherwise she changes waist-up or with a cut. Both full bodies should be in the same pose and
framing, so make the second as an outfit started from the first (see [New look](#new-look)). The
[changes tutorial](docs/tutorial-changes.md) walks through one.

At one of her places, a change goes between the place and clothes she wears only there, and back
(`genesis_patiochange_coolstargaze_motes`, `genesis_coolstargaze-patiochange_usual_motes`): say that
the place, its light and anything around her stay exactly as they are while her clothes change. **To**
lists only the looks a change from **From** can go to.

**What happens** fills in a first wording from the two looks, to edit: her own way of changing, in the
words her changes on the glass use (Genesis's violet motes, Eve's threads of light, Aloy's golden glow,
Optic's cyan ripple), the garments before and after named briefly (the looks' own lines say the rest),
and at a place that the place stays as it is and she ends in her pose there. It follows **From** and
**To** until you write your own.

![A change of clothes from the burgundy dress to the cold-night look](docs/images/change-clip.jpg)

**Her changes of clothes**, just above Change of clothes, shows every change she has at once, so you
don't have to hunt for them among her clips: a table for each framing a change keeps (waist-up, full
body, each of her places), with a row for the look she changes **from** and a column for the look she
changes **to**. Each square is one way between two looks:

- **green**: a change the glass plays; a darker green one goes on at the next build
- **green outline**: kept, but not on the glass (put it on in On the glass)
- **orange**: rendered, waiting for Review
- **dashed**: planned or queued
- **red ×**: only dropped takes, so the glass still cuts
- **empty**: no change yet, and the glass cuts from one look to the other

A number in a square counts its changes when there's more than one (the glass picks one at random).
Hover a square to see its clips by name. Click an empty one and Change of clothes opens with those two
looks in From and To and a first wording to edit; click a made one to see its clips (hover to play,
click to watch it large) and how the other way stands, with a button to write it if it's missing. The
numbers at the end of each row and the foot of each column count a look's ways out and in, and the row
and column under the pointer light up, so one outfit's changes are easy to follow. The table uses the
same looks as Change of clothes, so a new outfit gets its row and column as soon as it has a picture.

![Her changes of clothes: Aloy's waist-up looks, a row for each look she changes from](docs/images/changes-made.jpg)

![A square clicked: Aloy's change into her coldsweater, and the way back](docs/images/changes-made-pair.jpg)

Each prompt is built from the look's subject line, its keep line, the action, the camera line and the
loop ending. A clip with pictures of its own gets the same lines in the reference model's six-part
prompt: who she is and what each picture shows come first. The pictures are numbered there as the
model counts them, her start and end pictures first, so "picture 2" reaches it as `<Picture 3>`.
Wording that has gone wrong before gets a warning:
- naming an effect you don't want
- breathing words, which bring fog
- "leans in", which pushes the camera in
- camera words outside the camera line
- a clip with pictures whose wording doesn't say which picture holds what, or names one it doesn't have

The planned clips are listed on the right. **Edit** changes what a clip does and how long it is
(5 to 15 seconds); its prompt is rebuilt from the look. **Remove** takes it out of the plan, and on a
re-roll **Keep the old take** goes back to the take she had.

![A planned re-roll opened for editing, with its length](docs/images/planned-edit.jpg)

Then **Render now**, or **Schedule** it for a time (23:00 unless you change it). The glass runs
slower while the GPU renders. Each clip shows up in Review as soon as it lands, with its sheet and
checks, while the rest keep rendering.

### Long moves

A long move is a move of up to a few minutes that a Choom asks for by name: she sits down on the floor,
stays a while, gets back up. It starts and ends on her full body and is made of 1 to 10 **pieces** of
5 to 15 seconds, each an ordinary clip you render, watch, keep or re-roll. Open it under **Plan & render >
Long moves**.

1. **New long move**: a short name for the files (`sit`), what she asks for and what her closet calls it
   ("sit on the floor a while"), what it is in a line, and the full-body look it starts in (her usual
   clothes, or an outfit's full body).
2. **Draft the pieces** (optional): say what happens, start to finish, and the Mac's LM Studio writes a
   first plan of pieces (about 10 seconds). Read it over and change anything.
3. Each piece goes **from** a picture **to** a picture:
   - **her look**: her full-body picture. The first piece starts there and the last ends there.
   - **free**: the piece ends wherever it ends, and the next piece starts on **the last frame before**.
     Easiest: no pictures to make. The camera may zoom in a little as she sits and back out as she
     stands, and a join can jump a little.
   - **a pose**: a picture of her in the middle of the move (sitting on the floor), the same size and
     framing as her look, on black, sent with **Add a pose** and its file button. A piece can go into it,
     stay in it for a moment (from the pose to the same pose) or come out of it. Joins between pictures
     are seamless and the framing stays put.
   Each piece also has its length, **how she starts** (for a piece after a free end: "sitting
   cross-legged on the floor, her hands on her knees") and **what she does**. Between two pieces the
   join is a **cut**, a **dissolve** or a **fade through black** (a quarter second): a little blend hides
   a join that jumps. **Save the pieces** after any change.
4. **Plan** piece 1, **Render** it, watch it in the card, then **Keep** or **Re-roll**. Keeping a piece
   that ends free saves its last frame as the next piece's start; plan the next piece only then. If you
   re-roll a piece later, the pieces after it say **stale** and want a re-roll too. Pieces render on H3
   unless you switch them.
5. When every piece is kept, **Join** makes the move one clip (`<choom>_long_<name>`, kept, with its sheet in
   Review). Tick **on the glass** and build her. Only the joined move goes on the glass: its pieces stay in
   Review and are never offered in On the glass (the Studio refuses to place one, Dec 30).

On the glass she asks for it with glass_move and its name. It waits for real quiet (her whole reply
over, nobody talking), plays at its own speed and she's silent through it; if she speaks, a message
comes in or you talk at the tower, it fades and the glass cuts back to her. Her closet lists her long
moves with their length.

**Other clothes:** pick them in the card's **In** menu: each set of clothes has its own pieces (and pose
pictures), planned from that outfit's full-body look with the same wording. **A sister:** **Copy it to**
gives her the plan, poses and pieces (not the pictures); plan and render them in her look.

**At a place (Dec 29):** a long move can also start and end on a spot of one of her whole-glass places
(Aloy's porch steps: pick `porch` under **at a place** in **Starts in**). The card's menu is then **Under**,
a sky instead of clothes: dusk (the spot's own picture), a clear day, a grey day, snow, night; each sky
has its own pieces, planned from that sky's picture of the spot. Everything else is the same, with these
differences:
- Its pieces keep the place still: each prompt carries the "one fixed view" sentence of her loop at
  that spot under that sky, so only she moves. Free ends work best here (pose pictures would have to be
  made at the spot, under each sky).
- The first piece starts on the spot's picture and the last ends back on it: she can't leave at the end
  (Aloy's "then up and in" becomes settling back on the steps).
- Joined, it's `<choom>_[<sky>-]long_<name>_<spot>` (aloy_skyday-long_steps_porch). The build puts her on
  the place's still picture like her other clips there (two layers), so it can take a few minutes more.
- On the glass she's taken to that spot first (a cut, like arriving), under the sky now, and it plays
  once it's quiet; afterwards she's still at the place. Asked under a sky it isn't made for yet, the glass
  tells her so and puts it on her render list (the wish's **Plan it** points you back here).
- **Copy it to** a sister works when she has the same spot (Genesis has `porch`).

Aloy's "sit on the floor a while" (30 s, three pieces from last frames, one dissolve) was the first.

### Video models

Clips can render with more than one video model; `models.json` lists them. Each has a Wan2GP model for
ordinary clips and one for clips with pictures of their own:

| Model | Ordinary clips | Clips with pictures |
|---|---|---|
| **MiniMax H3**, PDD 8-step, 33B (every clip up to November 15, 2026) | `minimax_h3_fl2va_pdd` | `minimax_h3_ref2va_pdd` |
| **10Eros-Max**, [TenStrip/10Eros-Max](https://huggingface.co/TenStrip/10Eros-Max) beta7 fix1: a merge built on H3, pruned 20B, an 8-step turbo baked in | `minimax_h3_10eros_max_fl2va` | `minimax_h3_10eros_max_ref2va` |

10Eros-Max is H3 underneath, so the same prompts, pictures and checks work, and it uses H3's own text
encoder (Qwen3-VL-32B, layer 50), video VAE and audio VAE, which Wan2GP already has. Only its weights
are new: one 40 GB file (`10Eros_Max_h3_8stepTURBO_beta7_fix1.safetensors`, BF16) for both kinds of
clip. `python3 studio/studio.py models --download 10eros` puts it in Wan2GP's `ckpts/` and checks its
size and sha256. Until it's there, a render with it is refused (rather than spending its first clip
on a 40 GB download). Its two Wan2GP definitions are in `finetunes/`, and the Studio copies them into
Wan2GP's `finetunes/` before a render needs them. That matters because Wan2GP quietly renders a model
type it doesn't know on its base model type instead. Three things about this checkpoint are easy to
get wrong:
- **`qkv_layout: grouped`**: it stores its attention rows grouped (all Q, then K, then V), unlike the
  official interleaved H3 files. This was checked row by row against Wan2GP's pruned H3.
- **PDD, with its heads inside:** like H3's PDD 8-step, it makes 8 passes over a 32-interval grid, each
  merging four learned heads. Its final layer holds all 32 heads (`[32 × 96, 5376]`: head 0 whole, the
  others as differences from head 0), where Wan2GP wants them as a separate heads module. `pdd_heads.py`
  makes that module (`…_pdd_heads_fp32.safetensors`, 88 MB, beside the checkpoint) the first time a
  render needs it. Loaded without it, the model refuses to start (a size mismatch on `final_layer`).
- **No VSA gates:** this file has none, so it runs with dense attention (Euler, flow shift 12, guidance
  1, the card's settings).

Its card warns the Chooms may not look quite like themselves. That's why you choose it clip by clip:
- **Model** at the top sets the default: new clips and re-rolls (**R** in Review, **↻** on the glass)
  are planned on it. Changing it offers to switch the clips planned now too (queued ones keep theirs).
- Each **planned clip** has its model beside its name, to change before it renders. Under the plan,
  **All on** puts every clip planned for her on one model, and the box says how they split.
- A render queues each clip on its own model, grouped so Wan2GP loads each model once.
- **Review** tags a clip made with another model than H3, and every earlier take says its model
  (`take 1 (kept, H3)`). Re-roll a kept H3 clip on 10Eros, compare it with the earlier take, and keep
  whichever is better: **Use it** brings the other one back.

A clip records its model (`"model"` in her project file); one rendered before models could be chosen
has none, and counts as H3. To add a model, add an entry to `models.json` (its Wan2GP model types,
any finetune definitions in `finetunes/`, its weights) and restart the Studio.

### The work list

![The work list: a render running and another waiting for 11 pm](docs/images/outfit-6-rendering.jpg)

Everything the Studio does runs as a job in one of three lanes:

| Lane | Jobs | |
|---|---|---|
| GPU | renders, Klein pictures, builds, a new Choom's still relief | one at a time, in order |
| CPU | contact sheets and checks | beside whatever the GPU is doing |
| Glass | reloading the glass after a build | waits for a quiet moment |

A scheduled job shows what it waits for ("waiting until 11:00 PM", "waiting until the render has
finished"). Waiting, running and paused jobs stay at the top of the list, above the finished ones. The
pill in the corner says what's happening: rendering 12/44, building 30/54, pausing, paused.

A running render or build has a bar and its time left at the pace so far ("about 40 min left"). A
build goes in two steps, each with its own count: step 1 makes the cut-outs for the new clips (the
rest it already has), step 2 the reliefs for the clips that are new or changed. While step 1 runs,
its time left counts step 2 too. Until a clip is done, the estimate is the last build's pace (a new
clip takes about 10 seconds for its cut-out and 40 for its relief), so the first figure is a
guess that settles after a clip or two.

**Cancel** stops a job. The tool it runs is stopped (asked first, then made to stop if it hasn't within
30 seconds), and the lane stays taken ("stopping…") until it really has, so nothing new starts beside
it on the GPU. Cancelling a render puts the clips it hadn't rendered back in the plan.

**Pause** (in the work list's header) pauses the work list. It can't stop a tool halfway without
losing its work, so it says what will happen first and waits for the item that's running to finish:

- **A render** stops once the clip it's on has landed. Its other clips stay queued in the paused job.
- **A build or Klein pictures** finish, then the GPU lane holds.
- **Nothing more starts on the GPU** until you press **Resume**, even when a scheduled time comes; the
  checks of clips already made carry on.

A banner across the page says pausing or paused. **Resume** carries on: a paused render goes on from
the clips it hadn't rendered (as a new queue, `<name>-r2`), after anything queued while it was paused.
So to try something mid-render, pause, queue it (Klein pictures, a few clips), and resume: it goes
first. The pause is kept in `studio/worklist.json`, so it outlasts a restart of the Studio.

**Reloading the glass** after a build is a job of its own. It waits up to ten minutes for no Choom to
be talking; if the glass stays busy (a room the Chooms run at night, say), it tries again five minutes
later, instead of failing the build. Several builds share one waiting reload. Once the glass has
reloaded, `make_alive.py --prune` deletes the old videos, and the cut-out and depth caches of clips
she no longer has (dropped ones, ones re-rolled away).

Jobs are kept in `studio/jobs.json`, and every tool runs in its own session with its process kept in
its job, so jobs survive a reload of the page and a restart of the Studio:
- **A render, a build or Klein pictures keep going** while the Studio is down, and it watches them again
  when it restarts (it checks the process really is that tool before trusting it).
- **A build picks up at the step it was on** (that step runs once more and only redoes what didn't get
  done). A build's output goes to `studio/logs/build_<choom>.log`.
- **Klein's pictures arrive in the look's versions as usual.** If Klein never started, its versions are
  marked failed rather than left "making".
- **A render that finished meanwhile** counts as done if every clip arrived.
- **A render paused partway** stays paused.

If Wan2GP ever writes videos the Studio can't match to a clip (its naming changed, say), the render
fails and names the files instead of quietly planning the clips again.

**Clean up…** (in the work list's header) shows disk use and what nothing uses any more:
- videos of dropped clips
- old takes older than a number of days
- Klein versions no look is waiting on
- finished render queues
- cut-out and depth caches of clips she no longer has (about 300 MB a clip)
- depth maps of clips already on the glass

Each line says what it is and what deleting it costs. Tick what to delete; a second click confirms.
Never deleted: anything a kept, planned, queued or rendered clip uses, a look's picture, versions a
look is waiting on, a queue a job still uses, or the depth of a Choom being built.

**Depth maps.** A build runs Depth Anything on every frame of a new clip and keeps the result beside
it (`alive_depth_<clip>.npy`, about 300 MB for a seven-second clip; the built video is 5 to 9 MB). The
glass never reads them. They only save the 20 seconds a clip takes to make its depth when a build has
to make a clip again unchanged (a new build version, or her main clip changed), so a build now deletes
them once the clips are on the glass, except her main clip's, which every build reads. Set
`"keep_depth": true` in `studio.json` to keep them. A re-rolled clip, or an earlier take brought
back, has a new video, so its depth is made again either way.

**A morning summary on Signal** (optional): when a scheduled render or build, or a run of them, has
finished or failed, the Studio sends one short message through the Choom app, in one Choom's Signal
thread. It lists what ran (a build says how many clips it put on the glass: "Build Genesis (115 new
or changed clips, 531 in all)"), anything that failed and why, what's still going as it's sent
(running, paused, waiting for another job, or scheduled for later), and how many clips wait for review
and how many are flagged. Jobs you start right away don't open a run; they're listed when they end
while a scheduled one's run is open. Anything that ends in the quiet hours (10 pm to 7 am unless you set them) waits
until they're over. Turn it on in `studio.json` (see Setup).

### The Chooms' pictures with H3 Image

The Chooms can make their pictures (selfies, and anything else they draw) with **MiniMax H3 Image**
instead of Forge's Flux.2 Klein: in the Choom app, **Settings > Image > Image engine**. On Nov 15 2026,
Donny's five worst Klein selfies, at four seeds each, came out with extra limbs in 6 of 20 on Klein and
in none on H3 Image, with better faces and fingers, at about the same speed once loaded (35-60 s).

- **The server** is `h3image_server.py`, a systemd user unit (`choom-h3image.service`, port 7870, on at
  boot). It runs WanGP's own Python through WanGP's API and keeps H3 Image pruned 20B loaded between
  pictures, in about 32 GB of system RAM; drawing takes about 20 GB of the card for under a minute.
  Loading takes 70-100 s. WanGP runs from a copy of its settings with the text encoder in INT8
  (`~/.config/choom-h3image/`), so WanGP's own window and the Studio's renders keep theirs.
- **Taking turns with the work list.** Each picture borrows the GPU as a **selfie** job (it shows in
  the job list as "Genesis's selfie"): a clip render running steps aside once the clip it's on has
  landed, as for Run next, the picture is made, and the render carries on by itself. A Klein picture
  finishes first; a build runs on beside it. Before a render or Klein picture starts, the model leaves
  the GPU and the RAM (a render needs nearly all of both), and it loads again once the GPU has been
  idle a minute. So a picture asked for mid-render waits for the clip (a few minutes) and for loading.
- **The token** the app sends is in `~/.config/choom-h3image/token` here and `H3_IMAGE_TOKEN` in the
  Mac's `.env` (both outside git). Its state: `curl localhost:7870/health`.
- **Service Health** in the Choom app checks the engine the Chooms use (Settings > Image, and any
  Choom's own choice over it): H3 Image counts as up while it's ready, drawing, loading or stepped aside
  for a render, and as down when it doesn't answer or runs without its model loaded. Forge is checked
  only while one of them uses it. The Signal bridge's health alerts and the morning briefing use the
  same check.
- **Switching back to Klein** in Settings has the server let go of the GPU and its RAM for good; the
  Chooms' Klein settings were never changed, so their pictures are as before. To take H3 Image away
  altogether: `systemctl --user disable --now choom-h3image`. Its model (21 GB) is in Wan2GP's
  `ckpts/`.

### Looks

![Eve's looks: each picture with the lines her prompts start with](docs/images/looks.jpg)

Each look has its picture and three lines:
- **Subject:** who she is in this look. It starts every prompt and says "a plain pure black
  background".
- **Keep line:** said in every clip of the look, like Genesis's motes staying on her.
- **Loop ending:** how she ends every loop.

An outfit's card also has its **closet words** (see [What the Chooms can ask
for](#what-the-chooms-can-ask-for)). **Save** applies the lines to clips planned from then on and to
the look's clips that are already planned; rendered clips keep their prompts. Clips already queued in a
render (a scheduled one too) keep the prompt they were queued with: Save says how many, and cancelling
that render and rendering again uses the new lines.

An outfit's card also has **She wears**: what she wears in it (from "She now wears" when it was
made; empty on looks made before that, until you fill it in). Changing it and clicking **Save** puts
the new clothes in the Subject line, unless you edited the Subject in the same save, in which case your
Subject stands. A full body made from the outfit adds what it shows below the waist to these clothes.

A waist-up look's card also has **What Klein keeps** of her (`kleinKeep`: her face, Genesis's glasses
and motes, Optic's headphones and heart), copied from the look it was made from and editable there.
New looks made from it start their prompt with that list. A full body or asleep picture adds her
clothes to it, and a full body, which stands relaxed, leaves out what the list says about her arms,
hands or pose (Eve's "her arms crossed in front of her" would keep her arms crossed in every full
body) and keeps what she holds without how she holds it (Optic's heart). The prompt is shown before
Klein runs, so either can still be changed by hand.

**Rename outfit** (on an outfit's cards) gives the outfit a new name: all its looks (`main@`,
`relaxed@`, `full@`, `asleep@`), its clips and their files in `clips/`, sheets and earlier takes move
to it, change-of-clothes clips into it too, since a clip's name says which look it's in. The name
starts with when she wears it (day, hot, evening, cold, night, or chosen), so a rename can change that. It's
refused while any of its clips is queued, placed on the glass or built: take them off the glass and
build first. **Delete look** takes a look out of her project (its picture file stays in `clean/`).
It's refused for her main look and while clips that aren't dropped use it; if only dropped clips use
it, the page asks before deleting them with it. Both ask in the page before doing anything.

#### New look

**New look** makes a new picture with Flux.2 Klein, which makes a few versions; you pick one.

![The new look form for Genesis's burgundy dress](docs/images/outfit-1-new-look.jpg)

| Kind | What it makes |
|---|---|
| An outfit | her in new clothes, in the pose of the look it starts from (`main@eveningdress`); started from one of her full bodies, that outfit's full body in the same pose and framing (`full@chosenunder` from `full@nightwarm`), for a change of clothes in her whole figure |
| Full body | her head to toe: `full` from her usual look, `full@<outfit>` from an outfit |
| Asleep | her with her eyes closed, for the sleep clips: `asleep` from her usual clothes, `asleep@<outfit>` from a night outfit or a chosen one |
| An activity or place | somewhere she goes and stays a while, from her full body or one of her outfits' full bodies: working out with dumbbells in her spandex, a porch swing, a stone patio under the stars. **Start from an idea** (below) fills it in, or name it (`campfire`) and say where she is and how ("sitting on the ground beside a small campfire, her knees drawn up and her hands held out over the flames, palms down, looking up at the viewer"). By a fire, hands warm palms down and move a little; palms up looks like holding something out (Genesis's first campfire). A pass on a picture keeps her hands as they are (Genesis's stayed palms up through three, even with a palms-down picture as the reference); what turned them was a clip from the picture alone, no end picture, in which she turns them over, and its last frame sent from the computer as a new picture for the look ("keep this picture exactly as it is, only sharper") |
| Clothes for one of her places | clothes she wears only at one of her places (`patio@coolstargaze`: Genesis's long cardigan on her patio), from the place's picture: Klein changes only her clothes and keeps the place, its setting and its light. Named like an outfit, by when she wears them there (`cool` + `stargaze`); the same name at two places is the same clothes (Eve's `dumbbells@daytee` and `bike@daytee`). **How she is there** gives her a new pose these clothes need (the blanket held closed at her chest), else she keeps the place's. A wish to wear something that names one of her places has **Clothes for patio** instead of New outfit. See [When she wears what](#when-she-wears-what) |
| The empty glass | a black picture for walking on and off (`gone`); made at once, no Klein |
| A seat at the campfire circle | made as A place named `circleside` (sitting, turned three-quarters toward the left of the picture: an end seat) or `circle` (facing the viewer: a middle seat), from her full body. Say "warm orange light falls on her from the lower left" but leave the word campfire out of the Klein prompt, or Klein draws a fire in (the glass has its own); a fire that slips in comes out with a second pass on that draft ("Remove the flames and the glowing ground ...", started from the draft). Clothes can come from a picture added as a reference (her camping clothes from the trip photo). Around the fire the Chooms are realistic: every seat has natural skin (Genesis's from a pass on the draft with her plain picture as the reference; Optic's without her cyan outline or her heart), and the glass adds no motes there. A face that drifts (Klein starts from her small full-body face) comes back with a pass on the draft that has her main picture's face, cropped close, as the reference (Eve's). A side seat made from her facing one turns her head more than her body; that's enough for the glass. After picking the picture, check the look's subject: it's made from her full body's, so rewrite it for the seat's clothes and skin, and keep the word campfire out of it too. Something in her hands (a mug, as in the photo, or Genesis's notebook) gives her hands a place while she talks; the pack's warm-hands clip has her let go with a hand and hold it palms down toward the warmth, so say how in its wording before rendering |
| A new picture for a look she has | replaces a look's picture, for a truer colour or a better likeness |

- **Start from an idea** (An activity or place): a ready-made one from `activities.json` fills in
  the form: its name, where she is and how, which full body it starts from, whether it has a setting,
  and Klein's instruction. It also brings its own clips to Plan & render (**This activity's own
  clips**): the loop she talks over, how she gets there and back, and what she does there (curls and a
  shoulder press with the dumbbells, looking up at the stars on the patio). The ideas: on the patio at
  night, a porch swing, dumbbells, an exercise bike, yoga on a mat, reading in an armchair. A workout
  starts from an outfit's full body whose name sounds like one (`full@dayspandex`); before she goes
  there, the glass puts that outfit on (with its change clip if it has one), and she comes back in it.
  Everything in the form can still be changed, and new ideas can be added to `activities.json`
  (`does`, `frame`, `setting`, `clips`).
- **A setting around her** (An activity or place): something around her besides black, a stone
  patio, a porch swing, a reading lamp's pool of light, that fades into pure black before the edges
  of the picture. A lit edge shows on the glass as a hard line, and Klein, even when asked, can let the
  paving run off the bottom, so the picture you pick gets its edges faded to black (the bottom only a
  little, so her feet keep their light). Its subject says she is "in a pool of soft warm light that
  fades into pure black all around" instead of on a plain black background. On the glass, the glass's
  own particles (the motes swirling around Genesis, Aloy's embers, Eve's falling code) fade out while
  she's there, or they'd hide the setting (they covered the stars over Genesis's patio); the Studio lists
  her places with a setting in `portraits/<id>/prefs.json` (`scenes`). Her own light, motes included,
  stays. Genesis's patio took two
  rounds: the first had a house wall and a lit window running off the left edge; a second pass from the
  best of them ("take away the wall and the window … only black touches the left, right and bottom
  edges") gave a lit island of flagstones under the stars.
- **Starts from:** the picture Klein edits. Any of her waist-up looks works, an outfit too (Genesis's
  night looks start from her plain look, without her motes). Its look also gives the new look its
  subject, keep line and ending. An outfit can also start from one of her full bodies: Klein changes
  the clothes on her whole figure and keeps her pose, and "She now wears" is everything head to toe,
  feet too (*…, and she is barefoot*). A full body has no keep line of its own, so the instruction
  uses the one of the clothes she's in there, waist-up, without her arms, and adds her pose.
- **Or start from a picture from your computer:** Klein edits that instead; the look above still
  gives the description.
- **More pictures for Klein to use:** a dress, shoes, a purse, a close-up of her face. Her picture
  stays picture 1 (her framing, pose and light); the ones you add are picture 2, 3 and so on, in the
  order chosen. Say which holds what: "she now wears the dress from picture 2 and the sandals from
  picture 3".
- **She wears it on** and **Name** (outfits only): when the glass puts her in it, and a name that
  tells two outfits for the same time apart (`dress` makes `main@eveningdress`). *Only when she
  chooses it herself* makes a `chosen…` outfit, which the glass never puts on by the clock.
- **She now wears:** the clothes, as you'd describe them to someone. For a full body this is **what
  she wears below the waist**; see below.
- **Instruction for Klein:** written for you. It keeps what the start look's own Klein line keeps (her
  face, hair, glasses, motes). Looks made from other looks often have no such line, and then it says
  only "her face, expression, hair and pose": add her signature things, and anything her pose holds.
- **Versions:** two to four, about a minute each. Klein waits behind any render on the GPU.

Klein reads only the instruction. "She now wears" is copied into it, and the new look's subject line
is written from it, so the two always name the same clothes:
- A changed instruction still follows "She now wears": what you type there replaces the clothes after
  "wears" (for a full body, its "She wears …" sentence).
- **Make pictures** fills in a "…" still standing where her clothes go.
- **Make pictures** refuses an instruction that names other clothes than "She now wears", so the
  picture and its clips can't disagree.

**A full body keeps the top from the picture it starts from.** For an outfit's full body, "She now
wears" is what's below the waist (*faded ripped jeans and worn tan work boots*). Words about the top
change the top in the new picture and are said twice in the new look's subject line, so leave them
out, or tidy the subject line afterwards. The new subject line takes the outfit's clothes from its
**She wears**, or, for an outfit made before that field, from its subject line (Eve's flannel full
body lost the flannel before), and says her arms are relaxed at her sides instead of crossed.

The versions appear at the top of Looks; click one to see it large, and **Use this one** makes it the
look. **Discard** throws the versions away and puts their settings back in the form (kind, start
look, when and name, what she wears, the instruction, how many), so the next try is one changed line
away. Pictures sent from your computer have to be chosen again; the discarded files stay in
`clean/drafts/`.

| | |
|:---:|:---:|
| ![The new look form for an outfit's full body](docs/images/outfit-full-body.jpg) | ![Klein's three versions](docs/images/outfit-2-versions.jpg) |
| An outfit's own full body: what she wears below the waist | Pick the version that keeps her most herself |

**A new picture for a look she has** starts from that look's own picture, with an instruction for
natural, neutral colour. When you pick a version, every clip in that look is planned again from it
with a new seed; the old takes stay in each clip's history, and its clips come off the glass until
their new takes are kept. Fix the look's subject line too ("clean neutral light", not "soft warm
light") before rendering.

**Her clothes in another look's pose** (Dec 12): choose the **Look**, then set **Starts from** to another
waist-up look. Klein gets that look's picture and "Change her clothes: she now wears" this look's clothes, so she
stands as she does there (Optic's white tank top, upright with her arms at her sides like her band tee, in
place of the one bent over her heart). When you pick a version the look's **Subject** becomes the other look's
with these clothes in it, so its clips aren't told about a heart the picture no longer has. The line under the
form says which of the two you're getting. (Before this the instruction asked only for truer colour and to
"keep her clothes", so the other look's clothes came back, and the clips changed her into the old Subject's
clothes and back.)

Text typed into a look's card and not yet saved now stays through a redraw of the cards (another tab and back,
a picture picked). It used to go back to the saved text without a word, and Save then saved the old text.

### Places

Her places, a card each (Dec 10; Donny: "a way in the Glass Studio to see, review and build these clips for her
lounge and same for other rooms for the other girls").

- **The lounge** (Genesis) is a show, made outside her looks by the song job (`tools/songs/`): her lounge closet
  (each stage outfit with its views, click one for full size, and how it was made), her wishes for stage
  clothes (**Make it** / Made it / Let go), **+ New stage outfit** and "More views" on each outfit (Dec 12,
  `stage.py`: Klein drafts of her in the clothes, takes of each view ticked, your picks into her lounge closet;
  the steps are in `tools/songs/README.md`, "New stage clothes"), and her songs: on the glass, made and waiting for review (double-click to watch, then the
  **Put on the glass** button under its picture; the big Build button is for her clips, not her songs), what tonight's song will be, and her song wishes. The night's song itself is in
  `songs.py`: at 22:30 her latest song wish renders as a "song" job in the work list, unless other GPU work is due
  or a song waits for review (`studio.json` `"songs": {"auto", "at", "choom"}`). The morning note says how it went.
  While a song is made, the status button (top right, "Idle" when nothing runs) says where it is, for example
  "Song · rendering her pieces 12/116" (windows of about 3 s each), "Song · checking her hands 3/6" (pieces),
  "Song · rendering 2 spots again (a third hand) 1/6", "Song · joining the pieces", "Song · the last checks"; the
  work list under it shows the same with "step 4 of 7" and the time left. A song job started in a terminal
  (`job.py run <sid>`, after `redo` or `patch`) is found within 20 s and shown the same way, marked "started by
  hand, watched here"; nothing else starts on the GPU until it ends (`jobs.outside_songs`, Dec 11).
- **Places she goes and stays a while** (any look with an activity: the patio, by her campfire, at the fence, a
  campfire circle seat) show her picture there and the clothes she wears only there (patio@coolstargazecardigan),
  with their clips: on the glass, kept, to review, planned, and the clips that take her there and back. Its
  warnings come from the same readiness check as On the glass. **Review**, **On the glass** and **Plan & render**
  open those tabs on that place.
- **A place that fills the whole glass** (Aloy's porch, Dec 15; the first one). Her other places are a lit
  island that fades into black. This one is a whole picture, lit to its edges, and it is one place with
  several **spots**, each a look of its own: `porch` (sitting on the steps), `porchchair` (in the chair with
  her coffee), `porchpost` (standing by the post, binoculars at hand).
  - **In her project** each spot's look has `fullFrame` (the picture is not faded at its edges), `world`
    (`"porch"`: the place it belongs to) and, on the spot the place is named after, `worldDoes` (how the
    place is described to her). The ready-made ideas `porch`, `porchchair` and `porchpost` in
    `activities.json` carry these and the spot's own clips.
  - **Its pictures were made outside the form** (Klein through Wan2GP, 1440x1920): an empty porch drawn
    from a photo of the real view, then her added from her full body, then her face redrawn from her
    close-up, because Klein gives a figure that small a stranger's face. Asking Klein to change a finished
    picture's geometry fails; redraw the empty porch with the change and add her again.
  - **Skies.** Each spot has four more looks, `porch@skyday`, `@skygrey`, `@skysnow`, `@skynight` (look
    field `"sky"`); the plain look is dusk. They are the same picture relit, not clothes, and stay out of
    her closet. The glass picks one from the real sun and weather (`living.js` `skyNow`): night when the
    sun is down, dusk within 45 minutes of sunset or sunrise, snow when it is below freezing or snow is
    reported, grey when overcast or raining, otherwise day. `POST :8765/control {"sky":"grey"}` holds one
    for a test, `{"sky":null}` lets go.
  - **Going there.** She asks for the place by its name (`glass_move` "porch"). There is no clip that
    takes her there: the glass cuts to one of its spots under the sky of the hour, and she moves to
    another spot every few minutes, for a stay of about ten.
  - **Clips.** A spot's loop is `aloy_porchchair`, under a sky `aloy_skyday-porchchair`; a move there
    `aloy_skyday-porchchair_sip`. A **walk** from one spot to another is
    `aloy_[skyday-]porchchair_walk_porchpost`, filmed from the post's camera (see *Two layers* below):
    her in the chair as that camera sees her at one end, the post's picture at the other. The glass plays a walk only for that move, never by chance; spots without a
    walk between them change with a cut. In **Plan & render**, a spot's own moves are under *This
    activity's own clips*, and a move made for one sky is offered for the others under *Same clips*.
  - **Give each clip its own seed.** The Studio tells finished files apart by seed. Ten walks planned at
    once shared one seed and came back under each other's names. Re-roll such a group in one go and
    they get seeds of their own.
  - **A camera that strays.** On a full picture the video model sometimes pans, pushes in or cuts to a
    close shot; it is seed luck, so re-roll. Judge it on something solid that she never stands in front
    of (the stone wall), not on the sky: clouds, a flat snow sky and stars read as hundreds of pixels of
    drift that isn't there.
  - **The build holds the scene still** (`tools/make_alive.py` `steady_background`, for clips whose
    looks are in `prefs.json` `steady`). A few pixels of drift and a shimmer in the depth look like the
    whole porch swimming on a hologram. So each frame is set back onto the first, its light evened to
    the first frame's (a lamp's flare otherwise glows in a patch around her), and everything that isn't
    her, colour and depth, comes from the first frame. A walk is held the same way, except that what
    she changes stays changed (the mug she sets down), and the background, the light and the view go
    over from the first frame's to the last frame's as she walks, so the walk ends on the picture the
    next loop starts on.
  - **Two layers** (Dec 17-18; now the porch's way, and the build's own first step). Holding the video's
    background still still left jiggle where the guess of her outline was wrong. Now the place is a still
    picture with her erased, the look's **plate**, and only she comes from the video.
    - **A look in two layers** has `plate` (a picture in `clean/`: `aloy_porchchair_skyday_plate.png`),
      `held` (SAM3 words for what she holds and puts down there, `["mug", "cup"]`) and `touching` (what is
      wrapped round her and moves with her, `["blanket"]` on the steps).
    - **The build** (`build.py` `layers_spec`, then `tools/make_alive_layers.py`, before the cut-outs) makes,
      for each clip at such a look without them, `alive_plate_<clip>.png` (the plate lined up with the clip and
      its light matched once; all clips of a spot share their loop's) and `alive_matte_<clip>.npz` (her and
      what she holds, MatAnyone from SAM3 on the first frame). Then `make_alive.py` builds her over the plate.
      About 20-30 s a clip; a clip already made is skipped, so keeping a new clip at a spot is all it takes.
    - **Walks** are filmed from one spot's camera (the post's shows the chair too), so they have a still
      plate as well. Such a walk has its own picture for the other end (clip `ownPictures`: `{"start":
      "aloy_porchchair_frompost_1.png"}`, her in the chair as the post's camera sees her; `plan.pictures_of`
      keeps it through re-rolls). The plate is that camera's spot's, with what she carries taken off it (the
      mug on the boards: the video brings it, in her hands or set down). There is a camera cut where a walk
      meets the other spot's own view. Older walks, filmed with a moving camera, keep the steadying above.
    - **Made by hand:** the binoculars (`"layers": "own"` on the clip): the strap up to its hook can't be
      followed, so their matte has a zone of its own; the build leaves them alone. Re-rolling one means
      making its matte by hand again (`~/Pictures/Aloy porch drafts/layers/tools/stageE.py`).
    - **A new spot or sky** needs its plate first, made outside the Studio for now (the steps and scripts are
      in `~/Pictures/Aloy porch drafts/layers/README.md`): SAM3 finds her and what she holds, Klein erases
      them three times, each try is filled into the hole with a smooth light correction (not Poisson: it left
      her outline in the sky), a try that still has a person in it is refused, and the one that changes least
      around her wins. A walk filmed from one spot needs the picture of her at the other spot as that camera
      sees her (Klein on the plate, then her laid back onto the plate so the chair stays the plate's; check her
      size against the other skies: a small one made her shrink as she sat down).
    - **A new thing she holds** needs its word in the look's `held`, or it is cut off as she lifts it.
  - **Small face.** She is about a third of the picture's height, so her face is some 75 pixels wide in
    the render and her eyes come out soft. Re-rolls change how, not whether. On the glass it passes.

### When she wears what

An outfit's name tells the glass when she wears it (`OUTFIT_RULES` in `living.js`):

| Name | When |
|---|---|
| `night…` | from 10 pm until she wakes; she sleeps in it if it has its own asleep look. `nightwarm…` when it's 70°F or warmer, `nightcold…` below, chosen when she puts them on and kept until morning |
| `sunset…` | from 15 minutes before sunset to 15 after (Home Assistant's sun), the whole time and ahead of the others; she can choose it any time too. Genesis's desert sunset (`main@sunset`) is one: her day-one picture, made into a look with the Studio's look action |
| `cold…` | under 45°F |
| `cool…` | under 60°F (a cool evening; checked after `cold…`) |
| `hot…` | over 85°F |
| `evening…` | 6 to 11 pm |
| `day…` | a different day outfit each day, taking turns with her usual clothes |
| `chosen…` | never by the clock: only when she asks for it herself (`glass_wear`), until she goes to sleep or changes again; she sleeps in it if it has its own asleep look |

The rules are checked in that order. Temperatures come from your own weather station when Home
Assistant has one (see the [reference](../docs/reference.md)).

- **Visits.** She wears an outfit in visits of about 30 seconds per clip it has (3 to 15 minutes),
  then goes back to her usual clothes for at least 25 minutes. Each outfit also has a daily total of
  two minutes per clip. More clips mean longer visits. A night outfit stays on all night.
- **Changes** happen at a quiet moment, with a camera cut or a change-of-clothes clip made for that
  pair of looks. She changes back to her usual clothes to sleep unless her night outfit (or the
  chosen one she has on) has its own asleep look.
- **Other looks in her usual clothes** (Genesis's `plain`, Optic's `noheart`) take about a third of
  the time she'd otherwise spend in her usual clothes, decided every twenty minutes, and change on
  screen with clips made for them.
- **Clothes she chooses herself** (`glass_wear`) stay on until she goes to sleep or changes again, at
  most until midnight. Day clothes chosen before 10 pm come off then for her night clothes, and so does
  a `chosen…` outfit put on before 10 pm; put on after 10 pm, it stays on until she falls asleep, and
  she changes into her night clothes to sleep. A `chosen…` outfit with its own asleep look
  (`asleep@chosenunder`, with sleep and wake clips) is bedtime clothes she chose: it stays on past
  10 pm, she falls asleep in it, and it stays on until morning, also if she wakes in the night.
- **Clothes for a place** (`patio@coolstargaze`) are worn only there, never in her usual looks, and
  have no visits or daily totals. She arrives at the place in its own clothes; about 20 seconds later,
  at a quiet moment, she changes into the ones their name calls for (the same words: `night…` after
  10 pm first, then `cold…`, `cool…`, `hot…`, `evening…`; `day…` takes turns with the place's own
  clothes from visit to visit; `chosen…` only when she asks), picked once a visit. Asked for with
  `glass_wear`, she goes there and changes into them, and they're hers there for three hours; her usual
  clothes asked for while she's there are the place's own. Before she gets up she changes back, so her
  usual getting-back clip plays. A change clip made for it plays (`patiochange_`); without one, a cut.
  A place with a setting keeps the glass's particles out in its clothes too.
- **Windy days:** wind clips play only when it's windy (a 10-minute average of 12 mph or gusts of 20,
  held for 20 minutes after the last such reading), in the look she has on.

### What the Chooms can ask for

The Chooms can ask the glass for things themselves, with four tools in the Choom app (the
looking-glass skill):

| Tool | What it does |
|---|---|
| `glass_move("a little dance")` | plays a move once, in the clothes she has on, at her next quiet moment on the glass within half an hour |
| `glass_wear("my red dress")` | changes her clothes at her next quiet moment; she keeps them on until bedtime, or until she changes again (day clothes chosen by day: until 10 pm). Clothes she wears only at a place ("my long cardigan"): she goes there and changes into them, and back before she leaves |
| `glass_closet()` | lists her moves and the clothes in her closet, never what she has on (a `chosen…` outfit says it's "worn only when you choose it", clothes for a place "worn only at your patio: you change into it there"); it only lists, and its answer points her to `glass_wear`. Each move comes by its name, with a line about it and how many of her clothes it's rendered in |
| `glass_closet(about: "look out the window")` | one move, looked at closely: what it is, the clothes it has been rendered in, and the ones it hasn't yet |
| `glass_wish("a midnight-blue silk slip dress")` | puts clothes or a move she'd like on her wish list; nothing changes on the glass |

The glass answers from what's built:
- **Moves** are her selfie moves, her full-body clips, and clips named for a move: a dance, a wave,
  a kiss, a curtsy. "Spin around" finds a twirl, and "flip my hair" finds a hair flip. A move plays only
  in the clothes she has on, because each clip is one video in one set of clothes. The answer goes by
  what she has on, or just chose with `glass_wear`:
  - Rendered in those clothes: "On the glass you … at your next quiet moment."
  - Not rendered in them yet: `done: false`, "hasn't been rendered in the clothes you have on yet", and
    the clothes it does exist in. It also goes on **her render list** (below). The answer never names
    what she has on.
  - Only in clothes she can't wear yet: a wish.
- **What a move is called.** A clip is named by a short word (`handyour`, `reddress`, `weightshift`),
  and that word was all the Chooms saw until December 3, 2026, when they read `weightshift` as standing
  quietly and "only in …" as a rule. **Plan & render → What her moves are called** gives each word a
  name that reads after "On the glass you …" and a line saying what it is. The table is one for all
  four (`studio/moves.json` in the workspace; each Choom's copy is `portraits/<id>/moves.json`, not in
  git), since a move written for one sister is rendered for the others under the same word. Two words
  with one name (`lookup`, `lookingyou`) are one move to her. A place's name there is how going to it is
  said ("stand at your fence line"). When you write a clip of your own, name it for the act, not the
  garment: it may be rendered in other clothes later.
- **Her quiet moments are in her closet too.** The small close-up clips the glass plays by itself
  between her words (a push of her glasses, a touch of her hair, a look to the horizon) were never
  listed, so she couldn't see them or ask for one. `glass_closet` lists them as "quiet moments", and
  `glass_move` plays one by name, in the clothes it's rendered in like any move.
- **Her moves by outfit** (Plan & render) is the whole picture: a row for each move, a column for her
  usual clothes and each outfit, a filled square where a clip exists (on the glass, kept, to review,
  planned). An empty square is a pair never rendered; click it and that move is planned in those
  clothes from the clip she has. Rows are sorted by how many of her clothes have the move, so the ones
  that suit any clothes and are nearly complete sit at the top, and one-outfit moves at the bottom.
  **Take off** at the end of a row takes that move off her glass in every set of clothes at
  once (only hers; her sisters keep theirs), for a move she shouldn't do any more (Aloy's tai chi, Dec
  30). The clips stay kept: **Put back** in the same place, or one at a time in On the glass. Build to
  make either so. Once a move is off her glass, **Drop** beside Put back drops its kept clips, so they
  leave On the glass and can't go back on by accident (Review > Dropped can still keep one again).
- **Her render list.** A move she asked for in clothes it isn't rendered in is noted with her wishes as
  "her render list", with how often she asked. **Plan it** plans that move in those clothes from the
  clip she has (her own moves, her sisters', or the library), and it leaves the list by itself once it
  is built and on the glass. This is how what the Chooms ask for sets what gets rendered next.
- **Places** answer to their name and the words of their description: "sit by the fire" finds
  Genesis's campfire once `to_campfire` is built. The glass changes her into her usual clothes if
  need be, cuts to her full body, and she sits down; she stays about ten minutes (`placeMinutes`),
  talking from there if spoken to, then gets up and the glass cuts back. Bedtime, the group stage and
  his turning to another Choom end it sooner. Asked again while she's there, she stays longer.
- **The campfire circle** answers to the fire and a group word: "let's all sit around the fire".
  While the room is talking it sits them all around the glass's campfire for the next hour, if every
  Choom in the room has a seat (Campfire circle); outside a room she goes to her own campfire if she
  has one.
- **Clothes** match an outfit's **closet words**. They're read from what she wears in the look
  ("dress, burgundy, red"), and you can change them on the look's card; empty goes back to the ones
  read from her clothes. A garment, colour or fabric she names must be in the outfit, so "the red
  dress" finds the burgundy one but "a blue silk dress" doesn't find a green one. If two outfits fit
  equally, the one with no garment she didn't name wins ("my tank top" is Eve's tank top on its own,
  not her flannel or overalls over one); after that the glass picks one at random. Night clothes also
  answer to pajamas, bed and their own garments, warm or cold by the weather.
- **Her usual clothes** can be asked for by description as well as by "my usual clothes": "my
  wireframe dress", "my cream blouse". A tie with them goes to them. "Own" beside a garment means that
  garment ("my own green dress" is her green dress).
- **What her closet calls each outfit** (`glass_closet`, and "you change into …") is what she wears in
  it. A look's `closetWearing` says it in other words where the picture's wording isn't for her to read
  (words meant for Klein), and `closetName` is its few words for a list ("denim overalls"; without one
  the glass shortens the description itself). A look in her usual clothes, changed some other way, is named by what she holds there or not:
  Optic's heart-aside look is "your usual clothes, without a glowing fire agate heart". A pose is not
  clothes, so it stays out.

![An outfit's closet words on its look card](docs/images/closet-words.jpg)

Something she asks for and hasn't got becomes a **wish**, and so does whatever she asks for with
`glass_wish`. Her wishes show at the top of Plan & render, with when and how often she asked. Each
has a button to start making it: **Write it** opens Write your own clip with her words in it, turned
from "I" to "she" (what she says in quotes stays hers; read it over, since only the verbs a move is
made of are turned), its short name from her title, and Plan & render switched to a place she names
("PATIO SCENE ..."); **New outfit** opens New look with her words filled in. **Made it** moves a wish to her list of wishes that came true, folded
away under the open ones (`portraits/<id>/wishes_done.json`, with the day it was made); **Let go**
takes one off the list if it won't be made.

**Ask her for ideas for <look>** (beside her wishes, for the look chosen in Plan & render) asks her what
she'd love to do on the glass in that look. The Choom app (`/api/hologram/ideas`, Choom
`lib/glass-ideas.ts`) puts a request in her follow-up queue, due at once, so the Signal bridge wakes her
within a minute, telling her Donny sent it from Glass Studio (not a note of hers). She is told the look
in his words (*the look where you wear a soft heather-grey knit sweater with a loose crew neck, waist
up*; a place by where she is there), that each clip starts and ends on the same picture of her, and to
send three to six ideas with `glass_wish`. They land on this list, each with **Write it**, and she
tells him what she sent on Signal. A second click while one is waiting adds nothing. It names a look in
her closet, never what she has on now, and isn't offered for the empty glass, her seats at the campfire
circle or the clothes that are Donny's alone. It needs `notify.url` in `studio.json` (the Choom app).

![Her wishes on the Plan page](docs/images/wishes.jpg)

The request goes down the hologram's feed and the hologram's server answers it, the way the glass
camera's requests work, so the hologram's computer opens no port. The matching is in
`tools/closet.py`, and the Studio writes `portraits/<id>/closet.json` when a look's words change and
on every build. To try a request by hand, use the hologram's test hook:
`curl -X POST 127.0.0.1:8765/glass -d '{"choom":"genesis","op":"move","what":"twirl"}'`. To forget
every Choom's chosen clothes, use `curl -X POST 127.0.0.1:8765/control -d '{"glassReset":true}'`.

### A new Choom

![The New Choom dialog](docs/images/new-2-dialog.jpg)

**+ New Choom** starts from a picture of her:
1. Klein cleans the picture up into her main picture on black, unless you untick the clean-up.
2. **Put her on the glass** (On the glass) makes her still relief and adds her to
   `portraits/manifest.json`:
   - her cut-out (`tools/make_masks.py <id> <picture>`)
   - depth and plate (`tools/make_depth.py <id> <picture> <name> <colour> <style>`)
   - her mouth (`tools/make_landmarks.py <id>`)

   "OK <name>" at the tower reaches her. A name Whisper mishears can list other spellings in her
   manifest entry's `wake`.
3. Her clips come from the library like everyone else's, and replace the still relief once built.

The [tutorial](docs/tutorial-new-choom.md) walks through all of it.

## Setup

- The hologram running on a Looking Glass Portrait ([hologram README](../README.md)).
- [Wan2GP](https://github.com/deepbeepmeep/Wan2GP) with MiniMax H3 (`minimax_h3_fl2va_pdd`) for clips,
  its reference model (`minimax_h3_ref2va_pdd`) for clips with pictures of their own, and Flux.2
  Klein 9B (`flux2_klein_9b`) for pictures. Other video models, such as 10Eros-Max, are optional
  ([Video models](#video-models)). Its venv also has rembg (U2-Net) and numpy,
  which the cut-outs and checks use.
- A Python with Depth Anything V2 and MediaPipe for `tools/make_alive.py` (Forge Neo's venv here).
- A GPU with room for H3: about 5½ minutes per five-second clip on an RTX PRO 6000 Blackwell.

Settings go in `~/.config/choom-hologram/studio.json` (or the folder in `$HOLOGRAM_CONFIG`). Any key
you leave out uses the default in `config.py`:

```json
{
  "workspace": "~/choom-studio",
  "wan2gp": "~/pinokio/api/wan2gp/app",
  "forge_python": "~/pinokio/api/forge-neo/app/venv/bin/python",
  "video_model": "minimax_h3_fl2va_pdd",
  "reference_model": "minimax_h3_ref2va_pdd",
  "picture_model": "flux2_klein_9b",
  "minutes_per_clip": 2.2,
  "clip_model": "h3",
  "port": 8767,
  "notify": {"url": "http://your-mac.local:3000", "choom": "Aloy", "quiet": ["22:00", "07:00"], "dry_run": false}
}
```

`minutes_per_clip` only sets the time estimates on the page (a model in `models.json` can have its
own). `clip_model` is the model new clips render with; the page's Model menu writes it. `notify` sends the morning summary:
- **url:** the Choom app; empty turns it off.
- **choom:** whose Signal thread it comes in, by name or id.
- **quiet:** when it holds messages, from the first time to the second: whole hours (`[22, 7]`) or
  `"HH:MM"` (`["22:00", "07:10"]` lands the summary just after a 7 am briefing).
- **dry_run:** writes the message to `studio/studio.log` instead of sending it.

Settings for testing:
- `portraits` and `tools` point a test Studio at its own portraits folder and stand-in build tools,
  so it never writes or relaunches the real glass.
- `relaunch_retry_s` (default 300) sets how long a reload waits after finding the glass busy.

The API answers only the Studio page and tools on this machine. A POST must send JSON
(`Content-Type: application/json`), and one from another web page (another `Origin`) is refused. To
use it from a terminal:

```
curl -X POST 127.0.0.1:8767/api/jobs/pause -H 'Content-Type: application/json' -d '{}'
```

The workspace holds four folders. Back it up; clips take hours to make.

| Folder | What's in it |
|---|---|
| `clean/` | each look's picture, pictures sent from your computer, and Klein's versions in `drafts/` |
| `clips/` | every rendered clip, with older takes in `takes/` |
| `queue/` | render queues and their logs |
| `studio/` | one project file per Choom, the contact sheets, the work list (`jobs.json`) |

## Command line

Everything on the page also works from a terminal, run from the hologram folder:

```
python3 studio/studio.py status [CHOOM]                # clips per status, looks, what's on the glass
python3 studio/studio.py packs optic main              # the library's actions for a look
python3 studio/studio.py plan optic main quiet         # plan the quiet moments she doesn't have yet
python3 studio/studio.py plan optic main quiet glance  # or only some actions of a pack
python3 studio/studio.py render optic [--queue NAME] [--model 10eros]   # queue her planned clips (on one model) and render them
python3 studio/studio.py models [--default 10eros]     # the video models, and the one new clips get
python3 studio/studio.py models --download 10eros      # fetch a model's weights into Wan2GP (checked)
python3 studio/studio.py collect                       # pick up finished renders
python3 studio/studio.py review optic [CLIP ...]       # sheets and checks for new renders
python3 studio/studio.py keep optic optic_idle_glance  # or drop
python3 studio/studio.py place optic optic_idle_glance # or remove
python3 studio/studio.py build optic [--no-relaunch]   # put her sequence on the glass
python3 studio/studio.py restart-glass                 # close the glass page and open it again, now
python3 studio/studio.py import [CHOOM ...]            # adopt clips made before the Studio
```

While the Studio is running, `render` and `build` go into its work list, so they take their turn on the
GPU and show on the page; otherwise they run in the terminal.

`import` (`studio/import_existing.py`) reads the old render queues (`queue/<name>.zip` with
`<name>_plan.json`) for each clip's prompt and seed, and the glass's `alive.json` for what's on the
glass.

## Files

| File | What it does |
|---|---|
| `studio.py` | command line |
| `server.py` | the page's server and API (standard library only) |
| `config.py` | settings and workspace paths |
| `project.py` | a Choom's project file: looks, clips, statuses, sequence, closet |
| `prompts.py` | prompt shape, clip lengths, and the wording checker |
| `packs.json` | the clip library |
| `plan.py` | turns library actions, your own clips and changes of clothes into named, seeded clips |
| `render.py` | Wan2GP queue zips (`templates/h3_task.json`), the headless run, collecting outputs by seed |
| `models.py`, `models.json` | the video models a clip can render with, and the Studio's default |
| `finetunes/` | Wan2GP definitions of the models that are finetunes (10Eros-Max), copied into Wan2GP when needed |
| `pdd_heads.py` | a PDD checkpoint's heads, from its final layer into Wan2GP's heads module (run with Wan2GP's Python) |
| `review.py` | contact sheets and automatic checks (needs numpy) |
| `pictures.py` | Klein edits for new looks (outfits, full body, asleep, new pictures, a new Choom) |
| `build.py` | still reliefs for new Chooms; the build's steps (masks, depth and reliefs), her closet, relaunch, prune |
| `jobs.py` | the work list: GPU, CPU and glass lanes, pause and resume, picking jobs up after a restart |
| `notify.py` | the morning summary on Signal |
| `housekeeping.py` | disk use and what nothing uses any more |
| `import_existing.py` | adopts clips made before the Studio |
| `web/` | the page |
| `docs/` | the tutorials and their screenshots |

## Not yet

- **Making a plate in the Studio.** A place in two layers needs each spot's empty picture (its plate), and
  a walk filmed from one spot needs her at the other as that camera sees her. Both are made by hand
  (*Two layers*, under Places). A button on a look ("make its empty place") would run SAM3, three Klein
  erases and the pick, and show the three for a yes.
- **Looks that change more than clothes, on screen.** Genesis's plain look fades her motes away and
  back, and Optic's no-heart look dissolves her heart; both work. A new look of this kind needs change
  clips named in `tools/clip_roles.py` and an entry in `ALT_LOOKS` in `living.js`. The Studio can
  render the clips but can't yet add the entry.
- **Places in other clothes.** A place is in her usual clothes; asked to go there in an outfit, she
  changes first. `campfire@evening` isn't read as a place yet.
- **The campfire circle as a ring.** The circle is an open arc (everyone faces you across the fire).
  A full ring, with one sitting with her back to you and the circle turning to each new speaker, would
  need a profile and a back view of each Choom.
- **Places by themselves.** She goes to a place only when she asks for it. A place she visits on her
  own now and then (by the fire on evenings) would need hours for it, like an outfit's name gives.
