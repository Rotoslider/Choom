"""A Choom's project file: everything her glass is made from, in one place.

    {
      "id": "aloy", "name": "Aloy", "version": 1,
      "looks": {                      # one per pose the page knows: main, relaxed, full, asleep, relaxed@evening...
        "relaxed": {"picture": "aloy_relaxed_1.png",          # her clean start picture (workspace clean/)
                    "subject": "A young woman with ... against a plain pure black background, her arms relaxed at her sides",
                    "ending": "She stays in the same place and ends exactly as she began, facing the viewer ..."}
      },
      "clips": {                      # every clip planned or made, by name (the file in clips/ without .mp4)
        "aloy_relaxed_glance": {"from": "relaxed", "to": "relaxed", "prompt": "...", "seed": 9321,
                                "frames": 124, "status": "kept", "queue": "poses3", "flags": [], "note": ""}
      },
      "sequence": ["aloy_base", ...]  # the clips on the glass, her main idle first (make_alive.py's list)
    }

A clip's status: planned (not yet queued), queued (in a render queue), rendered (made, not reviewed),
kept, or dropped. Only kept clips can be on the glass. Re-rolling a clip renders it again under the
same name with a new seed; the old take is remembered in its history. A clip's "model" is the video
model it renders with or was made with (models.py; none: H3, from before the choice).
"""
import contextlib
import fcntl
import json
import os
import re
import sys
import time

import models
from config import CLIPS, PICTURES, PORTRAITS, PROJECTS, SHEETS, TOOLS

sys.path.insert(0, str(TOOLS))
import closet  # noqa: E402
from clip_roles import clip_role  # noqa: E402

STATUSES = ("planned", "queued", "rendered", "kept", "dropped")
NOT_CHOOMS = {"jobs", "worklist", "notify", "schedule", "moves", "songs_nightly"}  # json files in studio/ that aren't Choom projects
BUILD_MINUTES_PER_CLIP = 2.5  # masks, depth and relief of one new clip in a build (October 2026 builds)
TAKES = CLIPS / "takes"  # earlier takes of re-rolled clips (render.collect)
WHEN_WORDS = ("cold", "cool", "hot", "evening", "day", "night", "chosen")  # an outfit's name starts with when she wears it


class LookHasDropped(ValueError):
    """A look that only dropped clips use: deleting it deletes them too, so the page asks first."""
    def __init__(self, count):
        super().__init__(f"{count} dropped clip{'s use' if count > 1 else ' uses'} this look; {'they' if count > 1 else 'it'}'d be deleted with it")
        self.count = count


def take_name(name, path):
    """The name render.collect gives a clip's file when a re-roll replaces it: <clip>_<its file time>.mp4."""
    return f"{name}_{time.strftime('%Y%m%d-%H%M%S', time.localtime(path.stat().st_mtime))}.mp4"


def outfit_of(pose):
    return pose.split("@", 1)[1] if "@" in pose else None


def base_of(pose):
    return pose.split("@", 1)[0]


def roles(cid, name):
    moods, start, end = clip_role(cid, f"{name}.mp4")
    return moods, start, end


class Project:
    def __init__(self, data):
        self.data = data

    # --- files -----------------------------------------------------------------------------
    @staticmethod
    def file(cid):
        return PROJECTS / f"{cid}.json"

    @classmethod
    def ids(cls):
        # The Studio's own files beside the projects (the work list) aren't Chooms.
        return sorted(p.stem for p in PROJECTS.glob("*.json") if p.stem not in NOT_CHOOMS)

    @classmethod
    def load(cls, cid):
        return cls(json.loads(cls.file(cid).read_text()))

    @classmethod
    def new(cls, cid, name):
        return cls({"id": cid, "name": name, "version": 1, "looks": {}, "clips": {}, "sequence": []})

    def save(self):
        """Written whole and swapped in, so the Studio page never reads half a file."""
        path = self.file(self.id)
        part = path.with_suffix(".part")
        part.write_text(json.dumps(self.data, indent=1))
        os.replace(part, path)

    # --- fields ----------------------------------------------------------------------------
    @property
    def id(self):
        return self.data["id"]

    @property
    def looks(self):
        return self.data["looks"]

    @property
    def clips(self):
        return self.data["clips"]

    @property
    def sequence(self):
        return self.data["sequence"]

    def clip_file(self, name):
        return CLIPS / f"{name}.mp4"

    def picture_file(self, look):
        pic = self.looks.get(look, {}).get("picture")
        return PICTURES / pic if pic else None

    def look_model(self, look):
        """The model a look's clips render with when it names one ("model": "h3"), else None (the Studio's
        default). Optic's standing porch spots (Dec 19 2026): on 10Eros she walked toward the camera in 20
        of 21 standing loops, whatever the picture or the words; on H3 she stood still in 5 of 5."""
        m = self.looks.get(look, {}).get("model")
        return m if m in models.ids() else None

    def add_clip(self, name, **fields):
        moods, start, end = roles(self.id, name)
        clip = {"from": start, "to": end, "moods": moods, "status": "planned", "flags": [], "note": "",
                "model": self.look_model(start) or models.default()}  # the model it renders with (models.py); the page can switch it
        clip.update(fields)
        self.clips[name] = clip
        return clip

    def set_status(self, name, status, note=None):
        assert status in STATUSES, status
        clip = self.clips[name]
        # A new take kept after a re-roll of a clip that was on the glass goes back on (re-rolled from On
        # the glass, it came off only until there was a better take).
        back = (status == "kept" and clip["status"] == "rendered" and (clip.get("history") or [{}])[-1].get("onGlass")
                and name not in self.sequence)
        clip["status"] = status
        if note is not None:
            clip["note"] = note
        if status != "kept" and name in self.sequence and name != self.sequence[0]:
            self.sequence.remove(name)
        if back:
            self.sequence.append(name)
        clip["changed"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    def reroll(self, name, seed, model=None):
        """Plan the clip again under the same name with a new seed, on `model` (when not given: the model its
        look names, else the Studio's default); the old take goes in its history, with the model that made it and the name its file
        gets in clips/takes/ once the new one lands (render.collect names it from the file's time), so it
        can be brought back (use_take)."""
        clip = self.clips[name]
        old = {k: clip.get(k) for k in ("seed", "status", "note", "flags", "checks", "queue", "rendered")}
        old["model"] = models.of(clip)
        old["onGlass"] = name in self.sequence
        if self.clip_file(name).exists():
            old["take"] = take_name(name, self.clip_file(name))
        clip.setdefault("history", []).append(old)
        clip.update({"seed": seed, "status": "planned", "flags": [], "note": "", "queue": None,
                     "model": models.get(model)["id"] if model else (self.look_model(clip["from"]) or models.default())})
        clip.pop("checks", None)
        if name in self.sequence and name != self.sequence[0]:
            self.sequence.remove(name)

    def unplan(self, name):
        """Take a planned clip back out: a new one is forgotten, a re-roll goes back to its old take."""
        clip = self.clips[name]
        if not clip.get("history"):
            del self.clips[name]
            return
        old = clip["history"].pop()
        on_glass = old.pop("onGlass", False)
        old.pop("take", None)  # its file never moved: the re-roll hadn't rendered
        clip.update({k: v for k, v in old.items() if v is not None})
        clip["model"] = old.get("model") or models.LEGACY  # the model of the take it goes back to
        if not clip["history"]:
            del clip["history"]
        if on_glass and clip["status"] == "kept" and name not in self.sequence:
            self.sequence.append(name)

    # --- earlier takes (a re-roll renders a clip again; render.collect moves the old file to takes/) ----
    def takes(self, name):
        """The earlier takes of a clip whose files are still in clips/takes/: [(history index, file)].
        A take re-rolled since this was added says its file name; an older one is found by time (its
        file is named from when it was written, shortly before it was collected as rendered)."""
        clip = self.clips.get(name, {})
        files = sorted(p.name for p in TAKES.glob(f"{name}_*.mp4")) if TAKES.is_dir() else []
        out = []
        for i, h in enumerate(clip.get("history", [])):
            if h.get("take") in files:
                out.append((i, h["take"]))
                continue
            try:
                rendered = time.mktime(time.strptime(h.get("rendered") or "", "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                continue
            near = []
            for f in files:
                try:
                    t = time.mktime(time.strptime(f[len(name) + 1:-4], "%Y%m%d-%H%M%S"))
                except ValueError:
                    continue
                if 0 <= rendered - t <= 900:
                    near.append((rendered - t, f))
            if near:
                out.append((i, min(near)[1]))
        return out

    def use_take(self, name, index):
        """Bring an earlier take back: its file becomes the clip again, with its seed, status and note,
        and the take it replaces goes to clips/takes/ in its place in the history. The clip's sheet is
        made again (its checks are dropped), and its file is marked new so the next build remakes its
        depth and cut-out. Returns the restored status."""
        clip = self.clips[name]
        if clip["status"] not in ("rendered", "kept", "dropped"):
            raise ValueError(f"{name} is {clip['status']}: keep the old take with Keep the old take (Plan & render)")
        found = dict(self.takes(name))
        if index not in found:
            raise ValueError("that take's file isn't in clips/takes any more")
        current, old = self.clip_file(name), TAKES / found[index]
        if not current.exists():
            raise ValueError(f"no file for {name}")
        h = clip["history"][index]
        now = {k: clip.get(k) for k in ("seed", "status", "note", "flags", "queue", "rendered")}
        now["model"] = models.of(clip)
        now["onGlass"] = name in self.sequence
        now["take"] = take_name(name, current)
        if (TAKES / now["take"]).exists():  # two takes written in the same second
            now["take"] = now["take"][:-4] + "b.mp4"
        current.rename(TAKES / now["take"])
        old.rename(current)
        os.utime(current)  # newer than her depth and cut-out caches, so the build remakes them
        clip["history"][index] = now
        for k in ("seed", "status", "note", "flags", "queue", "rendered"):
            if h.get(k) is not None:
                clip[k] = h[k]
        clip["model"] = h.get("model") or models.LEGACY  # a take from before models were recorded: H3's
        clip.pop("checks", None)
        clip["changed"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        if clip["status"] != "kept" and name in self.sequence and name != self.sequence[0]:
            self.sequence.remove(name)
        elif clip["status"] == "kept" and h.get("onGlass") and name not in self.sequence:
            self.sequence.append(name)
        return clip["status"]

    # --- deleting and renaming looks ------------------------------------------------------------
    def delete_look(self, look_id, with_dropped=False):
        """Take a look out of her project; its picture stays in clean/. Never her main look, and not while
        clips that aren't dropped start or end in it. Clips all dropped go too, but only when asked
        (with_dropped), since their history goes with them. Returns the clips that went."""
        if look_id == "main":
            raise ValueError("her main look stays")
        if look_id not in self.looks:
            raise ValueError(f"she has no look {look_id}")
        users = [n for n, c in self.clips.items() if look_id in (c["from"], c["to"])]
        live = [n for n in users if self.clips[n]["status"] != "dropped"]
        if live:
            raise ValueError(f"{len(live)} clip{'s use' if len(live) > 1 else ' uses'} {look_id} "
                             f"({', '.join(live[:3])}{' …' if len(live) > 3 else ''}): drop them, or remove planned ones, first")
        if users and not with_dropped:
            raise LookHasDropped(len(users))
        for n in users:
            del self.clips[n]
        del self.looks[look_id]
        self.data.get("drafts", {}).pop(look_id, None)
        return users

    def rename_outfit(self, old, new, built=()):
        """Give an outfit a new name: all its looks (main@, relaxed@, full@, asleep@), its clips and
        their files (clips/, sheets, earlier takes) move to it, change-of-clothes clips into it too,
        since a clip's name says which look it's in. The name starts with when she wears it (cold, hot,
        evening, day, night, or chosen: only when she picks it), so renaming can change that. Not while any of its clips is queued, placed
        on the glass or built (the glass plays them by name): take them off and build first. Returns
        {old clip name: new}."""
        if not re.fullmatch(r"[a-z0-9]+", new or ""):
            raise ValueError("an outfit's name is lower-case letters and digits")
        if not new.startswith(WHEN_WORDS):
            raise ValueError(f"an outfit's name starts with when she wears it: {', '.join(WHEN_WORDS)}")
        looks = [lid for lid in self.looks if outfit_of(lid) == old]
        if not looks:
            raise ValueError(f"she has no outfit {old}")
        if new == old or any(outfit_of(lid) == new for lid in self.looks):
            raise ValueError(f"she already has an outfit called {new}")
        relook = lambda lid: f"{base_of(lid)}@{new}" if outfit_of(lid) == old else lid  # noqa: E731
        into = re.compile(rf"(?<=[-_])([a-z0-9]*?)change_{re.escape(old)}(?=_|$)")  # fullchange_, patiochange_ too
        names = {}
        for n in self.clips:
            m = f"{self.id}_{new}-" + n[len(f"{self.id}_{old}-"):] if n.startswith(f"{self.id}_{old}-") else n
            m = into.sub(lambda x: f"{x.group(1)}change_{new}", m)
            if m != n:
                names[n] = m
        built = set(built)
        blocked = [n for n in names if self.clips[n]["status"] == "queued" or n in self.sequence or n in built]
        if blocked:
            raise ValueError(f"{len(blocked)} of its clips are queued, on the glass or built ({', '.join(blocked[:3])}"
                             f"{' …' if len(blocked) > 3 else ''}): take them off the glass and build first, or keep the name")
        clash = [m for m in names.values() if m in self.clips and m not in names]
        if clash:
            raise ValueError(f"she already has a clip called {clash[0]}")
        for n, m in names.items():
            _, start, end = roles(self.id, m)
            c = self.clips[n]
            if (start, end) != (relook(c["from"]), relook(c["to"])):
                raise ValueError(f"{m} would be read as {start} to {end}, not {relook(c['from'])} to {relook(c['to'])}")
        for n, m in names.items():
            for src, dst in ((CLIPS / f"{n}.mp4", CLIPS / f"{m}.mp4"), (SHEETS / f"{n}.jpg", SHEETS / f"{m}.jpg")):
                if src.exists():
                    src.rename(dst)
            if TAKES.is_dir():
                for t in TAKES.glob(f"{n}_*.mp4"):
                    if re.fullmatch(re.escape(n) + r"_\d{8}-\d{6}b?\.mp4", t.name):
                        t.rename(TAKES / (m + t.name[len(n):]))
            c = self.clips.pop(n)
            c["from"], c["to"] = relook(c["from"]), relook(c["to"])
            for h in c.get("history", []):
                if (h.get("take") or "").startswith(n + "_"):
                    h["take"] = m + h["take"][len(n):]
            self.clips[m] = c
        for lid in looks:
            self.looks[relook(lid)] = self.looks.pop(lid)
            drafts = self.data.get("drafts", {})
            if lid in drafts:
                drafts[relook(lid)] = drafts.pop(lid)
        return names

    def place(self, name, on=True):
        """Put a kept clip on the glass, or take it off (her main idle always stays, first)."""
        if on:
            if self.clips[name]["status"] != "kept":
                raise ValueError(f"{name} isn't kept yet")
            if self.clips[name].get("longPiece"):  # a piece goes on only inside its joined long move
                raise ValueError(f"{name} is a piece of a long move: the joined move goes on the glass, not its pieces")
            if name not in self.sequence:
                self.sequence.append(name)
        elif name in self.sequence and name != self.sequence[0]:
            self.sequence.remove(name)

    # --- her closet on the glass (tools/closet.py) ----------------------------------------------
    def closet_words(self, look_id):
        """The words she can ask for a look by: its own, or ones read from what she wears in it."""
        look = self.looks.get(look_id, {})
        return look.get("tags") or closet.default_tags(look_id, look.get("subject", ""),
                                                       self.looks.get("main", {}).get("subject", ""))

    def write_closet(self):
        """portraits/<id>/closet.json, which the glass answers her requests from: each outfit's closet
        words and what she wears in it, and words given to clips. Only for a Choom on the glass."""
        f = PORTRAITS / self.id / "closet.json"
        if not f.parent.is_dir():
            return
        looks, main = {}, self.looks.get("main", {}).get("subject", "")
        usual = closet.wearing(main)
        for lid in sorted(self.looks, key=lambda l: (base_of(l) != "main", l)):  # main@evening before relaxed@evening
            o, subject = outfit_of(lid), self.looks[lid].get("subject", "")
            if o and o not in looks and base_of(lid) in ("main", "relaxed", "asleep"):  # the outfit, not its full body
                # closetWearing: a look's own words for her answer, where its subject line can't give them
                # (Genesis's sunset: her usual motes with a desert sunset below her, Nov 19 2026).
                worn = self.looks[lid].get("closetWearing") or closet.wearing(subject, main)
                looks[o] = {"tags": self.closet_words(lid),  # her usual clothes, changed some other way: say how
                            "wearing": closet.same_clothes(subject, main) if worn == usual else worn,
                            # closetName: a few words of his for a list of her clothes ("denim overalls")
                            **({"name": self.looks[lid]["closetName"]} if self.looks[lid].get("closetName") else {})}
        # Clothes she wears only at one of her places (her long cardigan on the patio): what she wears, and where.
        there = {}
        for lid, look in sorted(self.looks.items()):
            o, place = outfit_of(lid), base_of(lid)
            if o and look.get("does") and place not in closet.SEATS and not look.get("sky"):  # (a sky is not clothes)
                worn = look.get("wearing") or closet.wearing(look.get("subject", ""), main)
                entry = there.setdefault(o, {"tags": look.get("tags") or closet.default_tags(lid, f"wearing {worn}", main),
                                             "wearing": worn, "places": []})
                entry["places"].append(place)
        # Her places (sitting by her campfire): where she is and how, for her request and the answer.
        # A place with several spots (looks with "world": Aloy's porch) is one place to her, under the
        # world's name, described by its "worldDoes"; "worlds" lists its spots for the glass.
        places = {lid: look.get("worldDoes") or look["does"] for lid, look in sorted(self.looks.items())
                  if look.get("does") and lid not in closet.SEATS and "@" not in lid and look.get("world", lid) == lid}
        worlds = {w: sorted(l for l, k in self.looks.items() if k.get("world") == w and "@" not in l)
                  for w in sorted({k["world"] for k in self.looks.values() if k.get("world")})}
        # A world none of whose spots carries its name (Optic's porch has no steps, Dec 19 2026) is still a
        # place by that name: described by whichever of its spots has the words, else its first spot.
        for w, spots in worlds.items():
            if w not in places and spots:
                places[w] = next((self.looks[s]["worldDoes"] for s in spots if self.looks[s].get("worldDoes")),
                                 self.looks[spots[0]].get("does", ""))
        # What she wears at a whole-glass place: the clothes in its pictures, which she is in whenever she
        # is there ({world: {"": under its own sky, "skysnow": a sky whose clothes differ}}). These places
        # aren't rendered once per outfit, so her closet showed one as rendered in none of her clothes and
        # she read it as a place with no clothes at all (Eve's porch, Dec 24 2026).
        world_clothes = {}
        for w, spots in worlds.items():
            worn_at = {}
            for lid, look in sorted(self.looks.items()):
                worn = closet.world_wearing(look.get("subject", "")) if base_of(lid) in spots else ""
                if worn:
                    worn_at.setdefault(outfit_of(lid) or "", worn)
            if worn_at.get(""):
                world_clothes[w] = {sky: worn for sky, worn in worn_at.items() if not sky or worn != worn_at[""]}
        data = {"usual": usual, "looks": looks,
                "moves": {n: c["tags"] for n, c in sorted(self.clips.items()) if c.get("tags")},
                "places": dict(sorted(places.items())),
                **({"worlds": worlds} if worlds else {}),
                **({"placeClothes": there} if there else {}),
                **({"worldClothes": world_clothes} if world_clothes else {})}
        text = json.dumps(data, indent=1) + "\n"
        if not f.exists() or f.read_text() != text:
            part = f.with_suffix(".part")  # swapped in whole: the glass's server reads it any moment
            part.write_text(text)
            os.replace(part, f)
        # What her moves are called and what each one is (move_names), in a file of its own beside it.
        names = json.dumps(move_names(), indent=1) + "\n"
        m = f.with_name("moves.json")
        if not m.exists() or m.read_text() != names:
            part = m.with_suffix(".moves-part")
            part.write_text(names)
            os.replace(part, m)

    def write_prefs(self):
        """portraits/<id>/prefs.json, her settings the glass reads again every minute (living.js): how much
        of her quiet time it shows each full body (fullShare, {"full@evening": 0.3}; a full body not listed
        keeps the glass's own, about one quiet clip in fourteen and straight back), and her places with a
        setting around her (scenes: ["patio"]), where the glass's own particles fade out so they don't
        hide it (Genesis's swirling particles covered the stars over her patio, 2026-11-09)."""
        f = PORTRAITS / self.id / "prefs.json"
        if not f.parent.is_dir():
            return
        # steady: her places that fill the whole glass (fullFrame: Aloy's porch); a build holds their
        # background still (tools/make_alive.py steady_background).
        steady = sorted(l for l, look in self.looks.items() if look.get("fullFrame"))
        text = json.dumps({"fullShare": self.data.get("fullShare", {}),
                           "scenes": sorted(l for l, look in self.looks.items() if look.get("scene")),
                           **({"steady": steady} if steady else {}),
                           # worlds: the spots of a place that is several pictures ({"porchchair": "porch"}); one stay
                           # covers them and she moves between them (living.js spotMove).
                           **({"worlds": worlds} if (worlds := {l: k["world"] for l, k in sorted(self.looks.items())
                                                                if k.get("world") and "@" not in l}) else {}),
                           # skySpots: where she goes first at a place under each sky ({"porch": {"skysnow": "porchrail"}};
                           # Genesis's wish, Dec 29 2026; living.js skySpot).
                           **({"skySpots": self.data["skySpots"]} if self.data.get("skySpots") else {})}, indent=1) + "\n"
        if not f.exists() or f.read_text() != text:
            part = f.with_suffix(".prefs-part")
            part.write_text(text)
            os.replace(part, f)

    # --- what the glass needs before it plays a look -----------------------------------------------
    def readiness(self, built=()):
        """Per look and per outfit, how far it is from the glass, and warnings for the two easy misses:
        a look whose kept clips were never put on the glass (Genesis's 49 shop close-ups), and an
        outfit's full body or asleep look on the glass while she can't wear the outfit. The glass plays
        full@X and asleep@X only while she wears X, and she wears X only with a loop she can talk over
        in main@X or relaxed@X on it. built: the clips her glass plays now (alive.json).
        Returns {"looks": {look: {kept, placed, unbuilt, talk}}, "outfits": {o: {...}}, "warnings": [...]}."""
        seq, built = set(self.sequence), set(built)
        looks = {lid: {"kept": 0, "placed": 0, "unbuilt": 0, "talk": False} for lid in self.looks}
        for name, c in self.clips.items():
            # A long move's pieces are never on the glass themselves: the move joined from them is (longmove.py).
            if c["status"] != "kept" or c["from"] not in looks or c.get("longPiece"):
                continue
            look = looks[c["from"]]
            look["kept"] += 1
            if name in seq:
                look["placed"] += 1
                look["unbuilt"] += name not in built
                look["talk"] |= c["from"] == c["to"] and "talk" in c.get("moods", [])
        warnings = [f"{lid}: {n['kept']} kept clip{'s' if n['kept'] > 1 else ''}, none on the glass yet"
                    for lid, n in looks.items() if n["kept"] and not n["placed"]]
        outfits = {}
        for o in sorted({outfit_of(lid) for lid in self.looks if outfit_of(lid) and base_of(lid) in ("main", "relaxed", "full", "asleep")}):
            waist = [lid for lid in (f"main@{o}", f"relaxed@{o}") if lid in self.looks]
            extra = [lid for lid in (f"full@{o}", f"asleep@{o}") if lid in self.looks]
            mine = [looks[lid] for lid in waist + extra]
            talk = any(looks[lid]["talk"] for lid in waist)
            unbuilt = sum(n["unbuilt"] for n in mine)
            outfits[o] = {"looks": waist + extra, "talk": talk, "kept": sum(n["kept"] for n in mine),
                          "placed": sum(n["placed"] for n in mine), "unbuilt": unbuilt,
                          "buildMinutes": round(unbuilt * BUILD_MINUTES_PER_CLIP)}
            on = [lid for lid in extra if looks[lid]["placed"]]
            if on and not talk:
                warnings.append(f"{' and '.join(on)} {'are' if len(on) > 1 else 'is'} on the glass, but she can't wear {o} "
                                f"yet: {waist[0] if waist else f'main@{o}'} has no loop she can talk over on the glass "
                                f"(Essentials), so {'they never play' if len(on) > 1 else 'it never plays'}")
        # A place on the glass she can't get to: nothing placed that takes her there (to_campfire), so it
        # never plays. (The `to_` clip starts in her full body, so it's counted there.) Her seats at the
        # campfire circle need no way there: the glass cuts to them.
        into = {self.clips[n]["to"] for n in seq if n in self.clips and self.clips[n]["from"] != self.clips[n]["to"]}
        for lid in self.looks:
            if "@" in lid and self.looks[lid].get("does") and looks[lid]["placed"] and not looks[lid]["talk"]:
                # Clothes she wears only at a place: the glass changes her into them there only with a loop to be in.
                warnings.append(f"{lid} has clips on the glass, but no loop there she can talk over ({base_of(lid)} pack: "
                                f"her loop), so she never changes into it")
            elif "@" not in lid and self.looks[lid].get("does") and looks[lid]["placed"] and lid not in into and lid not in closet.SEATS:
                warnings.append(f"{lid} is on the glass, but nothing takes her there: put to_{lid} on the glass too "
                                f"(A place), or she never goes")
        return {"looks": looks, "outfits": outfits, "warnings": warnings}

    def summary(self):
        counts = {s: 0 for s in STATUSES}
        for c in self.clips.values():
            counts[c["status"]] += 1
        looks = {}
        for name in self.sequence:
            pose = self.clips.get(name, {}).get("from", "main")
            looks[pose] = looks.get(pose, 0) + 1
        return {"id": self.id, "name": self.data.get("name", self.id), "counts": counts,
                "onGlass": len(self.sequence), "looks": looks}


MOVE_NAMES_FILE = PROJECTS / "moves.json"


def move_names():
    """{clip word: {"name": "put your hand on his chest", "about": "..."}}: what a move is called when a
    Choom reads her closet or asks for it, and what it is in a line. A clip's name says little
    ("handyour", "weightshift", "reddress" in a nightgown), and the four of them read their closets by
    those words on Dec 3, 2026. One table for all of them, in the workspace (studio/moves.json), since a
    move made for one sister is rendered for the others under the same word. A name reads after "On
    the glass you ..."; two words with one name (lookup, lookingyou) are one move to her."""
    try:
        table = json.loads(MOVE_NAMES_FILE.read_text())
    except (OSError, ValueError):
        return {}
    return {w: {k: str(v[k]).strip() for k in ("name", "about") if str(v.get(k) or "").strip()}
            for w, v in sorted(table.items()) if isinstance(v, dict)}


def set_move_name(word, name="", about=""):
    """Name a move (or clear its name with both empty), and write every Choom's copy for the glass."""
    table = move_names()
    entry = {k: v.strip() for k, v in (("name", name), ("about", about)) if v and v.strip()}
    if entry:
        table[word] = entry
    else:
        table.pop(word, None)
    part = MOVE_NAMES_FILE.with_suffix(".part")
    part.write_text(json.dumps(table, indent=1, ensure_ascii=False) + "\n")
    os.replace(part, MOVE_NAMES_FILE)
    for cid in Project.ids():
        Project.load(cid).write_closet()


@contextlib.contextmanager
def editing(cid):
    """Load, change and save a project with every other editor kept out meanwhile (the Studio page,
    a render finishing, the command line), so no change is lost and no two clips get one seed."""
    PROJECTS.mkdir(parents=True, exist_ok=True)
    with open(PROJECTS / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        proj = Project.load(cid)
        yield proj
        proj.save()


def settled(cid):
    """Her project as saved once any edit under way has finished. A job queued inside an edit (the page
    joins a long move, or brings a take back, and queues its review before its edit is saved) would
    otherwise read the project from before it: Dec 29 2026, Aloy's porch-steps move was joined and its
    review never found it, so it had no sheet (a black tile in On the glass)."""
    PROJECTS.mkdir(parents=True, exist_ok=True)
    with open(PROJECTS / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH)
        return Project.load(cid)


def all_seeds():
    """Every seed in every project, so a new clip never repeats one (output files are found by seed)."""
    seeds = set()
    for cid in Project.ids():
        for c in Project.load(cid).clips.values():
            if c.get("seed"):
                seeds.add(c["seed"])
            seeds.update(h.get("seed") for h in c.get("history", []) if h.get("seed"))
    return seeds


def next_seeds(count):
    start = max(all_seeds(), default=20000) + 1
    return list(range(start, start + count))
