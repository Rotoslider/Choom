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
import subprocess
import time

from config import CFG, HOLOGRAM, PORTRAITS, WORKSPACE

SONGS = WORKSPACE / "songs"
PY = HOLOGRAM / ".venv-songs" / "bin" / "python"
JOB = HOLOGRAM / "tools" / "songs" / "job.py"
STAGES = ["audio", "words", "lines", "render", "hands", "join", "finish"]
STAGE_WORDS = {"audio": "voice and band apart", "words": "her words", "lines": "her lines", "render": "rendering",
               "hands": "hands checked and patched", "join": "joining the pieces", "finish": "the last checks"}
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


def progress(sid, approve=False):
    """For the work list: {stage, step, done, total, left}. While it renders, its windows (the warm-up first)."""
    if approve:
        return {"step": "onto the glass", "done": 0, "total": 0}
    s = state(sid)
    done_stages = s.get("stages", {})
    at = next((st for st in STAGES if st not in done_stages), STAGES[-1])
    p = {"stage": f"{STAGES.index(at) + 1}/{len(STAGES)}", "step": STAGE_WORDS[at], "done": 0, "total": 0}
    if at == "render" and s.get("pieces"):
        sizes = [1 + (frames - 93) // 80 for _, frames in s["pieces"].values()]
        logs = sorted((SONGS / sid).glob("render_r*.log"), key=lambda f: f.stat().st_mtime)
        found = None
        if logs:
            with open(logs[-1], "rb") as f:
                f.seek(max(0, f.seek(0, 2) - 20000))
                found = list(WINDOW.finditer(f.read().decode(errors="replace")))
        total = sum(sizes)
        done = 0
        if found:
            k, c = int(found[-1].group(1)), int(found[-1].group(3))
            done = sum(sizes[:max(0, k - 2)]) + (c - 1 if k >= 2 else 0)  # prompt 1 is the warm-up
        p.update(done=min(done, total), total=total, left=round((total - done) * MIN_PER_WINDOW * 60))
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
    for w in wished(cid):
        if not cat.get(w["sid"], {}).get("fit"):
            continue
        outfit = w["outfit"] if w["outfit"] in have else least_sung(cid)
        if outfit:
            return (w["sid"], outfit), ""
    return None, "no song wish waiting"
