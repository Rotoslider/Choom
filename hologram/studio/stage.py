"""Her stage clothes and their views, made in the Studio (Dec 12, 2026).

Until now a stage outfit for the lounge was made by hand with Claude (tools/songs/variations.py): Donny had no
way to make the one Genesis wished for. The Places tab's lounge card does it now, in the steps that worked for
the slip dress and the oxblood blouse:

1. **Her in the new clothes.** Klein changes only her clothes on the velvet gown's full-size lounge picture
   (`variations.py --swap`), three drafts. He picks one with two arms and her left hand on the stand: it is the
   outfit's `full.png` and its "standing" view.
2. **Her views.** Klein moves her around the lounge in those clothes (`variations.py --poses`), two takes of each
   view he ticks. A sheet of every hand, enlarged, comes with them (`handcrops.py`): count the fingers.
3. **Into her lounge closet.** His pick of each view is copied in and `set.json` written: from then on the night's
   song can use it, and she can name it in a song wish.

An outfit she has gets more views, or a new take of one, the same way (steps 2 and 3).

What's being made is kept in `songs/pictures/<outfit>/making.json`, so it survives a Studio restart:
    {"choom", "name", "wearing", "status": "making" | "pick" | "failed", "error",
     "swap": [files], "takes": {view: [files]}, "picks": {view: file}, "runs": n}
Files are named from the outfit's folder ("swap_1/standing_2.png"). The views there are to choose from are in
tools/songs/views.json; each has its Klein wording in variations.py (POSES) and her hands in lines.py (POSES).
"""
import json
import random
import re
import shutil
import subprocess
import time

from config import HOLOGRAM
import songs

PICS = songs.SONGS / "pictures"
TOOLS = HOLOGRAM / "tools" / "songs"
BASE = "velvet_full.png"  # every stage outfit starts from this picture: the same lounge, light, framing and pose
KEY = re.compile(r"^[a-z][a-z0-9]{1,23}$")
TAKE = re.compile(r"^(?:[a-z0-9_]+/)?[a-z0-9_]+\.png$")


def views():
    """The views a stage outfit can have: {view: {"words": her words for it, "about": what it is, "new": bool}}."""
    return songs.read(TOOLS / "views.json", {})


def folder(key):
    return PICS / key


def making(key):
    return songs.read(folder(key) / "making.json", None)


def write(key, m):
    folder(key).mkdir(parents=True, exist_ok=True)
    part = folder(key) / "making.part"
    part.write_text(json.dumps(m, indent=1))
    part.replace(folder(key) / "making.json")


def full_of(key):
    """The outfit's full-size lounge picture (the first three have theirs beside their folder)."""
    for f in (folder(key) / "full.png", PICS / f"{key}_full.png"):
        if f.exists():
            return f
    return None


def as_hers(wearing):
    """What she wears, as the view prompts say it: "a deep green velvet gown" -> "her deep green velvet gown"."""
    w = wearing.strip().rstrip(".")
    return re.sub(r"^(?:an?|the|her)\s+", "her ", w, flags=re.I) if re.match(r"(?:an?|the|her)\s", w, re.I) else f"her {w}"


def cards(cid):
    """For the lounge card: every outfit being made or with takes waiting, {key: making + what the page needs}."""
    out = {}
    for f in sorted(PICS.glob("*/making.json")):
        m = songs.read(f, None)
        if m and m.get("choom", "genesis") == cid:
            key = f.parent.name
            out[key] = {**m, "inCloset": (f.parent / "set.json").exists(), "hasFull": bool(full_of(key)),
                        "hands": int((f.parent / "hands_takes.png").stat().st_mtime) if (f.parent / "hands_takes.png").exists() else 0}
    return out


def begin(cid, name, wearing, wish=""):
    """A new stage outfit: its folder and making.json. Returns its key."""
    name, wearing = name.strip(), wearing.strip().rstrip(".")
    key = re.sub(r"[^a-z0-9]", "", name.lower())[:24]
    if not KEY.match(key):
        raise ValueError("give it a short name she'd call it by (forest green gown)")
    if not wearing:
        raise ValueError("say what she wears, as you'd tell Klein (a deep forest-green velvet gown, floor length ...)")
    if folder(key).exists() or (PICS / f"{key}_full.png").exists():
        raise ValueError(f"her lounge closet has “{key}” already: give this one another name")
    if not (PICS / BASE).exists():
        raise ValueError(f"the picture every stage outfit starts from is gone ({PICS / BASE})")
    write(key, {"choom": cid, "name": name, "wearing": wearing, "wish": wish, "status": "making", "error": "",
                "swap": [], "takes": {}, "picks": {}, "runs": 0, "started": time.strftime("%Y-%m-%d")})
    return key


def more(key, cid):
    """making.json for an outfit already in her closet (more views, or a new take of one): its picks start as
    the views it has."""
    m = making(key)
    if m:
        return m
    st = songs.read(folder(key) / "set.json", None)
    if not st:
        raise ValueError(f"no stage outfit {key}")
    m = {"choom": st.get("choom", cid), "name": st.get("name", key), "wearing": st.get("wearing", ""), "wish": "", "status": "pick",
         "error": "", "swap": [], "takes": {}, "picks": dict(st.get("pictures", {})), "runs": 0, "started": time.strftime("%Y-%m-%d")}
    write(key, m)
    return m


HAND = ("Natural hand: redraw {which} as a natural, relaxed woman's hand with a thumb and four fingers only: index finger, "
        "middle finger, ring finger and little finger. Keep everything else in the picture exactly the same: her pose, where "
        "both of her arms are, her other hand, her face, her round glasses, her long wavy blonde hair, her clothes, the "
        "microphone, the room, the light and the candles.")


# Anything else wrong in a take he likes (Dec 12: the green gown at the bar had a third arm in her lap, and a hand
# fix keeps "where both of her arms are"): his own words for the change, and the rest kept.
TOUCH = ("Touch-up: {which}. Keep everything else in the picture exactly the same: her face, her round glasses, her long "
         "wavy blonde hair, her clothes, the microphone, the room, the light and the candles.")
A_HAND = re.compile(r"^(?:the|her|both)\s+(?:\w+\s+)?hands?\b", re.I)


def start(key, step, chosen=(), count=0, file="", which=""):
    """Start Klein for a step in its own session: "swap" (her in the new clothes), "views" (takes of the views
    in `chosen`) or "hand" (the take `file` of the view chosen[0] again with one hand redrawn: `which` says which,
    "the hand that holds the microphone"). Returns (process, tag, run folder name)."""
    m = making(key)
    m["runs"] = n = m.get("runs", 0) + 1
    m.update(status="making", error="")
    write(key, m)
    run = f"{step if step in ('swap', 'hand') else 'views'}_{n}"
    out = folder(key) / run
    out.mkdir(parents=True, exist_ok=True)
    seed = random.randint(100, 99000)
    if step == "swap":
        cmd = [PICS / BASE, out, "--swap", m["wearing"], "--count", count or 3, "--seed", seed]
    elif step == "hand":
        which = which.strip().rstrip(".") or "the hand that holds the microphone"
        cmd = [folder(key) / file, out, "--fix", (HAND if A_HAND.match(which) else TOUCH).format(which=which),
               "--name", chosen[0], "--count", count or 3, "--seed", seed]
    else:
        cmd = [full_of(key), out, "--poses", "--wearing", as_hers(m["wearing"]), "--only", ",".join(chosen),
               "--count", count or 2, "--seed", seed]
    with open(out / "studio.log", "a") as log:
        proc = subprocess.Popen([str(songs.PY), str(TOOLS / "variations.py")] + [str(c) for c in cmd], cwd=HOLOGRAM, stdout=log,
                                stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
    return proc, str(out), run


def collect(key, step, run, chosen=()):
    """After Klein: the run's pictures into making.json, and the sheet of hands for the views' takes."""
    m = making(key)
    out = folder(key) / run
    if step == "swap":
        made = sorted(f"{run}/{f.name}" for f in out.glob("standing_*.png"))
        m["swap"] = m.get("swap", []) + [f for f in made if f not in m.get("swap", [])]
    else:
        made = []
        for view in chosen:
            mine = sorted(f"{run}/{f.name}" for f in out.glob(f"{view}_*.png"))
            m["takes"][view] = m["takes"].get(view, []) + [f for f in mine if f not in m["takes"].get(view, [])]
            made += mine
    if not made:
        m.update(status="failed", error=f"Klein made no pictures (see {out / 'studio.log'} and {out / 'klein' / 'wan2gp.log'})")
        write(key, m)
        raise RuntimeError(m["error"])
    m.update(status="pick", error="")
    write(key, m)
    hands(key)
    return made


def hands(key):
    """Close-ups of every hand in the takes waiting for his pick (and the standing picture), to count fingers."""
    m = making(key)
    files = [f for f in ([m["picks"]["standing"]] if m.get("picks", {}).get("standing") else []) + m.get("swap", [])[-3:]
             + [f for view in m.get("takes", {}) for f in m["takes"][view]] if (folder(key) / f).exists()]
    if not files:
        return
    try:
        subprocess.run([str(songs.PY), str(TOOLS / "handcrops.py"), "--files", str(folder(key) / "hands_takes.png")]
                       + [str(folder(key) / f) for f in dict.fromkeys(files)], cwd=HOLOGRAM, capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass  # the sheet is a help; the pictures themselves can be opened full size


def failed(key, why):
    m = making(key)
    if m and m.get("status") == "making":
        m.update(status="failed", error=why)
        write(key, m)


def pick_swap(key, file):
    """His pick of her in the new clothes: the outfit's full-size picture (Klein's own, for the views to be made
    from) and its standing view."""
    m = making(key)
    if not m or file not in m.get("swap", []):
        raise ValueError("no such picture")
    run, name = file.split("/")
    n = int(re.search(r"_(\d+)\.png$", name).group(1))
    raw = sorted((folder(key) / run / "klein").glob("2*.png"))
    if n > len(raw):
        raise ValueError("Klein's full-size picture for that draft is gone")
    shutil.copy2(raw[n - 1], folder(key) / "full.png")
    shutil.copy2(folder(key) / file, folder(key) / "standing.png")
    m["picks"]["standing"] = "standing.png"
    m["takes"], m["picked_swap"] = {}, file  # takes made from another draft wore other clothes
    for view in [v for v in m["picks"] if v != "standing"]:
        del m["picks"][view]
    write(key, m)
    return m


def pick(key, view, file):
    """His pick of a view's take (or none: the view is left out)."""
    m = making(key)
    if not m or view not in views():
        raise ValueError("no such view")
    if file and file not in m.get("takes", {}).get(view, []):
        raise ValueError("no such take")
    if file:
        m["picks"][view] = file
    else:
        m["picks"].pop(view, None)
    write(key, m)
    return m


def finish(key):
    """Into her lounge closet: each picked take becomes <view>.png (a view she had goes to old/), set.json is
    written or added to, and making.json goes. Returns the outfit's set."""
    m = making(key)
    if not m or not m.get("picks", {}).get("standing"):
        raise ValueError("pick the picture of her in the new clothes first")
    d, all_views = folder(key), views()
    st = songs.read(d / "set.json", None) or {
        "choom": m["choom"], "name": m["name"], "wearing": m["wearing"], "regular": None,
        "about": (f"Made in Glass Studio on {time.strftime('%b %-d, %Y')}"
                  + (f" from her wish: “{m['wish']}”" if m.get("wish") else "")
                  + f". Klein changed only her clothes on the velvet gown's lounge picture ({m.get('picked_swap', 'his pick')}), "
                    "then moved her around the lounge for each view; Donny picked every take."),
        "pictures": {}, "view_words": {}, "middle_only": [], "used": {}}
    changed = []
    for view, file in m["picks"].items():
        if "/" not in file:
            st["pictures"].setdefault(view, file)  # as it is in the closet already (or standing.png, just copied)
            st["view_words"].setdefault(view, all_views.get(view, {}).get("words", view))
            continue
        target = d / f"{view}.png"
        if target.exists():
            (d / "old").mkdir(exist_ok=True)
            shutil.move(str(target), d / "old" / f"{view}_{time.strftime('%Y%m%d-%H%M%S')}.png")
        shutil.copy2(d / file, target)
        st["pictures"][view] = target.name
        st["view_words"][view] = all_views.get(view, {}).get("words", view)
        st["used"].setdefault(view, [])
        changed.append(view)
    for view in st["pictures"]:
        st["used"].setdefault(view, [])
    (d / "set.json").write_text(json.dumps(st, indent=1))
    (d / "making.json").unlink(missing_ok=True)
    if m.get("wish"):  # a song she asked to sing in these clothes now has them
        from config import PORTRAITS
        f = PORTRAITS / m["choom"] / "wishes.json"
        wishes = songs.read(f, [])
        said = m["wish"].rstrip(".")
        mine = [w for w in wishes if w.get("kind") == "song" and w.get("what", "").rstrip(".") == said]
        # Her other wishes for the same song, worded differently, waiting for clothes: these are them (Dec 20:
        # Every Leaf Knows had two wishes, one in the dress's words, one not; only the first was linked, and the
        # other still said it waited for new clothes). A song she names in the clothes' wish counts too.
        sids = {w.get("song") for w in mine if w.get("song")}
        mine += [w for w in wishes if w.get("kind") == "song" and w not in mine and not w.get("outfit")
                 and (w.get("song") in sids or w.get("needs_outfit") and w.get("title") and w["title"].lower() in said.lower())]
        for w in mine:
            w["outfit"] = key
            w.pop("needs_outfit", None)
        if mine:
            f.write_text(json.dumps(wishes, indent=1))
    try:  # the closet's own sheet of hands, for a last look
        subprocess.run([str(songs.PY), str(TOOLS / "handcrops.py"), str(d), str(PICS), key], cwd=HOLOGRAM, capture_output=True, timeout=300)
    except (OSError, subprocess.SubprocessError):
        pass
    return st, changed


def discard(key):
    """Give up what's being made: a new outfit's folder is set aside (pictures/discarded/), an outfit in her
    closet just loses the takes waiting."""
    m = making(key)
    if not m:
        raise ValueError("nothing is being made there")
    d = folder(key)
    if (d / "set.json").exists():
        (d / "making.json").unlink()
        return
    (PICS / "discarded").mkdir(exist_ok=True)
    shutil.move(str(d), PICS / "discarded" / f"{key}_{time.strftime('%Y%m%d-%H%M%S')}")
