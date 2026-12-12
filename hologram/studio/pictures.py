"""New looks from Flux.2 Klein picture edits (Wan2GP's flux2_klein_9b): her clean picture in, a
few versions of her in new clothes (or with something changed) out, one of which becomes the look.

An outfit's name says when she wears it, which is how the glass chooses (OUTFIT_RULES in
living.js): cold... under 45°F, hot... over 85°F, evening... from 6 to 11 pm, day... taking turns
with her usual clothes, a different one each day, night... from 10 pm until she wakes (she falls
asleep in it if it has its own asleep look and sleep clips).
"""
import json
import os
import re
import shutil
import struct
import subprocess
import time
import zlib
from pathlib import Path

from config import CFG, PICTURES, WAN2GP, WAN2GP_PYTHON
from project import base_of, outfit_of

DRAFTS = PICTURES / "drafts"
WHEN = {"cold": "cold days (under 45°F)", "cool": "cool days and nights (under 60°F)", "hot": "hot days (over 85°F)",
        "evening": "evenings, 6 to 11 pm",
        "day": "daytime, taking turns with her usual clothes",
        "night": "nights, from 10 pm until she wakes (she sleeps in it)",
        "chosen": "only when she chooses it herself (glass_wear); she sleeps in it if it has an asleep look"}
BACKGROUND = "the lighting, the framing, and the pure black background"
CLEAN_PROMPT = ("Clean up this picture of her: the same young woman with exactly the same face, hair, expression "
                "and clothes, facing the viewer, framed from the waist up with a little black space above her head, "
                "softly lit and glowing gently, on a plain pure black background. Remove everything around her.")


def outfit_prompt(wearing, keep):
    """Klein's instruction for new clothes, in the form that kept the Chooms themselves unchanged."""
    return (f"Change her clothes: she now wears {wearing.strip().rstrip('.')}. Keep everything else exactly the "
            f"same: {keep.strip().rstrip(',. ') or 'her face, expression, hair and pose'}, {BACKGROUND}.")


def with_clothes(keep):
    """What a full body or asleep picture keeps: what keeps her herself (the look's kleinKeep: Genesis's
    glasses and motes) and the clothes, which are the point of an outfit's full body."""
    keep = keep.strip().rstrip(",. ")
    if "clothes" in keep or not keep:
        return keep or "her face, hair and clothes"
    return f"{re.sub(r',\s+and\s+(?=[^,]*$)', ', ', keep)}, and her clothes"  # one list "and", before the clothes


# A clause about her arms, hands or pose in a keep line: "her arms crossed in front of her".
POSE = re.compile(r"\b(arms?|hands?|fingers?|pose|posture|crossed|clasped|raised|at her sides?)\b", re.I)
# Something she holds: "the glowing fire agate heart she holds in front of her with both hands".
HELD = re.compile(r"^(.+?)\s+(?:that\s+)?she\s+(?:holds|is holding|carries)\b", re.I)


def full_keep(keep):
    """A keep line for a full body, which stands relaxed: her pose stays out (Eve's crossed arms would
    fight "standing relaxed" in every full body), and what she holds stays without how she holds it
    (Optic's heart). Clauses are split at commas; "and" inside one ("her skin and body made of motes")
    stays whole."""
    parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?", keep.strip().rstrip(",. ")) if p.strip()]
    out = []
    for p in parts:
        held = HELD.match(p)
        if held:
            out.append(held.group(1))
        elif not POSE.search(p):
            out.append(p)
    return ", ".join(out)  # with_clothes adds ", and her clothes"


def full_prompt(keep, wearing=""):
    """Klein's instruction for a full-body picture from her main one."""
    clothes = f" She wears {wearing.strip().rstrip('.')}." if wearing.strip() else ""
    return ("Show her from head to toe, standing relaxed and facing the viewer, her whole figure in frame with a little "
            f"black space above her head and below her feet. Keep {with_clothes(full_keep(keep))} "
            f"exactly as in the picture, with the same light on the same pure black background.{clothes}")


def fade_edges(path, side=0.12, bottom=0.07, top=0.03):
    """A setting's picture (a stone patio under the stars) with its edges faded smoothly into black: on the
    glass a lit edge of the frame shows as a hard line, and Klein, asked to fade them, still let the paving
    run off the bottom (Genesis's patio, 2026-11-09). Every clip starts and ends on this picture, so its
    clips keep the soft edge. The bottom fade is narrow, so her feet keep their light (a 14% fade dimmed
    Genesis's sandals by half)."""
    ramp = lambda d, f: f"clip({d}/(W*{f}),0,1)" if "X" in d else f"clip({d}/(H*{f}),0,1)"
    def expr(c):
        return (f"st(0,{ramp('min(X,W-1-X)', side)});st(1,{ramp('(H-1-Y)', bottom)});st(2,{ramp('Y', top)});"
                f"st(3,ld(0)*ld(0)*(3-2*ld(0))*ld(1)*ld(1)*(3-2*ld(1))*ld(2)*ld(2)*(3-2*ld(2)));{c}(X,Y)*ld(3)")
    tmp = Path(path).with_name(Path(path).stem + ".fading.png")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-vf", f"format=rgb24,geq=r='{expr('r')}':g='{expr('g')}':b='{expr('b')}'",
                    str(tmp)], check=True)
    os.replace(tmp, path)


SCENE_SETTING = ("Warm light falls softly on her and fades smoothly into pure black all around, so that only black "
                 "touches the edges of the picture.")


def place_prompt(does, keep, scene=False, frame="", setting=""):
    """Klein's instruction for one of her places, from her full body: where she is and how ("sitting
    on the ground beside a small campfire, her knees drawn up and her hands held toward the flames").
    A scene has a setting around her (a stone patio under the stars) that fades into black before the
    edges of the picture: on the glass a lit edge is a hard line. frame and setting come from a
    ready-made activity (activities.json)."""
    frame = (frame or "her whole figure in frame").rstrip(". ")
    if scene:
        return (f"Show her {does.strip().rstrip('.')}, {frame}. {(setting or SCENE_SETTING).strip()} "
                f"Keep {with_clothes(full_keep(keep))} exactly as in the picture.")
    return (f"Show her {does.strip().rstrip('.')}, {frame} with a little black space around her. "
            f"Keep {with_clothes(full_keep(keep))} exactly as in the picture, with the same light on the same pure "
            "black background.")


def place_outfit_prompt(wearing, keep, does="", scene=False):
    """Klein's instruction for clothes she wears only at one of her places (Genesis's long cardigan on her
    stone patio), from the place's picture: only her clothes change, and her pose if `does` gives a new one
    (a blanket held closed at her chest with both hands); the place, its setting and its light stay, so
    a change of clothes there can start and end on the two pictures."""
    keep = re.sub(r",\s+and\s+(?=[^,]*$)", ", ", keep.strip().rstrip(",. ")) or "her face, expression and hair"
    pose = f" She is {does.strip().rstrip('.')}." if does.strip() else ""
    kept = [keep] + ([] if pose else ["her pose"]) + ["anything she holds"]
    kept += ["the setting around her and its light", "the black all around it"] if scene else ["the lighting", "the pure black background"]
    return (f"Change her clothes: she now wears {wearing.strip().rstrip('.')}.{pose} Keep everything else exactly the "
            f"same: {', '.join(kept)}, and the framing.")


def asleep_prompt(keep):
    """Klein's instruction for her asleep, for the sleep clips."""
    return ("She has dozed off peacefully: her eyes are gently closed, her face is soft and relaxed, and her head tips "
            f"slightly down and to one side. Keep everything else exactly the same: {with_clothes(keep)}, {BACKGROUND}.")


# What a look's Klein prompt told Klein to keep (outfit or asleep form, then full body).
KEPT = (re.compile(r"Keep everything else exactly the same: (.+?), the lighting, the framing"),
        re.compile(r"Keep (.+?) exactly as in the picture"))


def kept_in(prompt):
    """The keep list a Klein prompt used, or "" for none or the stock one."""
    for pattern in KEPT:
        m = pattern.search(prompt or "")
        if m and m.group(1).strip() not in ("her face, expression, hair and pose", "her face, hair and clothes"):
            return m.group(1).strip()
    return ""


KINDS = {"outfit": "an outfit", "full": "full body", "asleep": "asleep", "place": "a place",
         "placeoutfit": "clothes for one of her places", "redo": "a new picture for a look she has"}
# Names a place can't have: the poses every Choom may have (clip_roles.POSES), and the words her clip
# names are made of, which would read as something else (idle_, to_, walkoff).
NOT_PLACES = {"main", "relaxed", "full", "asleep", "gone", "idle", "listen", "talk", "pose", "oops", "windy", "to",
              "from", "walkoff", "walkon", "vanish", "appear", "change", "base", "plain", "noheart"}


def gone(proj):
    """The empty glass she walks off into and on from: a pure black picture the size of her full body's
    (or main) picture, no Klein needed. Returns the look."""
    like = PICTURES / (proj.looks.get("full", {}).get("picture") or proj.looks["main"]["picture"])
    head = like.read_bytes()[:24]
    if head[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"{like.name} isn't a PNG")
    w, h = struct.unpack(">II", head[16:24])
    chunk = lambda kind, data: (struct.pack(">I", len(data)) + kind + data
                                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    row = b"\x00" + bytes(w * 3)  # filter byte, then black RGB
    target = PICTURES / f"{proj.id}_gone.png"
    target.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                       + chunk(b"IDAT", zlib.compress(row * h, 9)) + chunk(b"IEND", b""))
    proj.looks["gone"] = {"picture": target.name, "subject": "", "ending": ""}
    return proj.looks["gone"]
# Klein's instruction for a new picture of a look she has, when it's the colour that's wrong.
TRUE_COLOR_PROMPT = ("Make this picture look natural and true to life: clean neutral white light with accurate, realistic "
                     "skin tones and colours and no colour cast. Keep everything else exactly the same: her face, "
                     "expression, hair, clothes and pose, the framing, and the pure black background.")


def worn_in(subject):
    """The clothes her subject line names ("an open red plaid flannel shirt over a white ribbed tank
    top"), for a look made before "She wears" was kept; "" if it names none."""
    m = re.search(r"wearing (.+?)(, (?:glows|glowing|softly|against|her|in |standing|holding))", subject or "")
    return m.group(1) if m else ""


# Something she holds in her subject line: ", holding a glowing fire agate heart in front of her".
HOLDING = re.compile(r"(?:,\s*|\s+and\s+)holding\s+([^,]+)")
# Her arms in a Klein prompt that took what she held away: "her arms hang relaxed at her sides".
ARMS = re.compile(r"\bher arms\s+(?:(?:hang|hanging|are|rest|resting|now)\s+)*(?:(?:relaxed|loosely)\s+)?"
                  r"(at her sides|crossed(?:\s+(?:in front of her|over her chest|under her chest))?)", re.I)
EMPTY_HANDS = re.compile(r"\b(?:hands are empty|empty hands|empty-handed|holds nothing|holding nothing)\b", re.I)


# Where a thing's own words end: "a glowing fire agate heart | in front of her".
PREPOSITION = r"\s+(?:in front of|in|on|with|at|against|to|close to|over|under|up|around|from|by|resting|tucked)\s"
# What she has on that isn't her clothes, and so stays when her clothes change if her keep line names it.
ACCESSORY = re.compile(r"\b(headphones|headset|earbuds|earphones|glasses|spectacles|sunglasses|goggles|visor|earrings?|"
                       r"necklace|pendant|locket|choker|bracelets?|bangles?|wristwatch|rings?|piercings?|tattoos?|"
                       r"implants?|hair ?clips?|hairpins?|barrettes?|headband|tiara|circlet|ribbon)\b", re.I)


def clothes_of(look):
    """The clothes of a look, without what she has on that isn't clothes (Optic's headphones are in the
    same "wearing ..." as her tank top): its "She wears", else read from its subject line."""
    if (look.get("wearing") or "").strip():
        return look["wearing"].strip().rstrip(".")
    items = [i.strip() for i in re.split(r",\s*(?:and\s+)?|\s+and\s+", worn_in(look.get("subject"))) if i.strip()]
    clothes = [i for i in items if not ACCESSORY.search(re.split(PREPOSITION, i + " ", 1)[0])]
    return ", ".join(clothes[:-1]) + (" and " if len(clothes) > 1 else "") + clothes[-1] if clothes else ""


def other_pose(proj, look_id, base):
    """Is a new picture for look_id, started from the look `base`, that look's clothes in another look's
    pose? Both waist-up, and not the same look (Dec 12: Optic's main@hot, bent over her heart, started
    again from main@daytshirt, upright with her arms at her sides)."""
    waist = ("main", "relaxed")
    return bool(base and base != look_id and base_of(base) in waist and base_of(look_id) in waist
                and base in proj.looks and look_id in proj.looks and clothes_of(proj.looks[look_id]))


def redo_prompt(proj, look_id, base):
    """Klein's instruction for a new picture of a look she has. From its own picture: the colour put
    right. From another waist-up look's picture: that picture with her clothes changed into this look's,
    so she stands as she does there; a "keep her clothes" prompt gave him the other look's clothes back."""
    if other_pose(proj, look_id, base):
        return outfit_prompt(clothes_of(proj.looks[look_id]), proj.looks[base].get("kleinKeep", ""))
    return TRUE_COLOR_PROMPT


def noun_of(thing):
    """The word a thing is ("a glowing fire agate heart in front of her" -> "heart")."""
    thing = re.split(PREPOSITION, thing.strip() + " ", 1)[0]
    words = re.findall(r"[\w-]+", thing)
    return words[-1].lower() if words else ""


def taken_out(thing, prompt):
    """Did the Klein prompt take this thing out of the picture ("Take the glowing heart out ...")?"""
    noun = noun_of(thing)
    if len(noun) < 3 or not prompt:
        return False
    n = re.escape(noun[:-1] if noun.endswith("s") and not noun.endswith("ss") else noun) + r"(?:e?s)?"
    return bool(re.search(rf"\b(?:take|takes|taking|took|remove|removes|removing|removed|without|no longer)\b[^.:;]*?\b{n}\b", prompt, re.I)
                or re.search(rf"\b{n}\b[^.:;]*?\b(?:out of the picture|is gone|are gone|removed)\b", prompt, re.I))


def let_go(subject, prompt):
    """Her subject line without what the Klein prompt took out of her hands, and with her arms as it
    says instead (Dec 10: Optic's band tee kept "holding a glowing fire agate heart" in its subject
    though the picture had none, and her clips would have brought the heart back)."""
    arms = ARMS.search(prompt or "")
    pose = f"her arms {'relaxed ' if 'sides' in arms.group(1) else ''}{arms.group(1)}" if arms else ""

    def drop(m):
        if not (taken_out(m.group(1), prompt) or EMPTY_HANDS.search(prompt or "")):
            return m.group(0)
        return f", {pose}" if pose and "arms" not in subject else ""
    return HOLDING.sub(drop, subject)


def subject_for(look, wearing, prompt=""):
    """Her subject line in the new clothes: from the look's wardrobe template ("... wearing {wearing},
    glows softly against ..."), or by swapping the clothes in her subject line. What the Klein prompt
    kept of what she had on stays (Optic's headphones: they were in the same "wearing ..." as her
    t-shirt and went with it), and what it took out of the picture goes (let_go)."""
    wearing = (wearing or "").strip().rstrip(".")
    subject = look.get("subject", "")
    if not wearing:
        pass
    elif look.get("wardrobe"):
        subject = look["wardrobe"].replace("{wearing}", wearing)
    elif (was := (look.get("wearing") or "").strip().rstrip(".")) and was in subject:
        subject = subject.replace(was, wearing, 1)  # its own clothes, word for word: the rest stays as it is
    elif m := re.search(r"wearing (.+?)(, (?:glows|glowing|softly|against|her|in |standing|holding))", subject):
        keep, said = (kept_in(prompt) or look.get("kleinKeep") or "").lower(), (subject[:m.start()] + wearing).lower()
        stays = []
        for item in (i.strip() for i in re.split(r",\s*(?:and\s+)?|\s+and\s+", m.group(1))):
            what = [w.lower() for w in ACCESSORY.findall(re.split(PREPOSITION, item + " ", 1)[0])]
            if what and re.search(rf"\b{what[-1]}", keep) and not re.search(rf"\b{what[-1]}", said) and not taken_out(item, prompt):
                stays.append(item)
        clothes = f"{', '.join(stays)} and {wearing}" if stays else wearing
        subject = subject[:m.start(1)] + clothes + subject[m.end(1):]
    else:
        subject = re.sub(r",? against a", f", wearing {wearing}, against a", subject, count=1)
    return let_go(subject, prompt)


def run(choom, look_id, source, prompt, count=3, seed=31, log=print, refs=()):
    """Render `count` versions with Klein from the picture `source` (in clean/); returns their file
    names, saved in clean/drafts/ as <choom>_<look>_<n>.png. `refs` are more pictures in clean/ for
    Klein to take things from (a dress, shoes, a close-up of her face): picture 2, 3, ... in the
    instruction. The first stays the main subject, so her framing, pose and light are kept."""
    proc, out = start_klein(choom, look_id, source, prompt, count, seed, refs)
    return finish_klein(choom, look_id, out, proc.wait(), log)


def start_klein(choom, look_id, source, prompt, count=3, seed=31, refs=()):
    """Start Klein in its own session (the Studio can be restarted meanwhile and pick it up again).
    Returns (process, its output folder)."""
    settings_file = WAN2GP / "settings" / "flux2_klein_9b_settings.json"
    settings = json.loads(settings_file.read_text()) if settings_file.exists() else {}
    settings.update({"model_type": CFG["picture_model"], "prompt": prompt, "video_prompt_type": "KI",
                     "image_refs": [str(PICTURES / source)] + [str(PICTURES / r) for r in refs],
                     "resolution": "1440x1920", "num_inference_steps": 4,
                     "seed": int(seed), "repeat_generation": int(count), "image_mode": 1})
    slug = look_id.replace("@", "_")
    out = DRAFTS / f"run_{choom}_{slug}_{time.strftime('%Y%m%d-%H%M%S')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "settings.json").write_text(json.dumps(settings, indent=1))
    with open(out / "wan2gp.log", "w") as wlog:
        proc = subprocess.Popen([str(WAN2GP_PYTHON), "wgp.py", "--process", str(out / "settings.json"),
                                 "--output-dir", str(out)], cwd=WAN2GP, stdout=wlog, stderr=subprocess.STDOUT,
                                start_new_session=True)
    return proc, out


def finish_klein(choom, look_id, out, code, log=print):
    """Klein's versions from its output folder, moved into clean/drafts/; returns their names."""
    slug = look_id.replace("@", "_")
    out = Path(out)
    made = sorted(out.glob("2*.png"), key=os.path.getmtime)
    if code or not made:
        raise RuntimeError(f"Klein made no pictures (exit {code}; see {out / 'wan2gp.log'})")
    names = []
    n = 1
    for f in made:
        while (DRAFTS / f"{choom}_{slug}_{n}.png").exists():
            n += 1
        target = DRAFTS / f"{choom}_{slug}_{n}.png"
        shutil.move(str(f), target)
        names.append(f"drafts/{target.name}")
    log(f"{len(names)} pictures for {choom} {look_id}")
    return names


def new_file(proj, look_id):
    """A free file name in clean/ for a look's picture: <choom>_<outfit>_<n>.png for an outfit,
    <choom>_full_dayspandex_<n>.png for an outfit's full body or asleep look."""
    kind, outfit = base_of(look_id), outfit_of(look_id)
    slug = outfit if outfit and kind in ("main", "relaxed") else look_id.replace("@", "_")
    n = 1
    while (PICTURES / f"{proj.id}_{slug}_{n}.png").exists():
        n += 1
    return PICTURES / f"{proj.id}_{slug}_{n}.png"


def adopt(proj, look_id, draft, wearing=None, prompt=None, base_look=None, replace=False, scene=False, activity=None,
          does=None):
    """Make a draft picture a look: copied into clean/ as <choom>_<outfit>_1.png, with its subject line
    in the new clothes and the base look's keep line and ending. base_look is the look the picture
    started from (an outfit can start from another outfit, Genesis's night look from her plain one);
    a full body or asleep look started from an outfit is that outfit's own (full@dayspandex,
    asleep@night). replace: a new picture for a look she has; the rest of the look stays (its clips
    are planned again from it, plan.repicture)."""
    if replace:
        target = new_file(proj, look_id)
        shutil.copy2(PICTURES / draft, target)
        look = proj.looks[look_id]
        look["picture"] = target.name
        if prompt:
            look["klein"] = prompt
        if other_pose(proj, look_id, base_look) and wearing:
            # Her clothes in another look's pose: the picture now has that look's arms and what it holds or
            # doesn't, so the subject line is that look's with these clothes (its clips are planned again
            # from it), and Klein keeps for it what he kept here.
            base = proj.looks[base_look]
            look["subject"] = subject_for(base, wearing, prompt)
            if kept_in(prompt) or base.get("kleinKeep"):
                look["kleinKeep"] = kept_in(prompt) or base["kleinKeep"]
        proj.data.get("drafts", {}).pop(look_id, None)
        return look
    if look_id in proj.looks and not proj.looks[look_id].get("picture"):
        # A look waiting for its picture (a new Choom's main): just give it the chosen one.
        target = PICTURES / f"{proj.id}_{look_id}_1.png"
        shutil.copy2(PICTURES / draft, target)
        proj.looks[look_id]["picture"] = target.name
        if prompt:
            proj.looks[look_id]["klein"] = prompt
        proj.data.get("drafts", {}).pop(look_id, None)
        return proj.looks[look_id]
    kind, outfit = base_of(look_id), outfit_of(look_id)
    target = new_file(proj, look_id)
    shutil.copy2(PICTURES / draft, target)
    if outfit and kind not in ("main", "relaxed", "full", "asleep"):
        # Clothes she wears only at one of her places (patio@coolstargaze): the place's look with the new
        # clothes in its subject line, and her new pose there if one was given (`does`: the blanket held
        # closed at her chest). Its setting, the idea it came from and its ending come with it, so its
        # clips are planned like the place's; the glass changes her into it there (living.js placeWear).
        place = proj.looks[kind]
        if place.get("scene"):
            fade_edges(target)
        was = (place.get("does") or "").strip().rstrip(".")
        now = (does or "").strip().rstrip(".") or was
        subject = subject_for(place, wearing, prompt)
        if now != was:
            subject = subject.replace(was, now) if was and was in subject else f"{subject.rstrip('. ')}, {now}"
        proj.looks[look_id] = {
            "picture": target.name,
            "subject": subject.rstrip(". "),
            "does": now,
            "wearing": (wearing or "").strip().rstrip("."),
            "ending": place.get("ending", "She stays in the same place and pose and ends exactly as she began."),
            **{k: place[k] for k in ("keep", "kleinKeep", "scene", "activity") if place.get(k)},
            **({"klein": prompt} if prompt else {}),
        }
    elif kind not in ("main", "relaxed", "full", "asleep"):
        # A place: the description of the full body it was made from, sitting by her campfire instead of
        # standing. She gets there from that full body (to_campfire): her usual one, or an outfit's (Eve's
        # dumbbells from her spandex: the glass puts the outfit on first). A scene (a stone patio under the
        # stars) has a setting around her that fades into black, so its subject doesn't say black background.
        if scene:
            fade_edges(target)
        start = base_look if base_look and base_of(base_look) == "full" and base_look in proj.looks else "full"
        full = proj.looks.get(start, {})
        subject = re.sub(r",?\s*standing[^,]*with her whole body in view", "", full.get("subject") or proj.looks["main"]["subject"])  # Aloy's "standing relaxed with ..."
        # Her pose there is the place's own: Eve's "arms crossed" (from her full body's lines) fought her
        # holding a dumbbell in each hand, so clauses about her arms and hands stay out (as in full_keep).
        subject = ", ".join(c for c in re.split(r",\s*", subject)
                            if not (POSE.search(c) and not re.match(r"\s*(wearing|against|in a pool)\b", c)))
        if scene:
            subject = re.sub(r"against a plain pure black background", "in a pool of soft warm light that fades into pure black all around", subject)
        proj.looks[look_id] = {
            "picture": target.name,
            "subject": f"{subject.rstrip('. ')}, {wearing.strip().rstrip('.')}",
            "does": wearing.strip().rstrip("."),
            "from": start,
            "ending": "She stays in the same place and pose and ends exactly as she began.",
            **({"keep": full["keep"]} if full.get("keep") else {}),
            **({"klein": prompt} if prompt else {}),
            **({"scene": True} if scene else {}),
            **({"activity": activity} if activity else {}),
        }
    elif kind in ("full", "asleep"):
        base = proj.looks.get(base_look or f"main@{outfit}", {}) if outfit else proj.looks.get("main", {})
        # An outfit made on one of her full bodies (Klein changed the clothes on her whole figure): its
        # subject already stands with her whole body in view, and what she wears is head to toe.
        on_full = kind == "full" and base_of(base_look or "") == "full"
        # An outfit's full body: what's said of her legs and feet joins the outfit's own clothes (read
        # from its subject line if it has no "She wears": Eve's flannel full body lost the flannel).
        top = base.get("wearing") or (worn_in(base.get("subject")) if not on_full else "")
        if outfit and kind == "full" and wearing and top and top.lower() not in wearing.lower():
            wearing = f"{top}, {wearing.strip().rstrip('.')}"
        subject = subject_for(base, wearing, prompt).rstrip(". ")
        if kind == "full" and not on_full and re.search(r",\s*(?:her )?arms crossed(?: in front of her)?", subject):
            # A full body stands relaxed (pictures.full_keep); her waist-up pose stays out of its line.
            subject = re.sub(r",\s*(?:her )?arms crossed(?: in front of her)?", "", subject).replace(
                ", against a plain pure black background", ", against a plain pure black background, her arms relaxed at her sides", 1)
        proj.looks[look_id] = {
            "picture": target.name,
            "subject": subject + (", standing with her whole body in view" if kind == "full" and not on_full else ""),
            "ending": ("She stays in the same place and ends exactly as she began, facing the viewer, her whole body in view."
                       if kind == "full" else "She stays in the same place and pose and ends exactly as she began."),
            **({"keep": base["keep"]} if base.get("keep") else {}),
            **({"klein": prompt} if prompt else {}),
        }
    else:
        base = proj.looks.get(base_look or base_of(look_id), {})
        # What keeps her herself goes with her into the outfit, so a full body or another outfit made
        # from it later keeps the same: without it, a full body of Genesis's burgundy dress was told
        # to keep only "her face, expression, hair and pose", and her glasses and motes could go.
        # The keep line of the prompt Klein ran first: he may have edited it (Dec 10: an outfit made without
        # something the base look's line kept, what she holds, would have inherited that line anyway).
        klein_keep = kept_in(prompt) or base.get("kleinKeep")
        proj.looks[look_id] = {
            "picture": target.name,
            "subject": subject_for(base, wearing, prompt),
            "ending": base.get("ending", ""),
            **({"keep": base["keep"]} if base.get("keep") else {}),
            **({"kleinKeep": klein_keep} if klein_keep else {}),
            **({"wearing": wearing} if wearing else {}),
            **({"klein": prompt} if prompt else {}),
        }
    proj.data.get("drafts", {}).pop(look_id, None)
    return proj.looks[look_id]
