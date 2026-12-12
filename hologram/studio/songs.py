"""Her songs in the Studio (Dec 10, 2026): the song job (tools/songs/job.py) as a GPU job in the work list, the
night's song from her wishes, and the songs waiting for Donny's review.

The song job runs in its own Python (.venv-songs). A "song" job runs `job.py run <sid>`: every stage, about seven
hours; one stopped partway goes on from the stage it was on. With args approve: true it runs `job.py approve <sid>`
instead, after Donny has watched it (the glass clip, cut-out and relief, then a relaunch when the glass is quiet).

The night's song (Donny, Dec 10: "driven by code so she picks and the next day there is a proper video"): at
songs.at (studio.json, "22:30"), with songs.auto on, the song wish she made most recently (not made yet) is started, in the lounge
outfit she named in the wish, else the one she has sung in least. Not if any other GPU job runs or waits for
tonight (his renders come first), nor while a song waits for his review (one at a time, so a bad night isn't
repeated). Studio settings:

    "songs": {"auto": true, "at": "22:30", "choom": "genesis"}
"""
import json
import re
from pathlib import Path
import subprocess
import time

from config import CFG, HOLOGRAM, PORTRAITS, WORKSPACE

SONGS = WORKSPACE / "songs"
PY = HOLOGRAM / ".venv-songs" / "bin" / "python"
JOB = HOLOGRAM / "tools" / "songs" / "job.py"
STAGES = ["audio", "words", "lines", "render", "hands", "join", "finish"]
STAGE_WORDS = {"audio": "voice and band apart", "words": "her words", "lines": "her lines", "render": "rendering her pieces",
               "hands": "checking her hands", "join": "joining the pieces", "finish": "the last checks"}
MIN_PER_WINDOW = 3.6  # Stay Like That, Dec 9: 90 windows in 324 minutes
DEFAULTS = {"auto": True, "at": "22:30", "choom": "genesis"}


def settings():
    return {**DEFAULTS, **(CFG.get("songs") or {})}


def read(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def state(sid):
    return read(SONGS / sid / "job.json", {})


def catalog():
    return read(SONGS / "catalog.json", {})


def outfits(cid):
    """Her lounge closet: {key: set.json} (songs/pictures/<key>/set.json)."""
    out = {}
    for f in sorted((SONGS / "pictures").glob("*/set.json")):
        st = read(f, None)
        if st and st.get("choom", "genesis") == cid:
            out[f.parent.name] = st
    return out


def outfit_card(key, st):
    """A stage outfit for the Studio's Places tab: what it is, its views (picture file, her words for it, its
    file time for the page's cache, the songs sung from it), and the songs sung in it."""
    folder = SONGS / "pictures" / key
    words = st.get("view_words", {})
    views = []
    for view, f in st.get("pictures", {}).items():
        try:
            stamp = int((folder / f).stat().st_mtime)
        except OSError:
            stamp = 0
        views.append({"view": view, "file": f, "words": words.get(view, view), "stamp": stamp, "songs": st.get("used", {}).get(view, [])})
    return {"name": st.get("name", key), "wearing": st.get("wearing", ""), "about": st.get("about", ""), "regular": st.get("regular"),
            "views": views, "songs": sorted({s for used in st.get("used", {}).values() for s in used})}


def least_sung(cid):
    have = outfits(cid)
    sung = lambda k: len({s for used in have[k].get("used", {}).values() for s in used})  # noqa: E731
    return min(have, key=lambda k: (sung(k), k)) if have else None


def waiting_review(cid="genesis"):
    """Songs made and not on the glass yet: [{sid, title, video, finished, outfit, notReady}], newest first."""
    out = []
    for f in SONGS.glob("*/job.json"):
        s = read(f, {})
        st = s.get("stages", {})
        if s.get("test") or "finish" not in st or "approve" in st:
            continue
        out.append({"sid": s.get("sid", f.parent.name), "title": (s.get("song") or {}).get("title", f.parent.name),
                    "video": st["finish"].get("video"), "finished": st["finish"].get("at"), "outfit": s.get("outfit"),
                    "notReady": st["finish"].get("not_ready")})
    return sorted(out, key=lambda x: x["finished"] or "", reverse=True)


def wished(cid):
    """Her song wishes not made yet, the one she asked for most recently first (her latest pick is what she wants
    now; asking again moves a song up): [{sid, title, outfit, last}] (the outfit from the newest wish for that
    song that names one)."""
    songs = {}
    for w in read(PORTRAITS / cid / "wishes.json", []):
        if w.get("kind") != "song" or not w.get("song"):
            continue
        e = songs.setdefault(w["song"], {"sid": w["song"], "title": w.get("title", w["song"]), "outfit": None, "last": "", "named": ""})
        if w.get("needs_outfit") and not w.get("outfit"):
            e["needs"] = True  # she asked for it in clothes that aren't made yet: it waits for them
        when = w.get("last") or w.get("first") or ""
        e["last"] = max(e["last"], when)
        if w.get("outfit") and when >= e["named"]:
            e["outfit"], e["named"] = w["outfit"], when
    return sorted((e for e in songs.values() if not (SONGS / e["sid"] / "job.json").exists()), key=lambda e: e["last"], reverse=True)


def new(sid, outfit):
    """The song's folder and job file (job.py new): no GPU, a few seconds."""
    r = subprocess.run([str(PY), str(JOB), "new", sid, "--outfit", outfit], cwd=HOLOGRAM, capture_output=True, text=True, timeout=600)
    if r.returncode:
        said = (r.stderr or r.stdout).strip().splitlines()
        raise RuntimeError(said[-1] if said else f"job.py new {sid} failed (exit {r.returncode})")


def start(sid, approve=False):
    """Start the song job in its own session; returns (process, tag, log file)."""
    cmd = "approve" if approve else "run"
    log = SONGS / sid / "studio.log"
    with open(log, "a") as f:
        f.write(time.strftime("\n%Y-%m-%d %H:%M:%S ") + f"Glass Studio: job.py {cmd} {sid}\n")
        f.flush()
        proc = subprocess.Popen([str(PY), str(JOB), cmd, sid], cwd=HOLOGRAM, stdout=f, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True)
    return proc, f"{JOB} {cmd} {sid}", log


WINDOW = re.compile(r"Prompt (\d+)/(\d+), Sliding Window (\d+)/(\d+)")
AFTER_RENDER_MIN = 30  # hands, joining and the last checks of a song with nothing to patch (Dec 11)


def commands():
    """Every process's command line, for finding a song job or its Wan2GP render: [(pid, [args])]."""
    out = []
    for d in Path("/proc").iterdir():
        if d.name.isdigit():
            try:
                out.append((int(d.name), (d / "cmdline").read_bytes().decode(errors="replace").split("\0")))
            except OSError:
                pass
    return out


def outside_runs():
    """Song jobs running now, however they were started (the Studio's own, or `job.py run <sid>` typed in a
    terminal): [(pid, "run" | "approve", sid)]."""
    out = []
    for pid, args in commands():
        for i, a in enumerate(args[:-2]):
            if a.endswith("tools/songs/job.py") and args[i + 1] in ("run", "approve") and (SONGS / args[i + 2] / "job.json").exists():
                out.append((pid, args[i + 1], args[i + 2]))
    return out


def rendering(sid):
    """The tag of this song's queue that Wan2GP renders right now ("r0", "h1"), else None."""
    mark = str(SONGS / sid / "queue_")
    for _, args in commands():
        for a in args:
            if a.startswith(mark) and a.endswith(".zip"):
                return a[len(mark):-4]
    return None


def windows(sid, tag):
    """Windows done and in all in the queue Wan2GP renders (its warm-up is prompt 1 and isn't counted)."""
    folder = SONGS / sid
    tasks = read(folder / f"queue_{tag}" / "queue.json", [])[1:]
    sizes = [1 + (int(t["params"].get("video_length", 93)) - 93) // 80 for t in tasks]
    done = 0
    try:
        with open(folder / f"render_{tag}.log", "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 20000))
            found = list(WINDOW.finditer(f.read().decode(errors="replace")))
    except OSError:
        found = []
    if found:
        k, c = int(found[-1].group(1)), int(found[-1].group(3))
        done = sum(sizes[:max(0, k - 2)]) + (c - 1 if k >= 2 else 0)
    return min(done, sum(sizes)), sum(sizes), len(sizes)


def counted(sid):
    """Hand counts started since the stage the song is on began (job.log)."""
    try:
        with open(SONGS / sid / "job.log", "rb") as f:
            f.seek(max(0, f.seek(0, 2) - 60000))
            lines = f.read().decode(errors="replace").splitlines()
    except OSError:
        return 0
    last = max((i for i, l in enumerate(lines) if " stage " in l), default=0)
    return sum("handcount.py" in l for l in lines[last:])


def progress(sid, approve=False):
    """For the work list and the status button: {stage, step, done, total, unit, left}. Its windows while Wan2GP renders
    (the pieces, or the spots rendered again for a third hand); the pieces counted while her hands are checked."""
    if approve:
        return {"step": "onto the glass", "done": 0, "total": 0}
    s = state(sid)
    done_stages = s.get("stages", {})
    at = next((st for st in STAGES if st not in done_stages), STAGES[-1])
    p = {"stage": f"{STAGES.index(at) + 1}/{len(STAGES)}", "step": STAGE_WORDS[at], "done": 0, "total": 0}
    pieces = len(s.get("pieces") or {})
    tag = rendering(sid) if at in ("render", "hands") else None
    if tag:
        done, total, items = windows(sid, tag)
        after = AFTER_RENDER_MIN if at == "render" else 10
        p.update(done=done, total=total, left=round(((total - done) * MIN_PER_WINDOW + after) * 60))
        if at == "render" and items < pieces:
            p["step"] = f"rendering {items} of her {pieces} pieces again" if items > 1 else "rendering one piece again"
        elif at == "hands":
            p["step"] = f"rendering {items} spot{'s' if items > 1 else ''} again (a third hand)"
        p["unit"] = "windows"
    elif at == "render":
        p["step"] = "getting ready to render"
    elif at == "hands" and pieces:
        n = counted(sid)
        if n <= pieces:
            p.update(step="checking her hands", unit="pieces", done=max(0, n - 1), total=pieces)
        else:
            p["step"] = "checking the spots rendered again"
    elif at == "finish":
        p["step"] = "the last checks (her hands in the whole song)"
    return p


def tonight_at(now=None):
    """Epoch seconds of today's songs.at (tomorrow's once it has passed)."""
    now = now or time.time()
    h, m = (int(x) for x in settings()["at"].split(":"))
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, h, m, 0, 0, 0, -1))
    return at if at > now - 60 else at + 86400


def pick(cid):
    """The night's song: (sid, outfit) or None, with why not."""
    if waiting_review(cid):
        return None, "a song is waiting for Donny's review"
    have = outfits(cid)
    cat = catalog()
    waits = ""
    for w in wished(cid):
        if not cat.get(w["sid"], {}).get("fit"):
            continue
        if w.get("needs") and w["outfit"] not in have:
            waits = waits or f"“{w['title']}” waits for the new clothes she asked to sing it in (make them from her wish below)"
            continue
        outfit = w["outfit"] if w["outfit"] in have else least_sung(cid)
        if outfit:
            return (w["sid"], outfit), ""
    return None, waits or "no song wish waiting"
