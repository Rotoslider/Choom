"""Long moves (Dec 2026): a move of up to a few minutes that a Choom asks for by name, made of 2 to 10 pieces.

Donny's idea (Dec 29): Aloy wants to sit a while, and a move is 15 seconds at most. A long move is planned as
pieces of 5 to 15 seconds, each one a clip of its own that is rendered, kept or re-rolled in Review like any
other, and joined into one clip once they're all kept. It starts and ends in her full-body look (full, or
full@<outfit>), so the glass cuts to it and back like her other full-body moves, and plays it only when she
asks, silent, like a song (living.js).

Each piece goes from a picture to a picture:
  - "look": her full-body look's picture (the first piece starts there, the last ends there);
  - a pose of the move ("sit"): a picture of her in that pose, made for the move, the same size and framing
    as her look (her sitting is smaller in the frame, on the same floor line). A piece can stay in a pose
    (from "sit" to "sit": a moment while she sits);
  - "last" (start only): the last frame of the piece before, which ended free ("to": None, the picture
    rendered from her start alone, wherever she ends). Donny liked this for Aloy's sit (Dec 29: "I didn't
    mind the zoom in at the beginning or the zoom out at the end"). A free piece's last frame becomes the
    next piece's start when it's kept; re-rolling it again makes the pieces after it stale.
Between pieces the join is "cut" (the next piece's first frame, the same picture as the one before's last, is
dropped), "dissolve" or "fade" (through black), JOIN_SECONDS long: a little blend hides a join that jumps.

The move lives in the project's "longMoves" {key: {name, about, look, poses: {pose: {about, pictures:
{outfit or "": file}}}, pieces: [{from, to, text, seconds, join, startsAs}], joined: {outfit or "": {...}}}};
its pieces are clips <choom>_[<outfit>-]longpiece_<key>_<n> with "longMove": key, "longPiece": n, and the
joined move is <choom>_[<outfit>-]long_<key> (tools/clip_roles.py: moods long / longpiece).

At a place (Dec 29: Aloy wished to "sit on the porch steps a while"): a long move can start and end on a spot of
one of her whole-glass places instead (look "porch", the steps; "world" in the move), under each sky the way a
full-body one is made in each outfit (porch@skyday: its "outfit" is the sky). Its pieces show the place as one
fixed view (the sentence of her loop there), its joined clip is <choom>_[<sky>-]long_<key>_<spot> so the glass
knows where it starts (clip_roles), and the build puts it on the place's still picture like her other clips
there (build.layers_spec: from and to the same spot). On the glass she's taken to that spot first (living.js)."""
import json
import re
import subprocess
import time

import prompts
from config import CLIPS, PICTURES
from project import MOVE_NAMES_FILE, move_names, next_seeds

MAX_PIECES = 10
JOINS = ("cut", "dissolve", "fade")
JOIN_SECONDS = 0.25
FPS = 24
KEY = re.compile(r"[a-z][a-z0-9]{0,23}")
LOOK, LAST = "look", "last"


def moves(proj):
    return proj.data.setdefault("longMoves", {})


def look_of(move, outfit=None):
    return f"{move['look']}@{outfit}" if outfit else move["look"]


def piece_name(proj, key, n, outfit=None):
    return f"{proj.id}_{outfit + '-' if outfit else ''}longpiece_{key}_{n}"


SKY_NAMES = {"": "dusk", "skyday": "a clear day", "skygrey": "a grey day", "skysnow": "snow", "skynight": "night"}


def at_place(move):
    """Its world ("porch") for a long move at a spot of one of her places, else None (her full body)."""
    return move.get("world")


def joined_name(proj, key, outfit=None):
    move = moves(proj).get(key) or {}
    spot = f"_{move['look']}" if at_place(move) else ""  # where it starts, for the glass (clip_roles)
    return f"{proj.id}_{outfit + '-' if outfit else ''}long_{key}{spot}"


def place_spots(proj):
    """Her spots at whole-glass places that a long move can start from: {look: world}, a look with a world,
    a picture and a still picture of the place without her (its plate)."""
    return {k: v["world"] for k, v in proj.looks.items()
            if "@" not in k and v.get("world") and v.get("picture") and v.get("plate")}


NAME_MAX = 70


def clean_name(name):
    """What she asks for, checked: a short phrase without quotes around it (Dec 29: Donny pasted Aloy's whole
    wish there, "a long one, a few minutes: sitting on the porch steps with my elbows ...")."""
    name = (name or "").strip().strip("\"'\u201c\u201d\u2018\u2019").strip()
    if not name:
        raise ValueError("say what she asks for: a short phrase, like sit on the porch steps a while")
    if len(name) > NAME_MAX:
        raise ValueError(f"what she asks for is a short phrase (at most {NAME_MAX} letters, this is {len(name)}): "
                         f"put the rest in What happens")
    return name


def rename(proj, key, name, about=None):
    """A new name (what she asks for) and line about it; her closet's name for it too, once it's joined."""
    move = moves(proj)[key]
    move["name"] = clean_name(name)
    if about is not None:
        move["about"] = about.strip()
    table = move_names()
    if f"long{key}" in table:
        table[f"long{key}"] = {**table[f"long{key}"], "name": move["name"], **({"about": move["about"]} if move.get("about") else {})}
        part = MOVE_NAMES_FILE.with_suffix(".part")
        part.write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n")
        part.replace(MOVE_NAMES_FILE)
    return move


def remove(proj, key):
    """Forget a long move: its planned pieces go with it; rendered or kept ones stay as clips (Review shows
    them). Not while it's on the glass or a piece is rendering. Returns lines for the page."""
    move = moves(proj)[key]
    clips = {n: c for n, c in proj.clips.items() if c.get("longMove") == key}
    if any(c["status"] == "queued" for c in clips.values()):
        raise ValueError("a piece of it is rendering: let it finish (or cancel it) first")
    on = [j["clip"] for j in move.get("joined", {}).values() if j["clip"] in proj.sequence]
    if on:
        raise ValueError("it's on the glass: untick on the glass and build her first, then remove it")
    planned = [n for n, c in clips.items() if c["status"] == "planned"]
    for n in planned:
        proj.unplan(n)
    kept = [n for n in clips if n not in planned]
    del moves(proj)[key]
    return [f"{move['name']}: removed" + (f", with {len(planned)} planned piece{'s' * (len(planned) != 1)}" if planned else "")
            + (f"; {len(kept)} rendered clip{'s' * (len(kept) != 1)} stay in Review" if kept else "")]


def create(proj, key, name, about="", look="full"):
    """A new long move. key: a short word for its file names ("sit"); name: how she asks for it."""
    name = clean_name(name)
    if not KEY.fullmatch(key or ""):
        raise ValueError("the move's key is a short lowercase word (letters and digits), like sit")
    if key in moves(proj):
        raise ValueError(f"{proj.id} has a long move {key} already")
    if look not in proj.looks or not proj.looks[look].get("picture"):
        raise ValueError(f"no {look} look with a picture to start from")
    world = place_spots(proj).get(look)
    if not (look == "full" or look.startswith("full") or world):
        raise ValueError("a long move starts and ends in her full body (the full look) or at a spot of one of her places")
    moves(proj)[key] = {"name": name.strip(), "about": about.strip(), "look": look, "poses": {}, "pieces": [],
                        "joined": {}, "created": time.strftime("%Y-%m-%d %H:%M"), **({"world": world} if world else {})}
    return moves(proj)[key]


def check_pieces(move, pieces):
    """The pieces as given, checked: each from a picture to a picture, the first from her look, the last to it."""
    if not 1 <= len(pieces) <= MAX_PIECES:
        raise ValueError(f"a long move has 1 to {MAX_PIECES} pieces")
    poses = set(move["poses"])
    out = []
    for i, p in enumerate(pieces):
        start, end = p.get("from") or LOOK, p.get("to")
        if i == 0 and start != LOOK:
            raise ValueError("the first piece starts on her look")
        if start == LAST and (i == 0 or pieces[i - 1].get("to") is not None):
            raise ValueError(f"piece {i + 1} starts on the last frame of the one before, which must end free")
        if start not in (LOOK, LAST, *poses):
            raise ValueError(f"piece {i + 1} starts on {start}: no such pose")
        if end is not None and end not in (LOOK, *poses):
            raise ValueError(f"piece {i + 1} ends on {end}: no such pose")
        if i == len(pieces) - 1 and end != LOOK:
            raise ValueError("the last piece ends on her look, so she's back where the glass cut from")
        if i > 0 and start not in (LAST,) and pieces[i - 1].get("to") not in (start,):
            raise ValueError(f"piece {i + 1} starts on {start} but the one before ends on {pieces[i - 1].get('to') or 'free'}")
        seconds = int(p.get("seconds") or 10)
        if seconds not in prompts.SECONDS:
            raise ValueError(f"piece {i + 1}: a piece is {', '.join(map(str, prompts.SECONDS))} seconds")
        join = p.get("join") or "cut"
        if join not in JOINS:
            raise ValueError(f"piece {i + 1}: a join is {', '.join(JOINS)}")
        text = (p.get("text") or "").strip()
        if not text:
            raise ValueError(f"piece {i + 1} says what she does")
        out.append({"from": start, "to": end, "text": text, "seconds": seconds, "join": join,
                    **({"startsAs": p["startsAs"].strip()} if (p.get("startsAs") or "").strip() else {})})
    return out


def set_plan(proj, key, pieces, poses=None):
    """The move's poses ({pose: about}) and pieces. A pose keeps its pictures; a piece already planned or
    rendered keeps its clip but is planned again with the new wording when it changed."""
    move = moves(proj)[key]
    if poses is not None:
        for pose, about in poses.items():
            if not KEY.fullmatch(pose) or pose in (LOOK, LAST):
                raise ValueError(f"a pose is a short lowercase word, not {pose!r}")
            move["poses"].setdefault(pose, {"pictures": {}})["about"] = about.strip()
        for pose in list(move["poses"]):
            if pose not in poses:
                del move["poses"][pose]
    move["pieces"] = check_pieces(move, pieces)
    return move


def set_pose_picture(proj, key, pose, file, outfit=None):
    """A picture of her in a pose of the move (in clean/), for her look or an outfit's."""
    move = moves(proj)[key]
    if pose not in move["poses"]:
        raise ValueError(f"no pose {pose} in {key}")
    if not (PICTURES / file).is_file():
        raise ValueError(f"no picture {file} in clean/")
    move["poses"][pose]["pictures"][outfit or ""] = file


def appearance(subject):
    """Her look's subject line without how she stands: "A young woman with ..., wearing ..., glows softly
    against a plain pure black background" (the pose words after it are the piece's own)."""
    m = re.search(r"^(.*?\bbackground)\b", subject)
    return m.group(1) if m else subject.rstrip(". ")


PLACE_POSE = re.compile(r", (?:she is )?(?:sitting|standing|lying|leaning|kneeling|perched|curled|seated|lounging|reclining|stretched|resting)\b")


def place_appearance(subject):
    """Her look's subject line at a place without how she is there: "A young woman with ..., wearing ..., is lit by
    a warm lantern ... behind her" (every place look of the four has its pose words after a comma, Dec 29)."""
    m = PLACE_POSE.search(subject)
    return subject[:m.start()] if m else subject.rstrip(". ")


FIXED_VIEW = re.compile(r"The picture is one fixed view:.*?only she moves\.")


def fixed_view(proj, look):
    """The sentence that holds the place still in her clips there ("The picture is one fixed view: the porch, the
    steps, ... and only she moves."), from her loop at that spot under that sky, else a plain one."""
    for c in proj.clips.values():
        if c.get("from") == c.get("to") == look:
            m = FIXED_VIEW.search(c.get("prompt") or "")
            if m:
                return m.group(0)
    return ("The picture is one fixed view: everything around her stays exactly where it is in the frame and exactly "
            "the same size from the first moment to the last, and only she moves.")


def number_word(n):
    return {5: "five", 6: "six", 7: "seven", 10: "ten", 12: "twelve", 15: "fifteen"}.get(n, str(n))


def prompt_for(proj, move, i, outfit=None):
    """A piece's prompt in the Studio's form (prompts.py): one locked-off take, who she is and how she starts,
    what she does, how it ends."""
    name = look_of(move, outfit)
    look = proj.looks[name]
    p = move["pieces"][i]
    place = at_place(move)
    if p["from"] == LOOK:
        subject = look.get("subject", "").rstrip(". ")
    else:
        starts = p.get("startsAs") or (move["poses"].get(p["from"], {}).get("about") if p["from"] != LAST else "")
        subject = (place_appearance if place else appearance)(look.get("subject", "")) + (f", {starts}" if starts else "")
    seen = "she stays in view the whole time" if place else "her whole body stays in view the whole time"
    if p["to"] == LOOK:
        ending = ("She ends exactly as the picture at the end shows her, back in the same place and pose as at the start." if place else
                  "She ends exactly as the picture at the end shows her, standing relaxed in the same place, facing the viewer, her whole body in view.")
    elif p["to"] is None:
        ending = "She ends calmly and holds still for a moment, " + ("still in view." if place else "her whole body in view.")
    elif p["to"] == p["from"]:
        ending = "She stays in the same place and ends exactly as she began."
    else:
        ending = "She ends exactly as the picture at the end shows her."
    text = p["text"].rstrip(". ") + "."
    view = f" {fixed_view(proj, name)}" if place else ""
    return (f"integrated_multimodal_description: [Shot 1] A {number_word(p['seconds'])}-second single take with a locked-off "
            f"camera and no cuts. {subject}.{view} {text} The camera stays locked off, framed exactly as at the start, and never "
            f"zooms or pushes in; {seen}. {ending}\n"
            f"overall_soundscape: Near silence, " + ("soft quiet surroundings." if place else "a soft room tone."))


def picture_for(proj, move, key, i, side, outfit=None):
    """The picture a piece starts (side "from") or ends (side "to") on, or None (ends free / last frame not made yet)."""
    p = move["pieces"][i]
    which = p[side]
    if which == LOOK:
        return proj.looks[look_of(move, outfit)]["picture"]
    if which is None:
        return None
    if which == LAST:
        f = last_frame_file(proj, key, i, outfit)
        return f if (PICTURES / f).is_file() else None
    pics = move["poses"][which]["pictures"]
    return pics.get(outfit or "") or None


def last_frame_file(proj, key, i, outfit=None):
    """clean/ file for the last frame of piece i (0-based) - 1, the one a piece starting on "last" begins with."""
    return f"{piece_name(proj, key, i, outfit)}_last.png"


def plan_piece(proj, key, n, outfit=None):
    """Plan piece n (1-based) of a long move as a clip, from its pictures as they are now. A piece already
    planned is planned again (new wording, pictures); a rendered or kept one is left alone (re-roll it)."""
    move = moves(proj)[key]
    i = n - 1
    if not 0 <= i < len(move["pieces"]):
        raise ValueError(f"{key} has no piece {n}")
    look = look_of(move, outfit)
    if not proj.looks.get(look, {}).get("picture"):
        raise ValueError(f"no {look} look with a picture")
    p = move["pieces"][i]
    start = picture_for(proj, move, key, i, "from", outfit)
    if not start:
        raise ValueError(f"piece {n} starts on {p['from']}: " + ("keep piece %d first (its last frame is the start)" % (n - 1)
                                                                  if p["from"] == LAST else "that pose has no picture yet"))
    end = picture_for(proj, move, key, i, "to", outfit)
    if p["to"] is not None and not end:
        raise ValueError(f"piece {n} ends on {p['to']}: that pose has no picture yet")
    name = piece_name(proj, key, n, outfit)
    c = proj.clips.get(name)
    if c and c["status"] in ("queued", "rendered", "kept"):
        raise ValueError(f"{name} is {c['status']}: re-roll it to render it again")
    seconds = p["seconds"]
    fields = dict(prompt=prompt_for(proj, move, i, outfit), action=p["text"], seconds=seconds,
                  frames=prompts.SECONDS[seconds][0], start=start, end=end,
                  ownPictures={"start": start, "end": end}, longMove=key, longPiece=n, queue=None,
                  # H3 by default (the page can switch it): the long-move tests ran on it, it holds her face on
                  # full-body clips better than 10Eros (Donny, Nov 15), and its start-only clips are tested.
                  model=proj.look_model(look) or "h3", **{"from": look, "to": look})
    if c:  # planned or dropped: planned again
        if c["status"] == "dropped":
            proj.reroll(name, next_seeds(1)[0])
        c.update(fields)
        c["status"] = "planned"
    else:
        proj.add_clip(name, seed=next_seeds(1)[0], **fields)
    return name


def after_status(proj, names):
    """A piece kept or re-rolled: a kept piece that ends free hands its last frame to the next piece
    (clean/<next piece's last-frame file>); a later piece planned from an older one is planned again, and
    a rendered or kept one is marked stale (its start no longer matches). Returns lines for the page."""
    said = []
    for name in names:
        c = proj.clips.get(name)
        if not c or not c.get("longPiece") or c.get("longMove") not in moves(proj):
            continue
        key, n = c["longMove"], c["longPiece"]
        move = moves(proj)[key]
        outfit = outfit_in(proj, name, key, n)
        if n >= len(move["pieces"]) or move["pieces"][n - 1]["to"] is not None:
            continue
        if move["pieces"][n]["from"] != LAST:
            continue
        nxt = piece_name(proj, key, n + 1, outfit)
        out = PICTURES / last_frame_file(proj, key, n, outfit)
        if c["status"] == "kept":
            take = CLIPS / f"{name}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.5", "-i", str(take), "-update", "1", "-q:v", "1", str(out)], check=True)
            stamp = c.get("seed")
            later = proj.clips.get(nxt)
            if later and later.get("handedFrom") != stamp:
                if later["status"] == "planned":
                    plan_piece(proj, key, n + 1, outfit)
                elif later["status"] in ("rendered", "kept"):
                    later["stale"] = True
                    said.append(f"{nxt} started from an earlier take of piece {n}: re-roll it")
            if later is not None:
                later["handedFrom"] = stamp
            said.append(f"piece {n}'s last frame is piece {n + 1}'s start")
    return said


def outfit_in(proj, name, key, n):
    stem = name.removeprefix(f"{proj.id}_").removesuffix(f"longpiece_{key}_{n}")
    return stem.rstrip("-") or None


def pieces_of(proj, key, outfit=None):
    """[{n, name, status, start, end, stale, seconds, join}] for the page."""
    move = moves(proj)[key]
    out = []
    for i, p in enumerate(move["pieces"]):
        name = piece_name(proj, key, i + 1, outfit)
        c = proj.clips.get(name) or {}
        out.append({"n": i + 1, "name": name, "status": c.get("status", "unplanned"), "stale": bool(c.get("stale")),
                    "start": c.get("start") or picture_for(proj, move, key, i, "from", outfit),
                    "end": c.get("end") if c else picture_for(proj, move, key, i, "to", outfit),
                    **p})
    return out


def frame_count(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                        "stream=nb_read_frames", "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return int(r.stdout.strip())


def join(proj, key, outfit=None):
    """Every piece kept: one clip, clips/<choom>_[<outfit>-]long_<key>.mp4, kept (Review shows it; Place and
    Build put it on the glass). Returns its name."""
    move = moves(proj)[key]
    pieces = pieces_of(proj, key, outfit)
    waiting = [p for p in pieces if p["status"] != "kept" or p["stale"]]
    if waiting:
        raise ValueError("every piece is kept first: " + ", ".join(f"piece {p['n']} ({'stale' if p['stale'] else p['status']})" for p in waiting))
    files = [CLIPS / f"{p['name']}.mp4" for p in pieces]
    lengths = [frame_count(f) for f in files]
    d = JOIN_SECONDS
    inputs, graph, cur, total = [], [], "[0:v]", lengths[0] / FPS
    for f in files:
        inputs += ["-i", str(f)]
    # Every link in one timebase (1/FPS): xfade refuses a concat's output (1/1000000) beside a clip's (1/24).
    norm = f"fps={FPS},format=yuv420p,settb=1/{FPS}"
    graph.append(f"[0:v]{norm},setpts=PTS-STARTPTS[v0]")
    cur = "[v0]"
    for k in range(1, len(files)):
        how = move["pieces"][k - 1]["join"]
        if how == "cut":  # its first frame is the picture the one before ended on
            graph.append(f"[{k}:v]{norm},trim=start_frame=1,setpts=PTS-STARTPTS[p{k}]")
            graph.append(f"{cur}[p{k}]concat=n=2:v=1:a=0,settb=1/{FPS}[v{k}]")
            total += (lengths[k] - 1) / FPS
        else:
            graph.append(f"[{k}:v]{norm},setpts=PTS-STARTPTS[p{k}]")
            kind = "fade" if how == "dissolve" else "fadeblack"
            graph.append(f"{cur}[p{k}]xfade=transition={kind}:duration={d}:offset={total - d:.4f}[v{k}]")
            total += lengths[k] / FPS - d
        cur = f"[v{k}]"
    name = joined_name(proj, key, outfit)
    out = CLIPS / f"{name}.mp4"
    part = out.with_suffix(".part.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", cur,
                    "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-r", str(FPS), str(part)], check=True)
    part.replace(out)
    frames = frame_count(out)
    look = look_of(move, outfit)
    fields = dict(prompt=f"A long move joined from {len(files)} pieces: {move['name']}", action=move["name"],
                  seconds=round(frames / FPS, 1), frames=frames, start=proj.looks[look]["picture"],
                  end=proj.looks[look]["picture"], longMove=key, joinedFrom={p["name"]: proj.clips[p["name"]].get("seed") for p in pieces},
                  rendered=time.strftime("%Y-%m-%d %H:%M"), queue=None, **{"from": look, "to": look})
    if name in proj.clips:
        proj.clips[name].update(fields)
        proj.set_status(name, "kept")
    else:
        proj.add_clip(name, seed=None, **fields)
        proj.set_status(name, "kept")
    move["joined"][outfit or ""] = {"clip": name, "frames": frames, "at": fields["rendered"]}
    name_it(f"long{key}", move["name"], move.get("about", ""))
    return name


def name_it(word, name, about=""):
    """What she calls the move on the glass (the Studio's names for moves, studio/moves.json), unless Donny
    named it already. The glass's closets are written on her next build (project.write_closet)."""
    table = move_names()
    if word in table or not name:
        return
    table[word] = {"name": name, **({"about": about} if about else {})}
    part = MOVE_NAMES_FILE.with_suffix(".part")
    part.write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n")
    part.replace(MOVE_NAMES_FILE)


def summary(proj):
    """Every long move of hers, with its pieces per outfit it has been planned in, for the page."""
    out = {}
    for key, move in moves(proj).items():
        outfits = sorted({outfit_in(proj, n, key, c["longPiece"]) or "" for n, c in proj.clips.items()
                          if c.get("longMove") == key and c.get("longPiece")} | {""})
        out[key] = {**{k: v for k, v in move.items() if k != "pieces"}, "plan": move["pieces"],
                    "outfits": {o: pieces_of(proj, key, o or None) for o in outfits}}
    return out


if __name__ == "__main__":  # python3 longmove.py <choom>: what she has
    import sys
    from project import Project
    print(json.dumps(summary(Project.load(sys.argv[1])), indent=1))


# --- Drafting a long move from a description (Donny, Dec 29: "they or I say what the move is and it builds
# the overall structure and mini clips to try approve or edit"). The Mac's LM Studio drafts it (local, no cloud);
# the draft is only a start: the page shows it as the move's pieces to edit before anything is planned.
DRAFT_ENDPOINT = "http://192.168.1.44:1234/v1/chat/completions"
DRAFT_MODEL = "qwen/qwen4-35b-a3b"
DRAFT_SYSTEM = """You plan a "long move" for a woman shown as a hologram: short video clips played one after another.
She starts and ends standing relaxed, her whole body in view, facing the viewer, against a plain black background
(her "look"). Split the move into 2 to 10 pieces. Each piece is one continuous action of 5, 7, 10, 12 or 15 seconds.
Answer with JSON only, no other text:
{"poses": {"<word>": "<how she is in that pose, as a description: sitting cross-legged on the floor facing the viewer, her hands resting on her knees>"},
 "pieces": [{"from": "look" | "last" | "<pose word>", "to": "look" | null | "<pose word>", "seconds": 10,
             "join": "cut" | "dissolve" | "fade", "startsAs": "<only when from is last: how she is at the start>",
             "text": "<what she does, 1 or 2 sentences starting with She, present tense, no camera words>"}]}
Rules: the first piece is from "look"; the last piece is to "look". MODE says how pieces connect:
- MODE free: every piece but the last ends free (to: null) and the next starts on its last frame (from: "last",
  with startsAs saying how she is then); poses stays {}.
- MODE poses: a pose is a still picture of her mid-move (sitting, lying, kneeling). A piece goes from a picture to a
  picture: into a pose (from look to the pose), a moment in it (from the pose to the same pose), out of it (from the
  pose to look). The piece after ends where the one before ended.
Joins: "cut" by default; "dissolve" between two pieces where she moves a lot. Keep each piece to one clear motion,
gentle and natural, nothing she holds unless it says so. Never more than 10 pieces."""


DRAFT_PLACE = """
THIS MOVE IS AT A PLACE, not on black: she starts and ends as her look there shows her: {start}.
The camera never moves and the place stays still. Her "look" is that: the first piece starts from it, the last piece
ends back in it (the same spot and pose). She is ALREADY in that pose when it starts and is in it again at the end:
never have her sit down, stand up, get up, arrive, walk in, walk away, go inside or leave, even if the description
says so (Dec 29: "sits on the top step ... gets back up" was drafted as sitting down and standing up, and a piece
that ends standing can't end on a picture of her sitting). Write only what she does while she's there, in that pose
or small changes of it (leaning forward, elbows on her knees, a turn of her head), and let the last piece settle her
back exactly as she began."""


def draft(description, mode="free", seconds_total=None, start=None):
    """{"poses": {...}, "pieces": [...]} drafted from a description, checked; ValueError if it can't be used.
    start: her look's subject line at a place, for a long move there (it starts and ends as that says)."""
    import urllib.request
    ask = f"MODE {mode}\nThe move: {description.strip()}" + (f"\nAbout {seconds_total} seconds in all." if seconds_total else "")
    system = DRAFT_SYSTEM + (DRAFT_PLACE.format(start=start.rstrip(". ")) if start else "")
    body = {"model": DRAFT_MODEL, "temperature": 0.4, "max_tokens": 3000, "reasoning_effort": "low",
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": ask}]}
    req = urllib.request.Request(DRAFT_ENDPOINT, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            text = json.load(r)["choices"][0]["message"]["content"]
    except OSError as e:
        raise ValueError(f"the drafter (LM Studio on the Mac) didn't answer: {e}")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("the drafter's answer had no plan in it")
    try:
        plan = json.loads(m.group(0))
    except ValueError:
        raise ValueError("the drafter's plan couldn't be read")
    poses = {k.lower(): str(v) for k, v in (plan.get("poses") or {}).items() if KEY.fullmatch(k.lower())}
    move = {"poses": {k: {"about": v, "pictures": {}} for k, v in poses.items()}}
    raw = [p for p in plan.get("pieces") or [] if isinstance(p, dict)][:MAX_PIECES]
    if raw:  # its two fixed ends, which the drafter sometimes misses (Dec 29: a last piece ending free at the porch)
        raw[0]["from"], raw[-1]["to"] = LOOK, LOOK
    pieces = check_pieces(move, raw)
    return {"poses": poses, "pieces": pieces}


def copy_plan(source_move):
    """What a sister gets when a long move is copied to her: its name, what it is, its poses (no pictures: hers
    are made from her own look) and its pieces, to plan and render in her look. One at a place keeps its spot
    (the sister has it too: studio/server.py checks)."""
    return {"name": source_move["name"], "about": source_move.get("about", ""),
            "look": source_move["look"] if at_place(source_move) else "full",
            **({"world": source_move["world"]} if at_place(source_move) else {}),
            "poses": {p: {"about": v.get("about", ""), "pictures": {}} for p, v in source_move.get("poses", {}).items()},
            "pieces": [dict(p) for p in source_move["pieces"]], "joined": {}, "created": time.strftime("%Y-%m-%d %H:%M"),
            "copiedFrom": None}
