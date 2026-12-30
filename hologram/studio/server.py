#!/usr/bin/env python3
"""Glass Studio's local server: the Studio page (web/) and its API over the Chooms' project files.
Started by `studio.py serve`; listens on 127.0.0.1:8767 unless studio.json says otherwise.
Standard library only, like the hologram's own server."""
import base64
import calendar
import json
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import build
import housekeeping
import jobs
import longmove
import models
import pictures
import plan
import prompts
import render
import songs
import stage
from config import CFG, CLIPS, PICTURES, PORTRAITS, SHEETS, WORKSPACE, ensure_workspace
from project import STATUSES, LookHasDropped, Project, base_of, editing, move_names, next_seeds, outfit_of, roles, set_move_name
from project import closet as closet_mod  # tools/closet.py (wearing: what she wears in a look)

WEB = Path(__file__).resolve().parent / "web"
FULL_SHARE_MAX = 0.8  # living.js fullOdds: at 80% she stays four clips at a time and goes at nearly every chance
NAME = re.compile(r"^[a-z0-9][a-z0-9_@\-]*$")
FILE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_@\-.]*$")


def built_clips(cid):
    """The clips her glass plays now: her alive.json, as the last build left it."""
    return list(built_times(cid))


def built_times(cid):
    """{clip: the time of the video file it was built from (None if not recorded)} for the clips her
    glass plays now (alive.json's "built" stamp, which make_alive.py compares to see a clip changed)."""
    alive = PORTRAITS / cid / "alive.json"
    out = {}
    for c in json.loads(alive.read_text())["clips"] if alive.exists() else []:
        stamp = (c.get("built") or [None] * 5)[4:5]
        out[c["source"].removesuffix(".mp4")] = stamp[0][0] if stamp and isinstance(stamp[0], list) and stamp[0] else None
    return out


def new_takes(proj, built):
    """Clips on the glass whose video is no longer the one they were built from: a re-roll kept since (it
    goes back on the glass by itself), or an earlier take brought back. Same name, so neither to add
    nor to take off, but the glass plays the old take until she's built again (Genesis's re-rolled
    full_spread, Nov 15 2026: kept, and the page said the glass showed her sequence)."""
    out = []
    for n in proj.sequence:
        f = CLIPS / f"{n}.mp4"
        if built.get(n) and f.exists() and round(f.stat().st_mtime) != built[n]:
            out.append(n)
    return out


def details(proj):
    """Her project plus what the page shows about it: per look, the clips on the glass and how many
    minutes of distinct quiet moments she has before one repeats."""
    looks = {}
    for look in proj.looks:
        on = [n for n in proj.sequence if proj.clips.get(n, {}).get("from") == look]
        quiet = [n for n in on if "idle" in proj.clips[n].get("moods", [])]
        seconds = sum(prompts.FRAMES_SECONDS.get(proj.clips[n].get("frames") or 124, 5) for n in quiet)
        looks[look] = {"onGlass": len(on), "quiet": len(quiet), "minutes": round(seconds / 60, 1)}
    planned = [c for c in proj.clips.values() if c["status"] == "planned"]
    # What the glass shows now (her alive.json) against her sequence: changes not built yet.
    built = built_times(proj.id)
    retaken = new_takes(proj, built)
    glass = {"added": [n for n in proj.sequence if n not in built], "removed": [n for n in built if n not in proj.sequence],
             "retaken": retaken}
    closet = {look: proj.closet_words(look) for look in proj.looks if "@" in look}
    settle_rendered(proj.id)
    # What her moves are called on the glass (the Chooms' closet), beside the word each clip is named by.
    alive, worn = closet_mod.load(PORTRAITS, proj.id)
    words = sorted(closet_mod.moves(proj.id, alive, worn)) if alive.get("clips") else []
    return {**proj.data, "longMoves": longmove.summary(proj), "longSpots": longmove.place_spots(proj), "stats": looks, "moveWords": words, "moveNames": move_names(), "moveGrid": move_grid(proj),
            "moveDefaults": {w: closet_mod.MOVE_NAMES[w] for w in words if w in closet_mod.MOVE_NAMES}, "problems": build.problems(proj), "glass": glass, "inManifest": build.in_manifest(proj.id),
            "closet": closet, "wishes": wishes(proj.id), "wishesDone": wishes_done(proj.id), "songs": songs_now(proj.id), "readiness": proj.readiness([n for n in built if n not in retaken]),
            # Earlier takes of re-rolled clips still on disk: {clip: [[history index, file]]}.
            "takes": {n: t for n, c in proj.clips.items() if c.get("history") and (t := proj.takes(n))},
            "color": colors().get(proj.id) or proj.data.get("color"),
            "plannedMinutes": round(sum(render.minutes(c.get("frames") or 124, models.of(c)) for c in planned))}


def songs_now(cid):
    """Her songs on their way (songs.py): made and waiting for his review, her song wishes not made yet, her
    lounge closet, and what the night's song will be (or why not)."""
    have = songs.outfits(cid)
    if not have:
        return None
    with jobs.lock:
        live = [{k: j.get(k) for k in ("id", "status", "args", "not_before")} for j in jobs.jobs
                if j["kind"] == "song" and j["status"] in jobs.ACTIVE]
    picked, why = songs.pick(cid)
    cfg = songs.settings()
    last = songs.read(jobs.NIGHTLY_FILE, {})
    return {"waiting": songs.waiting_review(cid), "wished": songs.wished(cid), "jobs": live,
            "outfits": {k: songs.outfit_card(k, st) for k, st in have.items()},
            "making": stage.cards(cid), "views": stage.views(),
            "nightly": {"auto": cfg["auto"] and cfg["choom"] == cid, "at": cfg["at"], "last": last,
                        "next": {"sid": picked[0], "title": songs.catalog().get(picked[0], {}).get("title", picked[0]), "outfit": picked[1]} if picked else None,
                        "why": why}}


def ideas_about(proj, look_id):
    """The look, in his words, for asking her for ideas (Choom app lib/glass-ideas.ts): her outfit by its
    closet words and what she wears in it, her whole figure, or where she is at a place. Her closet is
    hers to know (glass_closet); this names a look of hers, never what she has on now. None for the empty
    glass, her seats at the campfire circle and the clothes that are Donny's alone (chosenbare)."""
    look = proj.looks.get(look_id)
    if not look or look_id == "gone" or base_of(look_id) in plan.SEATS or (outfit_of(look_id) or "").startswith("chosenbare"):
        return None
    yours = lambda text: re.sub(r"\bherself\b", "yourself", re.sub(r"\bher\b", "your", text.strip().rstrip(".")))  # she reads it
    if look.get("does"):
        clothes = f", wearing {yours(look['wearing'])} (clothes you wear only there)" if outfit_of(look_id) and look.get("wearing") else ""
        return f"a place of yours on the glass, where you are {yours(look['does'])}{clothes}"
    base, outfit = base_of(look_id), outfit_of(look_id)
    frame = {"full": "your whole figure, head to toe", "asleep": "asleep, your eyes closed",
             "relaxed": "waist up, your hand down"}.get(base, "waist up")
    if not outfit:
        return f"your usual look on the glass, {frame}"
    worn = look.get("wearing") or closet_mod.wearing(look.get("subject", ""), proj.looks.get("main", {}).get("subject", ""))
    return f"the look where you wear {yours(worn)}, {frame}" if worn else f"your {outfit} look, {frame}"


def wishes(cid):
    """What she asked the glass for and hasn't got (tools/closet.py writes them)."""
    try:
        return json.loads((PORTRAITS / cid / "wishes.json").read_text())
    except (OSError, ValueError):
        return []


def move_of(proj, name):
    """The move a clip of hers is, by the rule her closet uses (tools/closet.py moves): a selfie move, a
    full-body clip or a move word (a dance, a wave); None for anything else. A quiet moment can share
    a move's word and still be another clip: Genesis's posesparkle (her motes grow brighter, the move
    she asks for) and idle_sparkle (her cheeks sparkle, played by itself). A square planned from the
    quiet one was "kept already" in 31 of her outfits (Donny, Dec 7, 2026)."""
    c = proj.clips[name]
    look, moods = c.get("from", ""), c.get("moods") or []
    if look != c.get("to") or base_of(look) not in ("main", "relaxed", "full") or moods in (["windy"], ["change"], ["go"]):
        return None
    word = closet_mod.move_word(proj.id, f"{name}.mp4")
    return word if word and ("pose" in moods or base_of(look) == "full" or word in closet_mod.MOVE_WORDS) else None


def gap_clip(proj, word, outfit):
    """The clip that would give her a move she has in other clothes in this outfit too ("" for her usual
    clothes): (clip name, look), from the name of a clip of that move she has, or None. Her render list
    (a wish with "render") is made of these: she asked for a move in clothes it wasn't rendered in."""
    for name, c in sorted(proj.clips.items(), key=lambda kv: (outfit_of(kv[1].get("from", "")) is not None, kv[0])):
        look = c.get("from", "")
        if c.get("status") != "kept" or move_of(proj, name) != word:
            continue
        part, theirs = name.removeprefix(f"{proj.id}_"), outfit_of(look)
        if theirs:
            if not part.startswith(f"{theirs}-"):
                continue
            part = part[len(theirs) + 1:]
        new = f"{proj.id}_{outfit}-{part}" if outfit else f"{proj.id}_{part}"
        target = f"{base_of(look)}@{outfit}" if outfit else base_of(look)
        if base_of(look) != "full" and target not in proj.looks:  # Aloy's outfits are in her relaxed pose
            target = next((l for l in proj.looks if outfit_of(l) == (outfit or None) and base_of(l) in ("main", "relaxed")), target)
        return new, target
    return None


def move_grid(proj):
    """{move word: {outfit ("" for her usual clothes): [clip names]}}: every move she can ask for
    (tools/closet.py moves) by the clothes it has a clip in, whatever the clip's status. The Plan page's
    Her moves by outfit: Donny renders a sister's move for the others and for more outfits one clip at
    a time, and couldn't see which pairs were made (Dec 3, 2026)."""
    grid = {}
    for name, c in proj.clips.items():
        if word := move_of(proj, name):
            grid.setdefault(word, {}).setdefault(outfit_of(c.get("from", "")) or "", []).append(name)
    return grid


def settle_rendered(cid):
    """Her render-list wishes that came true: the move is on the glass in those clothes now. They go to
    her list of wishes that came true by themselves, so the list stays what is still to render."""
    alive, worn = closet_mod.load(PORTRAITS, cid)
    listed = wishes(cid)
    if not any(w.get("render") for w in listed) or not alive.get("clips"):
        return
    moves = closet_mod.moves(cid, alive, worn)
    made = [w for w in listed if w.get("render") and
            w["render"].get("outfit") in closet_mod.move_outfits(alive, moves.get(w["render"].get("move"), []))]
    if made:
        write_json(PORTRAITS / cid / "wishes.json", [w for w in wishes(cid) if w not in made])
        write_json(PORTRAITS / cid / "wishes_done.json",
                   wishes_done(cid) + [{**w, "made": time.strftime("%Y-%m-%dT%H:%M:%S")} for w in made])


def wishes_done(cid):
    """Her wishes that were made (Made it on the Plan page), newest last."""
    try:
        return json.loads((PORTRAITS / cid / "wishes_done.json").read_text())
    except (OSError, ValueError):
        return []


def write_json(path, data):
    """Written whole and swapped in: the glass's server adds wishes to the same file any moment (its own
    temporary name is wishes.part, so this one is different)."""
    part = path.with_name(path.name + ".studio-part")
    part.write_text(json.dumps(data, indent=1))
    part.replace(path)


def colors():
    manifest = PORTRAITS / "manifest.json"
    return {m["id"]: m.get("color") for m in json.loads(manifest.read_text())} if manifest.exists() else {}


CHOOM_ID = re.compile(r"^[a-z][a-z0-9]{0,31}$")


def choom_ok(cid):
    """A Choom id the Studio has a project for (never a path)."""
    return isinstance(cid, str) and bool(CHOOM_ID.match(cid)) and Project.file(cid).exists()


def save_pictures(cid, sent):
    """Pictures sent from his computer as data URLs, [(tag, url)], saved in clean/ as
    <choom>_ref_<when>_<tag>.<ext>; returns {tag: file name}. Nothing is saved if one isn't a picture."""
    stamp, decoded = time.strftime("%Y%m%d-%H%M%S"), []
    for tag, url in sent:
        raw = base64.b64decode(str(url).split(",", 1)[-1])
        ext = ".jpg" if raw[:3] == b"\xff\xd8\xff" else ".png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else ".webp" if raw[8:12] == b"WEBP" else None
        if not ext:
            raise ValueError("pictures should be PNG, JPEG or WebP")
        decoded.append((tag, raw, ext))
    saved = {}
    for tag, raw, ext in decoded:
        name = f"{cid}_ref_{stamp}_{tag}{ext}"
        n = 2
        while (PICTURES / name).exists():  # two sends in the same second
            name = f"{cid}_ref_{stamp}-{n}_{tag}{ext}"
            n += 1
        (PICTURES / name).write_bytes(raw)
        saved[tag] = name
    return saved


def active_queues():
    with jobs.lock:
        return [q for j in jobs.jobs if j["kind"] == "render" and j["status"] in jobs.ACTIVE
                for q in [j["args"]["queue"], *j["args"].get("earlier", [])]]


def finite(obj):
    """NaN and infinity as null: Python writes them, but a browser's JSON.parse refuses the whole answer."""
    if isinstance(obj, float):
        return obj if obj == obj and abs(obj) != float("inf") else None
    if isinstance(obj, dict):
        return {k: finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [finite(v) for v in obj]
    return obj


def planned_by_model(projects=None):
    """{model id: planned clips on it} over every Choom: what the page's Model menu offers to switch."""
    out = {}
    for proj in projects if projects is not None else [Project.load(c) for c in Project.ids()]:
        for c in proj.clips.values():
            if c["status"] == "planned":
                out[models.of(c)] = out.get(models.of(c), 0) + 1
    return out


def glass_now():
    """What the glass is doing (its server's /status), and the Studio's own reload of it, if one is on
    the work list: for the question before Restart the glass. "down" when its server doesn't answer."""
    try:
        with urllib.request.urlopen(CFG["hologram_url"].rstrip("/") + "/status", timeout=3) as r:
            st = json.loads(r.read())
    except (OSError, ValueError):
        st = None
    with jobs.lock:
        reload = next(({k: j.get(k) for k in ("id", "status", "args", "not_before")} for j in jobs.jobs
                       if j["kind"] == "relaunch" and j["status"] in jobs.ACTIVE), None)
    if st is None:
        return {"down": True, "reload": reload}
    page = st.get("status") or {}
    # Seconds since the page last reported: it reports every 2 s; a hung page goes quiet.
    age = None
    try:
        age = round(time.time() - calendar.timegm(time.strptime(page["time"][:19], "%Y-%m-%dT%H:%M:%S")))  # the page's time is UTC
    except (KeyError, TypeError, ValueError):
        pass
    return {"down": False, "reload": reload, "silent": age, "started": (st.get("start") or {}).get("time"),
            "choom": page.get("choom"), "mood": page.get("mood"), "queued": page.get("queued") or 0,
            "glassOff": bool(page.get("glassOff")), "fps": page.get("fps"),
            "talk": bool((st.get("tower_conversation") or {}).get("open"))}


def active_runs():
    with jobs.lock:
        return [j["out"] for j in jobs.jobs if j["kind"] == "picture" and j["status"] in jobs.ACTIVE and j.get("out")]


def building():
    """Chooms whose build is running: Clean up leaves their depth caches alone meanwhile."""
    with jobs.lock:
        return [j["args"]["choom"] for j in jobs.jobs if j["kind"] == "build" and j["status"] == "running"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    # --- replies -------------------------------------------------------------------------------
    def send_json(self, obj, status=200):
        try:
            body = json.dumps(obj, allow_nan=False).encode()
        except ValueError:
            body = json.dumps(finite(obj)).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, message, status=400):
        self.send_json({"error": message}, status)

    def send_file(self, path, cache=False):
        if not path.is_file():
            return self.send_error(404)
        size = path.stat().st_size
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), int(m.group(2) or size - 1)
            else:
                start = size - int(m.group(2))
            end = min(end, size - 1)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if m:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "max-age=60" if cache else "no-store")
        self.end_headers()
        with path.open("rb") as f:
            f.seek(start)
            left = end - start + 1
            try:
                while left > 0:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length) or b"{}")

    # --- GET -----------------------------------------------------------------------------------
    def do_GET(self):
        url = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(p) for p in url.path.strip("/").split("/") if p]
        if not parts:
            return self.send_file(WEB / "index.html")
        if parts[0] == "web" and len(parts) == 2 and FILE.match(parts[1]):
            return self.send_file(WEB / parts[1])
        if parts[:2] == ["media", "lounge"] and len(parts) == 4 and NAME.match(parts[2]) and FILE.match(parts[3]):
            return self.send_file(songs.SONGS / "pictures" / parts[2] / parts[3], cache=False)  # a stage outfit's view
        if (parts[:2] == ["media", "lounge"] and len(parts) == 5 and NAME.match(parts[2]) and NAME.match(parts[3])
                and FILE.match(parts[4])):  # a take waiting for his pick (swap_1/standing_2.png)
            return self.send_file(songs.SONGS / "pictures" / parts[2] / parts[3] / parts[4], cache=False)
        if parts[:2] == ["media", "song"] and len(parts) == 3 and NAME.match(parts[2].removesuffix(".mp4")):
            return self.send_file(songs.SONGS / parts[2].removesuffix(".mp4") / "song.mp4", cache=False)
        if parts[0] == "media" and len(parts) == 3 and FILE.match(parts[2]):
            folder = {"clip": CLIPS, "take": CLIPS / "takes", "sheet": SHEETS, "picture": PICTURES, "draft": pictures.DRAFTS}.get(parts[1])
            return self.send_file(folder / parts[2], cache=parts[1] != "sheet") if folder else self.send_error(404)
        if parts[:2] == ["api", "chooms"]:
            tint = colors()
            chooms = [Project.load(c) for c in Project.ids()]
            return self.send_json({"chooms": [{**p.summary(), "onGlass": len(built_clips(p.id)), "color": tint.get(p.id) or p.data.get("color")} for p in chooms],
                                   "workspace": str(WORKSPACE), "minutesPerClip": CFG["minutes_per_clip"],
                                   "cleanPrompt": pictures.CLEAN_PROMPT, **models.public(),
                                   "plannedByModel": planned_by_model(chooms)})
        if parts[:2] == ["api", "models"]:
            return self.send_json({**models.public(), "plannedByModel": planned_by_model()})
        if parts == ["api", "studio"]:  # the Studio itself, for Restart the Studio's question
            return self.send_json(studio_now())
        if parts[:2] == ["api", "glass"]:  # the glass now, for Restart the glass's question
            return self.send_json(glass_now())
        if parts[:2] == ["api", "choom"] and len(parts) == 3 and NAME.match(parts[2]):
            if not Project.file(parts[2]).exists():
                return self.fail("no such Choom", 404)
            return self.send_json(details(Project.load(parts[2])))
        if parts[:2] == ["api", "options"] and len(parts) == 4:
            if not choom_ok(parts[2]):
                return self.fail("no such Choom", 404)
            return self.send_json({"options": plan.options(Project.load(parts[2]), parts[3])})
        if parts[:2] == ["api", "packs"]:
            lib = plan.library()
            # Her own moves first, her sisters' last (plan.own_options lists them per look); the many-looks
            # form lists the moves written by hand from /api/own-moves.
            packs = [p for q in lib["packs"] for p in ([{**plan.ACTIVITY_PACK, "for": ["place"]}, q] if q["id"] == "places" else [q])]
            return self.send_json({"packs": [plan.OWN_PACKS["own"], plan.SAME_PACK, *packs, plan.OWN_PACKS["sisters"]],
                                   "actions": [{"pack": a["pack"], "key": a["key"], "text": a["text"],
                                                "seconds": a.get("seconds", 5)} for a in lib["actions"]]})
        if parts[:2] == ["api", "changewords"] and len(parts) == 5:  # a first wording for Change of clothes
            if not choom_ok(parts[2]):
                return self.fail("no such Choom", 404)
            proj = Project.load(parts[2])
            if parts[3] not in proj.looks or parts[4] not in proj.looks:
                return self.fail("no such look", 404)
            return self.send_json({"text": plan.change_wording(proj, parts[3], parts[4])})
        if parts[:2] == ["api", "activities"]:
            return self.send_json({"presets": plan.activities()})
        if parts[:2] == ["api", "own-moves"]:
            return self.send_json({"moves": [{k: m[k] for k in ("choom", "key", "kind", "family", "text", "seconds", "looks", "when")}
                                             for cid in Project.ids() for m in plan.own_moves(Project.load(cid))]})
        if parts[:2] == ["api", "jobs"]:
            with jobs.lock:
                return self.send_json({"jobs": jobs.recent(40), "worklist": jobs.state()})
        if parts[:2] == ["api", "selfie"] and len(parts) == 3 and parts[2].isdigit():  # h3image_server.py
            with jobs.lock:
                job = jobs.find(int(parts[2]))
                return self.send_json({"status": job["status"] if job else "gone"})
        if parts[:2] == ["api", "housekeeping"]:
            days = int(urllib.parse.parse_qs(url.query).get("takes_days", ["30"])[0])
            report = housekeeping.survey(days, active_queues(), active_runs(), building())
            return self.send_json({k: ({kk: vv for kk, vv in v.items() if kk != "files"} if k in housekeeping.CATEGORIES else v)
                                   for k, v in report.items()})
        return self.send_error(404)

    # --- POST ----------------------------------------------------------------------------------
    def same_origin(self):
        """A request from the Studio page itself (or a tool on this machine), not from another web page
        open in the browser: any page could otherwise post here, cancel tonight's render say."""
        origin = self.headers.get("Origin")
        port = int(CFG["port"])
        if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            return False
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

    def do_POST(self):
        parts = [p for p in urllib.parse.urlparse(self.path).path.strip("/").split("/") if p]
        if not self.same_origin():
            return self.fail("refused: this came from another web page", 403)
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            return self.fail("send JSON, with Content-Type: application/json", 415)
        try:
            data = self.body()
        except json.JSONDecodeError:
            return self.fail("bad JSON")
        try:
            if not isinstance(data, dict):
                return self.fail("send a JSON object")
            for key in ("choom",):  # every route that names a Choom names one it has
                if key in data and not choom_ok(data[key]):
                    return self.fail(f"no Choom {data[key]}", 404)
            if parts[:2] == ["api", "choom"] and len(parts) == 4 and NAME.match(parts[2]) and parts[3] == "ideas":
                return self.ask_ideas(parts[2], data)
            if parts[:2] == ["api", "choom"] and len(parts) == 4 and NAME.match(parts[2]):
                return self.choom_action(parts[2], parts[3], data)
            if parts == ["api", "render"]:
                return self.start_render(data)
            if parts == ["api", "plan-many"]:
                # Library actions for many looks at once: previewed first, then planned.
                targets = [(str(c), str(l)) for c, l in data.get("targets", [])]
                bad = [c for c, _ in targets if not NAME.match(c) or not Project.file(c).exists()]
                if bad:
                    return self.fail(f"no Choom {bad[0]}")
                picks = [(str(p), str(k)) for p, k in data.get("items", [])]
                if not targets or not picks:
                    return self.fail("pick at least one look and one action")
                return self.send_json(plan.many(targets, picks, preview=bool(data.get("preview", True))))
            if parts == ["api", "build"]:
                return self.start_build(data)
            if parts == ["api", "longdraft"]:  # a long move drafted from a description (longmove.draft), not saved
                try:
                    start = None  # a long move at a place: it starts and ends as her look there shows her
                    if data.get("choom") and data.get("key"):
                        proj = Project.load(data["choom"])
                        move = longmove.moves(proj).get(data["key"]) or {}
                        if longmove.at_place(move):
                            start = proj.looks.get(longmove.look_of(move, data.get("outfit") or None), {}).get("subject")
                    return self.send_json({"draft": longmove.draft(data.get("description", ""), data.get("mode", "free"), start=start)})
                except ValueError as e:
                    return self.fail(str(e))
            if parts == ["api", "longcopy"]:  # a long move copied to a sister: its plan, not its pictures
                src, key, to = data.get("from"), data.get("key"), data.get("to")
                move = Project.load(src).data.get("longMoves", {}).get(key)
                if not move or to == src:
                    return self.fail(f"{src} has no long move {key} to copy" if not move else "copy it to a sister")
                with editing(to) as proj:
                    if key in longmove.moves(proj):
                        return self.fail(f"{to} has a long move {key} already")
                    if longmove.at_place(move):  # at a place: she needs the same spot there, with its still picture
                        if longmove.place_spots(proj).get(move["look"]) != move["world"]:
                            return self.fail(f"{to} has no {move['look']} spot at her {move['world']} with a picture and its still picture")
                    elif not proj.looks.get("full", {}).get("picture"):
                        return self.fail(f"{to} has no full-body look to start it from")
                    longmove.moves(proj)[key] = {**longmove.copy_plan(move), "copiedFrom": src}
                    return self.send_json({"choom": details(proj)})
            if parts == ["api", "song"]:
                return self.start_song(data)
            if parts == ["api", "stage"]:
                return self.stage_work(data)
            if parts == ["api", "models", "default"]:
                return self.set_model(data)
            if parts == ["api", "selfie"]:  # h3image_server.py borrows the GPU for a Choom's picture
                return self.send_json({"id": jobs.lend(data.get("label") or "a Choom's picture")["id"]})
            if parts[:2] == ["api", "selfie"] and len(parts) == 4 and parts[2].isdigit() and parts[3] == "done":
                return self.send_json({"returned": jobs.give_back(int(parts[2]))})
            if parts == ["api", "studio", "restart"]:
                self.send_json({"restarting": True})
                threading.Thread(target=restart_studio, daemon=True).start()
                return
            if parts == ["api", "glass", "restart"]:
                job, how = jobs.restart_glass()
                return self.send_json({"job": job, "how": how})
            if parts == ["api", "new-choom"]:
                return self.new_choom(data)
            if parts == ["api", "still"]:
                proj = Project.load(data["choom"])
                if not proj.looks.get("main", {}).get("picture"):
                    return self.fail("pick her main picture first (Looks)")
                color = data.get("color") or proj.data.get("color") or "#9fb4ff"
                return self.send_json({"job": jobs.add("still", {"choom": proj.id, "color": color, "style": data.get("style") or proj.data.get("style", "motes")})})
            if parts == ["api", "review"]:
                return self.send_json({"job": jobs.add("review", {"choom": data["choom"], "clips": data.get("clips", [])})})
            if parts[:2] == ["api", "jobs"] and len(parts) == 4 and parts[3] == "cancel":
                return self.send_json({"cancelled": jobs.cancel(int(parts[2]))})
            if parts[:2] == ["api", "jobs"] and len(parts) == 4 and parts[3] == "next":
                if not jobs.run_next(int(parts[2])):
                    return self.fail("only a waiting render, build or picture can run next")
                return self.send_json({"worklist": jobs.state()})
            if parts == ["api", "jobs", "pause"]:
                return self.send_json({"worklist": jobs.pause()})
            if parts == ["api", "jobs", "resume"]:
                return self.send_json({"worklist": jobs.resume()})
            if parts == ["api", "housekeeping"]:
                cats = [str(c) for c in data.get("categories", [])]
                freed = housekeeping.clean(cats, int(data.get("takesDays", 30)), active_queues(), active_runs(), building())
                return self.send_json({"freed": freed})
        except (KeyError, ValueError) as e:
            return self.fail(str(e))
        except Exception as e:  # anything else: said, logged, never a dropped connection
            traceback.print_exc()
            return self.fail(f"{type(e).__name__}: {e}", 500)
        return self.send_error(404)

    def set_model(self, data):
        """The model new clips and re-rolls are planned with; `planned`: switch every Choom's planned
        clips to it too (queued ones keep theirs: their render is set)."""
        mid = models.get(data["model"])["id"]
        models.set_default(mid)
        switched = 0
        if data.get("planned"):
            for cid in Project.ids():
                with editing(cid) as proj:
                    for c in proj.clips.values():
                        if c["status"] == "planned" and c.get("model") != mid:
                            c["model"] = mid
                            switched += 1
        return self.send_json({**models.public(), "switched": switched, "plannedByModel": planned_by_model()})

    def ask_ideas(self, cid, data):
        """Ask her for ideas for one of her looks (Donny, Nov 9: "the girls are a lot more creative"): the
        Choom app's /api/hologram/ideas queues a request for her that fires within a minute; she sends her
        ideas with glass_wish (they show on the Plan page's wish list) and tells him on Signal."""
        if not choom_ok(cid):
            return self.fail("no such Choom", 404)
        proj = Project.load(cid)
        look = str(data.get("look", ""))
        about = ideas_about(proj, look)
        if not about:
            return self.fail(f"no ideas to ask for in {look or 'that look'}")
        url = (CFG.get("notify") or {}).get("url") or ""
        if not url:
            return self.fail("the Choom app's address isn't set (studio.json notify.url)")
        body = json.dumps({"choom": proj.data.get("name") or cid.title(), "look": look, "about": about}).encode()
        request = urllib.request.Request(url.rstrip("/") + "/api/hologram/ideas", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                answer = json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as e:
            return self.fail(f"the Choom app said {e.code}: {e.read()[:200].decode(errors='replace')}", 502)
        except (urllib.error.URLError, OSError) as e:
            return self.fail(f"couldn't reach the Choom app: {e}", 502)
        return self.send_json({"ok": True, "already": bool(answer.get("already")), "about": about})

    def choom_action(self, cid, action, data):
        names = data.get("names", [])
        rename = None
        with editing(cid) as proj:
            unknown = [n for n in names if n not in proj.clips]
            if unknown:
                return self.fail(f"no clip {unknown[0]}")
            if action == "status":
                if data["status"] not in STATUSES:
                    return self.fail("bad status")
                for n in names:
                    proj.set_status(n, data["status"], data.get("note"))
                # A long move's piece kept that ends free: its last frame is the next piece's start.
                said = longmove.after_status(proj, names)
                if said:
                    return self.send_json({"said": said, "choom": details(proj)})
            elif action == "place":
                for n in names:
                    proj.place(n, bool(data.get("on", True)))
            elif action == "sequence":
                seq = data["sequence"]
                if not seq or (proj.sequence and seq[0] != proj.sequence[0]):
                    return self.fail("her main idle stays first")
                bad = [n for n in seq if proj.clips.get(n, {}).get("status") != "kept"]
                if bad:
                    return self.fail(f"{bad[0]} isn't kept")
                pieces = [n for n in seq if proj.clips[n].get("longPiece") and n not in proj.sequence]
                if pieces:
                    return self.fail(f"{pieces[0]} is a piece of a long move: the joined move goes on the glass, not its pieces")
                proj.data["sequence"] = list(dict.fromkeys(seq))
            elif action == "reroll":  # on the model asked for, else the Studio's default
                model = data.get("model") or None
                if model:
                    models.get(model)
                for n, seed in zip(names, next_seeds(len(names))):
                    proj.reroll(n, seed, model)
                    plan.current(proj, n)  # always from its look as it is now
            elif action == "model":  # planned clips switched to another model before they render
                mid = models.get(data["model"])["id"]
                bad = [n for n in names if proj.clips[n]["status"] != "planned"]
                if bad:
                    return self.fail(f"{bad[0]} is {proj.clips[bad[0]]['status']}: only a planned clip can change its model")
                for n in names:
                    proj.clips[n]["model"] = mid
            elif action == "take":  # bring an earlier take back (its sheet is made again)
                status = proj.use_take(data["name"], int(data["index"]))
                jobs.add("review", {"choom": cid, "clips": [data["name"]]})
                return self.send_json({"status": status, "choom": details(proj)})
            elif action == "deletelook":  # a look out of her project (refused while clips use it)
                try:
                    gone = proj.delete_look(data["look"], bool(data.get("withDropped")))
                except LookHasDropped as e:  # only dropped clips use it: the page asks before they go too
                    return self.send_json({"error": str(e), "dropped": e.count}, 409)
                proj.write_closet()
                return self.send_json({"deleted": gone, "choom": details(proj)})
            elif action == "renameoutfit":  # an outfit, its looks, clips and files under a new name
                names = proj.rename_outfit(data["from"], data["to"], built_clips(cid))
                proj.write_closet()
                return self.send_json({"renamed": names, "choom": details(proj)})
            elif action == "plan":
                library = {(a["pack"], a["key"]): a for a in plan.look_actions(proj.looks.get(data["look"], {}))}
                # Moves written by hand (hers, or a sister's), as this look offers them: their wording,
                # length and pictures come from the clip they were made as.
                mine = {tuple(o["pick"]): o for o in plan.own_options(proj, data["look"]) + plan.same_options(proj, data["look"])}
                items = []
                for i in data["items"]:
                    if i.get("pack") in plan.MADE_PACKS:
                        o = mine.get(("own" if i["pack"] != "same" else "same", f"{i.get('from')}:{i.get('key')}"))
                        if not o:
                            return self.fail(f"{i.get('key')}: not a move that comes in the {data['look']} look")
                        items.append(dict(o))
                    else:
                        items.append(library[(i["pack"], i["key"])] if "pack" in i else dict(i))
                # Your own clip can bring pictures from his computer (a mug she sips from): saved in clean/,
                # picture 2, 3 ... in its wording, and rendered with the reference model.
                for item in items:
                    if item.get("pack") in plan.MADE_PACKS:
                        continue  # its pictures are in clean/ already, the clip it was made as uses them
                    if item.get("refs") and "pack" not in item:
                        if len(item["refs"]) > prompts.MAX_REFS:
                            return self.fail(f"up to {prompts.MAX_REFS} pictures for a clip")
                        saved = save_pictures(cid, [(str(i + 2), r) for i, r in enumerate(item["refs"])])
                        item["refs"] = list(saved.values())
                    else:
                        item.pop("refs", None)
                results = plan.add(proj, data["look"], items)
                used = {f for c in proj.clips.values() for f in c.get("refs", [])}
                sent = {f for item in items if item.get("pack") not in plan.MADE_PACKS for f in item.get("refs", [])}
                for f in sent - used:  # not planned (the name's taken)
                    (PICTURES / f).unlink(missing_ok=True)
                return self.send_json({"results": results, "choom": details(proj)})
            elif action == "long":  # a long move (longmove.py): made, planned, its pieces, joined
                op, key = data.get("op"), data.get("key")
                outfit = data.get("outfit") or None
                try:
                    if op == "create":
                        longmove.create(proj, key, data.get("name") or key, data.get("about", ""), data.get("look", "full"))
                    elif key not in longmove.moves(proj):
                        return self.fail(f"{cid} has no long move {key}")
                    if op == "plan":  # its poses and pieces
                        longmove.set_plan(proj, key, data["pieces"], data.get("poses"))
                    elif op == "pose":  # a pose's picture, from clean/ or sent from his computer
                        if data.get("upload"):
                            saved = save_pictures(cid, [(f"longpose_{key}_{data['pose']}", data["upload"])])
                            data["file"] = next(iter(saved.values()))
                        longmove.set_pose_picture(proj, key, data["pose"], data["file"], outfit)
                    elif op == "piece":  # plan piece n (1-based) as a clip, ready to render
                        name = longmove.plan_piece(proj, key, int(data["n"]), outfit)
                        return self.send_json({"results": [(name, "ok")], "choom": details(proj)})
                    elif op == "join":
                        name = longmove.join(proj, key, outfit)
                        jobs.add("review", {"choom": cid, "clips": [name]})  # its sheet and checks, like a render's
                        return self.send_json({"results": [(name, "joined")], "choom": details(proj)})
                    elif op == "remove":
                        said = longmove.remove(proj, key)
                        return self.send_json({"said": said, "choom": details(proj)})
                    elif op == "rename":  # what she asks for and what it is, in a line
                        longmove.rename(proj, key, data.get("name", ""), data.get("about"))
                    elif op != "create":
                        return self.fail(f"unknown long move op {op}")
                except ValueError as e:
                    return self.fail(str(e))
                return self.send_json({"choom": details(proj)})
            elif action == "change":  # a change of clothes on screen, from one look to another
                name, message = plan.add_change(proj, data["from"], data["to"], data.get("key"), data["text"], data.get("seconds", 5))
                if not name:
                    return self.fail(message)
                return self.send_json({"results": [(name, message)], "choom": details(proj)})
            elif action == "rewrite":
                warnings = plan.rewrite(proj, data["name"], data.get("text"), data.get("seconds"))
                return self.send_json({"warnings": warnings, "choom": details(proj)})
            elif action == "unplan":
                for n in names:
                    if proj.clips[n]["status"] == "planned":
                        proj.unplan(n)
            elif action == "outfit":
                # A new look (an outfit, her full body, her asleep) or a new picture for a look she
                # has. Klein makes a few versions from any look's picture (or one sent from his
                # computer, `upload`), and one is picked later; the look it starts from gives the new
                # look its description.
                base, kind = data["base"], data.get("kind", "outfit")
                if kind == "gone":
                    # The empty glass, for walking on and off: a black picture, made at once.
                    if "gone" in proj.looks:
                        return self.fail("she already has the empty glass (gone)")
                    pictures.gone(proj)
                    return self.send_json({"choom": details(proj)})
                if not proj.looks.get(base, {}).get("picture"):
                    return self.fail(f"no {base} picture to start from")
                if kind not in pictures.KINDS:
                    return self.fail("a new look is an outfit, full body, asleep, a place, clothes for a place, the empty glass, "
                                     "or a new picture for a look she has")
                # An outfit can start from a full body too: Klein changes the clothes on her whole figure
                # and keeps her pose, so the two full bodies match for a change between them (a nightie
                # slipping to the floor).
                if kind not in ("redo", "place") and base_of(base) == "asleep" or kind not in ("redo", "place", "outfit") and base_of(base) == "full":
                    return self.fail("a new look starts from one of her waist-up looks (an outfit from a full body too)")
                if kind == "outfit":
                    if data["when"] not in pictures.WHEN:
                        return self.fail("an outfit is for cold, hot, evening, day or night, or chosen by her")
                    # From another outfit's picture too (Genesis's night look from her plain one), in its pose.
                    look_id = f"{base_of(base)}@{data['when']}{re.sub(r'[^a-z0-9]', '', data.get('name', '').lower())}"
                elif kind == "full":
                    look_id = f"full@{outfit_of(base)}" if outfit_of(base) else "full"  # an outfit's own full body
                elif kind == "asleep":
                    if outfit_of(base) and not outfit_of(base).startswith(("night", "chosen")):
                        return self.fail("she sleeps in her usual clothes, a night outfit or one she chooses")
                    look_id = f"asleep@{outfit_of(base)}" if outfit_of(base) else "asleep"
                elif kind == "placeoutfit":
                    # Clothes she wears only at one of her places (Genesis's long cardigan on her patio, 2026-11-09),
                    # from the place's picture (or the place in other clothes she has there), named by when she
                    # wears them there like her outfits: patio@coolstargaze. The glass changes her into them there.
                    place = base_of(base)
                    if place in pictures.NOT_PLACES or place in plan.SEATS or not proj.looks.get(place, {}).get("does"):
                        return self.fail("clothes for a place start from one of her places (her patio, her campfire)")
                    if data.get("when") not in pictures.WHEN:
                        return self.fail("say when she wears them there: cold, cool, hot, evening, day or night, or chosen by her")
                    o = f"{data['when']}{re.sub(r'[^a-z0-9]', '', data.get('name', '').lower())}"
                    if any(outfit_of(l) == o and base_of(l) in plan.POSES for l in proj.looks):
                        return self.fail(f"{o} is one of her outfits already: give the clothes for {place} a name of their own")
                    if not data.get("wearing", "").strip():
                        return self.fail("say what she wears there")
                    look_id = f"{place}@{o}"
                elif kind == "place":
                    # A place she goes to and stays a while (sitting by her campfire), named by him.
                    look_id = re.sub(r"[^a-z0-9]", "", data.get("name", "").lower())
                    if not look_id or look_id in pictures.NOT_PLACES or look_id[0].isdigit():
                        return self.fail("give the place a name of its own: letters and digits (campfire, chair)")
                    if not proj.looks.get("full", {}).get("picture"):
                        return self.fail("a place needs her full body first: she sits down from it and gets up into it")
                    if not data.get("wearing", "").strip():
                        return self.fail("say where she is and how (sitting on the ground beside a small campfire ...)")
                else:
                    look_id = data.get("look", "")
                    if not proj.looks.get(look_id, {}).get("picture"):
                        return self.fail("choose the look that gets the new picture")
                if kind != "redo" and look_id in proj.looks and proj.looks[look_id].get("picture"):
                    return self.fail(f"she already has {look_id}" + ("; give it another name" if kind == "outfit" else ""))
                # Pictures sent from his computer: one to start from instead of the look's (`upload`),
                # and more for Klein to take things from (`refs`: a dress, shoes, her face close up).
                sent = [("start", data["upload"])] if data.get("upload") else []
                sent += [(str(i + 2), r) for i, r in enumerate(data.get("refs") or [])]
                saved = save_pictures(cid, sent)
                source = saved.pop("start", proj.looks[base]["picture"])
                refs = list(saved.values())
                wearing = data.get("wearing", "").strip()
                if kind == "redo":  # its own clothes, when it starts from another look's picture (her pose there)
                    wearing = pictures.clothes_of(proj.looks[look_id]) if pictures.other_pose(proj, look_id, base) else ""
                keep = proj.looks[base].get("kleinKeep", "") or (proj.looks["main"].get("kleinKeep", "") if kind in ("place", "placeoutfit") else "")
                # Clothes for a place: her pose there, only if he gave her a new one (the blanket held at her chest).
                does = data.get("does", "").strip().rstrip(".") if kind == "placeoutfit" else ""
                if does and does == proj.looks.get(base_of(base), {}).get("does", "").strip().rstrip("."):
                    does = ""
                if not keep and kind == "outfit" and base_of(base) == "full":
                    # A full body has no keep line of its own: the one of the clothes she's in there, waist-up,
                    # without her arms (she stands relaxed), and her pose, so the two full bodies match.
                    own = proj.looks.get(f"main@{outfit_of(base)}" if outfit_of(base) else "main", {}).get("kleinKeep", "")
                    keep = f"{pictures.full_keep(own)}, and her pose" if own else ""
                default = {"outfit": lambda: pictures.outfit_prompt(wearing, keep), "full": lambda: pictures.full_prompt(keep, wearing),
                           "asleep": lambda: pictures.asleep_prompt(keep), "place": lambda: pictures.place_prompt(wearing, keep, bool(data.get("scene"))),
                           "placeoutfit": lambda: pictures.place_outfit_prompt(wearing, keep, does, bool(proj.looks[base_of(base)].get("scene"))),
                           "redo": lambda: pictures.redo_prompt(proj, look_id, base)}[kind]
                prompt = (data.get("prompt") or "").strip() or default()
                # The form as he filled it in (when, name, versions too): a discard puts it back to try again.
                proj.data.setdefault("drafts", {})[look_id] = {"base": base, "kind": kind, "wearing": wearing, "prompt": prompt,
                                                               "pictures": [], "status": "making", "count": int(data.get("count", 3)),
                                                               **({"when": data["when"], "name": data.get("name", "")} if kind in ("outfit", "placeoutfit") else {}),
                                                               **({"does": does} if does else {}),
                                                               **({"name": look_id} if kind == "place" else {}),
                                                               # A place with a setting around her, and the ready-made idea it came from.
                                                               **({"scene": True} if kind == "place" and data.get("scene") else {}),
                                                               **({"activity": str(data["activity"])} if kind == "place" and data.get("activity") else {}),
                                                               **({"upload": True} if data.get("upload") else {}),
                                                               **({"replace": True} if kind == "redo" else {}),
                                                               **({"refs": refs} if refs else {})}
                jobs.add("picture", {"choom": cid, "look": look_id, "source": source, "refs": refs,
                                     "prompt": prompt, "count": int(data.get("count", 3))})
            elif action == "adopt":
                draft = proj.data.get("drafts", {}).get(data["look"])
                if not draft or data["picture"] not in draft["pictures"]:
                    return self.fail("no such draft picture")
                pictures.adopt(proj, data["look"], data["picture"], draft.get("wearing"), draft.get("prompt"), draft.get("base"),
                               bool(draft.get("replace")), bool(draft.get("scene")), draft.get("activity"), draft.get("does"))
                if draft.get("replace"):  # its clips are planned again from the new picture
                    redo, left = plan.repicture(proj, data["look"])
                    return self.send_json({"replanned": redo, "left": left, "choom": details(proj)})
            elif action == "discard":
                draft = proj.data.get("drafts", {}).pop(data["look"], None)
                if draft and draft.get("clean") and data["look"] in proj.looks:
                    proj.looks[data["look"]]["klein"] = draft.get("prompt")  # a retry (reclean) starts from it
            elif action == "reclean":
                # A new Choom whose first pictures were all discarded has no main picture, and every other
                # way to make one starts from a picture she has: Klein cleans up her source picture again.
                look = proj.looks.get("main", {})
                if look.get("picture"):
                    return self.fail("she has her main picture: a new one comes from New look, “a new picture for a look”")
                found = sorted(PICTURES.glob(f"{cid}_source.*"))
                if not found:
                    return self.fail("her source picture is gone from the pictures folder; make her again with + New Choom")
                prompt = (data.get("prompt") or "").strip() or look.get("klein") or pictures.CLEAN_PROMPT
                proj.data.setdefault("drafts", {})["main"] = {"base": None, "prompt": prompt, "pictures": [], "status": "making",
                                                              "clean": True, "count": int(data.get("count", 3))}
                jobs.add("picture", {"choom": cid, "look": "main", "source": found[0].name, "prompt": prompt,
                                     "count": int(data.get("count", 3))})
            elif action == "look":
                if "picture" in data and not (FILE.match(str(data["picture"])) and (PICTURES / str(data["picture"])).is_file()):
                    return self.fail("a look's picture is a file in the pictures folder")
                look = proj.looks.setdefault(data["look"], {})
                # What she wears, changed on the card: the Subject's clothes follow it, unless the Subject
                # was edited too (then it says what he wrote). An outfit's full body made later builds on it.
                if "wearing" in data and data.get("subject", look.get("subject", "")) == look.get("subject", ""):
                    wearing = str(data["wearing"]).strip().rstrip(".")
                    if wearing:
                        data["subject"] = pictures.subject_for(look, wearing, look.get("klein", ""))
                    data["wearing"] = wearing
                for key in ("subject", "ending", "keep", "picture", "wardrobe", "kleinKeep", "wearing", "closetWearing", "closetName"):
                    if key in data:
                        look[key] = data[key]
                if any(k in data for k in ("subject", "ending", "keep")):
                    plan.refresh_prompts(proj, data["look"])  # its planned clips say it the new way
                if "tags" in data:  # closet words; empty goes back to the ones read from her clothes
                    tags = data["tags"] if isinstance(data["tags"], list) else str(data["tags"]).split(",")
                    tags = [w.strip().lower() for w in tags if w.strip()]
                    if tags:
                        look["tags"] = tags
                    else:
                        look.pop("tags", None)
                proj.write_closet()
            elif action == "wish":  # a wish made ("made": it goes on her done list), or let go (it won't be)
                which = lambda w: w["kind"] == data.get("kind") and w["what"] == data.get("what")  # noqa: E731
                gone = [w for w in wishes(cid) if which(w)]
                write_json(PORTRAITS / cid / "wishes.json", [w for w in wishes(cid) if not which(w)])
                if data.get("made") and gone:
                    write_json(PORTRAITS / cid / "wishes_done.json",
                               wishes_done(cid) + [{**gone[0], "made": time.strftime("%Y-%m-%dT%H:%M:%S")}])
            elif action == "movename":
                # What a move is called when a Choom reads her closet, and what it is in a line (one
                # table for all four: studio/moves.json). Saved after this project is: it writes closets.
                word = re.sub(r"[^a-z0-9]", "", str(data.get("word", "")).lower())
                if not word:
                    return self.fail("which move?")
                rename = (word, str(data.get("name", "")), str(data.get("about", "")))
            elif action == "plangap":
                # From her render list: a move she asked for in clothes it wasn't rendered in, planned
                # there with the wording of the clip she has (her own moves, her sisters', the library).
                word, outfit = str(data.get("move", "")), str(data.get("outfit", ""))
                if word.startswith("long") and word[4:] in longmove.moves(proj):  # a long move is planned piece by piece
                    move = longmove.moves(proj)[word[4:]]
                    under = (longmove.SKY_NAMES.get(outfit, outfit) if longmove.at_place(move) else (outfit or "her usual clothes"))
                    return self.fail(f"\"{move['name']}\" is a long move: plan its pieces under Plan & render > Long moves, "
                                     f"{'under' if longmove.at_place(move) else 'in'} {under}")
                gap = gap_clip(proj, word, outfit)
                if not gap:
                    return self.fail("she has no kept clip of that move to make it from")
                new, look = gap
                if look not in proj.looks or not proj.looks[look].get("picture"):
                    return self.fail(f"it needs the {look} look first (New look: her full body in those clothes)")
                if new in proj.clips and proj.clips[new]["status"] != "dropped":
                    return self.fail(f"{new} is {proj.clips[new]['status']} already")
                option = next((o for o in plan.options(proj, look) if o["name"] == new), None)
                if not option:
                    return self.fail(f"Plan & render has no {new} for {look}: write it there as your own clip")
                item = dict(option) if option["pack"] in plan.MADE_PACKS else \
                    {(a["pack"], a["key"]): a for a in plan.look_actions(proj.looks[look])}[(option["pack"], option["key"])]
                results = plan.add(proj, look, [item])
                return self.send_json({"results": results, "look": look, "choom": details(proj)})
            elif action == "home":
                # Her home pose: the one she falls asleep from, wakes into and changes clothes in (Aloy's
                # is relaxed, hand down). Clips planned from now on take it; built ones at the next build.
                pose = str(data.get("pose", ""))
                if pose not in ("main", "relaxed") or (pose != "main" and pose not in proj.looks):
                    return self.fail("her home pose is main, or relaxed if she has that look")
                proj.data["home"] = pose
            elif action == "fullshare":
                # How much of her quiet time the glass shows her in a full body (Donny, Nov 9: she cut to it
                # for one clip and straight back). Saved in her project and in portraits/<id>/prefs.json,
                # which the glass reads again every minute: no build.
                look, share = str(data.get("look", "")), data.get("share")
                if look not in proj.looks or base_of(look) != "full":
                    return self.fail("pick one of her full-body looks")
                shares = proj.data.setdefault("fullShare", {})
                if share is None:
                    shares.pop(look, None)
                else:
                    share = float(share)
                    if not 0 <= share <= FULL_SHARE_MAX:
                        return self.fail(f"between 0 and {round(FULL_SHARE_MAX * 100)}%")
                    shares[look] = round(share, 2)
                proj.write_prefs()
            else:
                return self.fail("unknown action", 404)
        if rename:
            set_move_name(*rename)
        return self.send_json({"choom": details(Project.load(cid))})

    def new_choom(self, data):
        """A new Choom: her project, her picture, and either Klein clean-ups of it to pick her main
        picture from, or the picture itself as her main look."""
        cid = data.get("id", "").strip().lower()
        if not re.fullmatch(r"[a-z][a-z0-9]{1,23}", cid):
            return self.fail("her id is her name in lower case, letters and digits (as the Choom app calls her)")
        if Project.file(cid).exists():
            return self.fail(f"there is already a Choom called {cid}")
        raw = base64.b64decode(data["picture"].split(",", 1)[-1])
        ext = ".jpg" if raw[:3] == b"\xff\xd8\xff" else ".png" if raw[:8] == b"\x89PNG\r\n\x1a\n" else ".webp" if raw[8:12] == b"WEBP" else None
        if not ext:
            return self.fail("the picture should be a PNG, JPEG or WebP")
        source = f"{cid}_source{ext}"
        (PICTURES / source).write_bytes(raw)
        who = data.get("who", "").strip().rstrip(".")
        proj = Project.new(cid, data.get("name") or cid.title())
        proj.data.update(color=data.get("color") or "#9fb4ff", style=data.get("style") or "motes")
        main = {"subject": f"{who}, glowing softly against a plain pure black background" if who else "",
                "ending": "She stays in the same place and ends exactly as she began, facing the viewer.",
                "wardrobe": f"{who.split(', wearing')[0]}, wearing {{wearing}}, glowing softly against a plain pure black background" if who else ""}
        if data.get("clean", True):
            prompt = data.get("prompt") or pictures.CLEAN_PROMPT
            proj.looks["main"] = {**main, "picture": None}
            proj.data["drafts"] = {"main": {"base": None, "prompt": prompt, "pictures": [], "status": "making", "clean": True}}
            jobs.add("picture", {"choom": cid, "look": "main", "source": source, "prompt": prompt, "count": int(data.get("count", 3))})
        else:
            proj.looks["main"] = {**main, "picture": source}
        proj.save()
        return self.send_json({"choom": details(proj)})

    def start_render(self, data):
        """Queue planned clips ([[choom, clip], ...], or every planned clip of the Chooms named) and
        start rendering now or at a time (epoch seconds)."""
        picks = [tuple(p) for p in data.get("picks", [])]
        for cid in data.get("chooms", []):
            proj = Project.load(cid)
            picks += [(cid, n) for n, c in proj.clips.items() if c["status"] == "planned"]
        if not picks:
            return self.fail("nothing planned to render")
        name = data.get("queue") or time.strftime("studio_%Y%m%d-%H%M%S")
        if not NAME.match(name):
            return self.fail("bad queue name")
        # Two renders started in the same second would share a queue (the second overwriting the first's).
        base, n = name, 2
        while (WORKSPACE / "queue" / f"{name}_plan.json").exists():
            name, n = f"{base}-{n}", n + 1
        render.make_queue(name, picks)
        job = jobs.add("render", {"queue": name, "clips": len(picks)}, not_before=float(data.get("at", 0)))
        return self.send_json({"job": job, "ahead": self.ahead(job)})

    @staticmethod
    def ahead(job):
        """What a new GPU job waits behind: [kind, ...] of GPU jobs running or due before it, and
        whether the work list is paused."""
        with jobs.lock:
            before = [j["kind"] for j in jobs.jobs if j["id"] < job["id"] and jobs.LANES[j["kind"]] == "gpu"
                      and (j["status"] in jobs.BUSY or (j["status"] == "waiting" and j.get("not_before", 0) <= time.time()))]
            return {"jobs": before, "paused": jobs.worklist["paused"] or jobs.worklist["pausing"]}

    def stage_work(self, data):
        """Her stage clothes, made on the lounge card (stage.py): {action, choom, key, ...}.
        new {name, wearing, wish?}: Klein drafts of her in the new clothes · again {wearing?}: more drafts ·
        pickswap {file} · views {views: [...], count?}: takes of those views · pick {view, file} ·
        finish: into her lounge closet · discard."""
        cid = str(data.get("choom") or songs.settings()["choom"])
        action, key = str(data.get("action") or ""), str(data.get("key") or "")
        if action != "new" and not stage.KEY.match(key):
            return self.fail("which stage outfit?")
        busy = lambda: any(j["kind"] == "stage" and j["status"] in jobs.ACTIVE and j["args"]["key"] == key for j in jobs.jobs)  # noqa: E731
        job = None
        try:
            if action == "new":
                key = stage.begin(cid, str(data.get("name") or ""), str(data.get("wearing") or ""), str(data.get("wish") or ""))
                job = jobs.add("stage", {"key": key, "step": "swap", "choom": cid, "name": stage.making(key)["name"]})
            elif action == "again":
                m = stage.making(key)
                if not m or busy():
                    return self.fail("Klein is still on it" if m else "nothing is being made there")
                if (stage.folder(key) / "set.json").exists():
                    return self.fail("that outfit is in her closet: its clothes stay as they are (make a new outfit instead)")
                if str(data.get("wearing") or "").strip():
                    m["wearing"] = str(data["wearing"]).strip().rstrip(".")
                    stage.write(key, m)
                job = jobs.add("stage", {"key": key, "step": "swap", "choom": cid, "name": m["name"]})
            elif action == "pickswap":
                if busy():
                    return self.fail("Klein is still on it")
                stage.pick_swap(key, str(data.get("file") or ""))
            elif action == "views":
                m = stage.more(key, cid)
                chosen = [v for v in data.get("views") or [] if v in stage.views() and v != "standing"]
                if busy():
                    return self.fail("Klein is still on it")
                if not chosen:
                    return self.fail("tick the views to make")
                if not stage.full_of(key):
                    return self.fail("pick the picture of her in the new clothes first" if not m["picks"].get("standing")
                                     else "this outfit's full-size lounge picture is gone, so no more views can be made from it")
                job = jobs.add("stage", {"key": key, "step": "views", "views": chosen, "count": int(data.get("count") or 2),
                                         "choom": cid, "name": m["name"]})
            elif action == "fixhand":  # a take he likes but for one hand: Klein redraws that hand only, three takes
                m = stage.making(key)
                view, file = str(data.get("view") or ""), str(data.get("file") or "")
                if not m or file not in m.get("takes", {}).get(view, []):
                    return self.fail("no such take")
                if busy():
                    return self.fail("Klein is still on it")
                job = jobs.add("stage", {"key": key, "step": "hand", "views": [view], "file": file, "count": 3,
                                         "which": str(data.get("which") or "")[:200], "choom": cid, "name": m["name"]})
            elif action == "pick":
                stage.pick(key, str(data.get("view") or ""), str(data.get("file") or ""))
            elif action == "finish":
                if busy():
                    return self.fail("Klein is still on it")
                stage.finish(key)  # the glass reads her lounge closet from these folders (tools/closet.py lounge)
            elif action == "discard":
                for j in [j for j in jobs.jobs if j["kind"] == "stage" and j["status"] in jobs.ACTIVE and j["args"]["key"] == key]:
                    jobs.cancel(j["id"])
                stage.discard(key)
            else:
                return self.fail("no such step")
        except ValueError as e:
            return self.fail(str(e))
        proj = Project.load(cid)
        return self.send_json({"choom": details(proj), **({"job": job, "ahead": self.ahead(job)} if job else {})})

    def start_song(self, data):
        """A song job: {sid, outfit?, at?} makes and renders a song from her list (now, or at `at`, epoch s);
        {sid, approve: true} puts a finished one on the glass (after he has watched it)."""
        sid = str(data.get("sid") or "")
        entry = songs.catalog().get(sid)
        if not NAME.match(sid) or not entry:
            return self.fail("no such song on her list")
        if data.get("approve"):
            if "finish" not in songs.state(sid).get("stages", {}):
                return self.fail("that song isn't finished yet")
            job = jobs.add_song(sid, entry["title"], approve=True)
        else:
            if not entry.get("fit"):
                return self.fail(f"{entry['title']} isn't one for the lounge: {entry.get('why', '')}")
            outfit = data.get("outfit") or songs.least_sung(songs.settings()["choom"])
            try:
                job = jobs.add_song(sid, entry["title"], outfit, at=float(data.get("at") or 0))
            except RuntimeError as e:
                return self.fail(str(e))
        return self.send_json({"job": job, "ahead": self.ahead(job)})

    def start_build(self, data):
        """Build her sequence: now, at a time (`at`, epoch s), or after the render waiting or running
        (`after`: "render"). A build reads her sequence when it starts, so one already waiting covers
        this click too (its time changes to the new one, if one is given)."""
        proj = Project.load(data["choom"])
        trouble = build.problems(proj)
        if trouble:
            return self.fail("; ".join(trouble))
        at, after = float(data.get("at") or 0), None
        if data.get("after") == "render":
            with jobs.lock:
                renders = [j for j in jobs.jobs if j["kind"] == "render" and j["status"] in ("waiting", "running", "paused")]
            if not renders:
                return self.fail("no render is waiting or running to build after")
            after = renders[-1]["id"]
        with jobs.lock:
            waiting = next((j for j in jobs.jobs if j["kind"] == "build" and j["status"] == "waiting"
                            and j["args"]["choom"] == proj.id), None)
            if waiting:
                if "at" in data or "after" in data:
                    waiting["not_before"] = at
                    if after:
                        waiting["after"] = after
                    else:
                        waiting.pop("after", None)
                    jobs.save()
                return self.send_json({"job": waiting, "already": True, "ahead": self.ahead(waiting)})
        job = jobs.add("build", {"choom": proj.id, "relaunch": data.get("relaunch", True)}, not_before=at, after=after)
        return self.send_json({"job": job, "ahead": self.ahead(job)})


STARTED = time.time()


def studio_now():
    """When this Studio started and whether its code has changed since (a fix that only loads on a
    restart), plus the work running now, for the question before Restart the Studio."""
    here = Path(__file__).parent
    newer = sorted(f.name for f in list(here.glob("*.py")) + list(here.parent.glob("tools/closet.py"))
                   if f.stat().st_mtime > STARTED)
    return {"started": STARTED, "newer": newer,
            "running": [j["kind"] for j in list(jobs.jobs) if j["status"] == "running"]}


def restart_studio():
    """Restart the Studio (Donny, 2026-12-12: a fix hadn't loaded and no button of his restarted it; Restart
    the glass doesn't). The same command again in this process's place, so launch.sh still finds one Studio;
    renders, builds, pictures and songs run in sessions of their own and are picked up again (jobs.py)."""
    time.sleep(0.5)  # the answer goes out first
    os.execvp("python3", ["python3", *sys.argv])


def serve():
    ensure_workspace()
    host, port = CFG.get("host", "127.0.0.1"), int(CFG["port"])
    httpd = ThreadingHTTPServer((host, port), Handler)  # first, so a second Studio stops here, before any work
    jobs.start_workers()
    print(f"Glass Studio on http://{host}:{port}  (workspace {WORKSPACE})", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    serve()
