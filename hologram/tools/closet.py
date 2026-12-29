"""A Choom's closet on the glass: the outfits and moves she can ask for, and how a request finds one.

The Chooms ask the glass for things themselves (the looking-glass skill in the Choom app):
glass_move("a little dance"), glass_wear("my red dress"), glass_closet(). The hologram's server
answers from what is built on the glass (alive.json) and from portraits/<id>/closet.json, which
Glass Studio writes: each outfit's closet words ("dress", "burgundy") and what she wears in it, and
any extra words for a clip. A request is matched loosely, by garment and colour for clothes and by
the name of the move, so "the red dress" finds a burgundy one; something she hasn't got becomes a
wish in portraits/<id>/wishes.json, which the Studio shows on its Plan page.

Shared by server.py (answering) and Glass Studio (default closet words, writing closet.json).
"""
import json
import os
import random
import re
import time
from pathlib import Path

# Garments, by the word the closet uses for them. A request that names a garment only matches an
# outfit with that garment.
GARMENTS = {
    "dress": {"dress", "dresses", "gown", "sundress", "frock"},
    "sweater": {"sweater", "jumper", "knit", "pullover", "cardigan", "turtleneck"},
    "top": {"top", "tank", "camisole", "cami", "halter"},
    "shirt": {"shirt", "blouse", "tee", "flannel"},
    "jacket": {"jacket", "blazer", "bomber", "windbreaker"},
    "coat": {"coat", "parka", "trench", "overcoat"},
    "hoodie": {"hoodie", "hoody", "sweatshirt"},
    "jeans": {"jeans"},
    "pants": {"pants", "trousers", "slacks", "leggings"},
    "skirt": {"skirt"},
    "shorts": {"shorts"},
    "pajamas": {"pajamas", "pajama", "pyjamas", "pjs", "jammies", "nightgown", "nightie", "nightdress", "nightshirt",
                "sleepwear", "nightwear"},
    "lingerie": {"lingerie", "teddy", "negligee", "babydoll", "bodysuit", "chemise"},
    "swimsuit": {"swimsuit", "bikini", "swimwear"},
    "underwear": {"underwear", "underthings", "undies", "undergarments", "underclothes", "bra", "bralette", "briefs",
                  "panties", "knickers"},
    "overalls": {"overalls", "dungarees"},
    "robe": {"robe", "kimono"},
}
# Colours by family, so "red" finds burgundy and "blue" finds denim.
COLORS = {
    "red": {"red", "burgundy", "crimson", "maroon", "wine", "scarlet", "cherry", "ruby"},
    "pink": {"pink", "rose", "blush", "magenta", "fuchsia"},
    "orange": {"orange", "coral", "peach", "rust", "amber"},
    "yellow": {"yellow", "gold", "golden", "mustard"},
    "green": {"green", "olive", "emerald", "sage", "mint"},
    "blue": {"blue", "navy", "denim", "turquoise", "azure", "teal"},
    "purple": {"purple", "violet", "lavender", "lilac", "plum", "mauve"},
    "white": {"white", "cream", "ivory"},
    "black": {"black", "charcoal"},
    "gray": {"gray", "grey", "silver"},
    "brown": {"brown", "tan", "beige", "camel", "khaki"},
}
MATERIALS = {"denim", "knit", "wool", "lace", "leather", "silk", "satin", "velvet", "linen", "cotton", "sequin",
             "sequins", "cable", "flannel"}
MATCH_EXTRA = MATERIALS | {"long", "short", "strappy", "sleeveless"}  # also kept as closet words
GARMENT_OF = {w: g for g, words in GARMENTS.items() for w in words}
COLOR_OF = {w: c for c, words in COLORS.items() for w in words}
USUAL = {"usual", "normal", "regular", "default", "everyday", "original", "own"}
# Words for clothes to wear where she is, not ones she wears only at one of her places (match_outfit).
INDOORS = {"inside", "indoors", "indoor", "here", "home", "room"}
STOP = {"a", "an", "the", "my", "your", "her", "some", "on", "in", "into", "with", "wear", "wearing", "put", "change",
        "outfit", "clothes", "please", "little", "i", "want", "to", "me", "something", "one", "that", "this", "for",
        "do", "of", "and", "again", "now", "bit", "quick", "just", "go", "get", "dressed"}
# An outfit's name says when she wears it (living.js OUTFIT_RULES); the rest is its own name. A chosen…
# outfit is worn only when she asks for it.
WHEN = ("evening", "cold", "cool", "hot", "day", "night", "chosen")
# Asking for something to sleep in finds her night clothes (their name starts with night).
NIGHT_WORDS = {"night", "nighttime", "bed", "bedtime", "sleep", "sleeping"}

# Clip actions a Choom may ask for even though they aren't selfie moves or full-body clips.
MOVE_WORDS = {"dance", "groove", "twirl", "spin", "wave", "kiss", "blowkiss", "wink", "curtsy", "bow", "stretch",
              "stretches", "hairflip", "hop", "jump", "backturn", "runway", "ballet", "celebrate", "taichi",
              "shimmy", "shrug", "clap", "salute", "slowdance", "happydance"}
# Words that also call up a move, besides its own name.
MOVE_KEYWORDS = {
    "twirl": {"spin", "pirouette", "whirl"},
    "spin": {"twirl", "whirl"},
    "dance": {"groove", "boogie", "dancing"},
    "groove": {"dance", "dancing"},
    "slowdance": {"slow", "dance", "sway"},
    "happydance": {"victory", "happy", "dance", "celebrate"},
    "wave": {"hello", "hi", "bye", "goodbye", "waving"},
    "kiss": {"blow", "smooch", "blowkiss"},
    "blowkiss": {"blow", "kiss", "smooch"},
    "curtsy": {"bow", "curtsey"},
    "bow": {"curtsy"},
    "stretch": {"stretches", "stretching"},
    "stretches": {"stretch", "stretching"},
    "hairflip": {"hair", "flip", "toss"},
    "toss": {"hair", "flip", "hairflip"},
    "backturn": {"back", "behind"},
    "turn": {"show"},
    "runway": {"catwalk", "model", "strut"},
    "ballet": {"ballerina", "pirouette"},
    "celebrate": {"cheer", "yay", "hooray", "celebration"},
    "taichi": {"tai", "chi"},
    "hop": {"jump", "bounce"},
    "heart": {"hands", "love"},
}
# Each move as something she does, so the glass's answer reads right: "On the glass you blow a kiss ..."
# (it said "you kiss", "you arms", "you model"). A move not listed keeps its own word.
MOVE_NAMES = {
    "arms": "fold your arms", "backturn": "turn and show your back", "ballet": "do a ballet move",
    "blowkiss": "blow a kiss", "bounce": "bounce on your toes", "clap": "clap your hands", "dance": "dance",
    "groove": "groove to the music", "hair": "play with your hair", "hairflick": "flick your hair",
    "hairflip": "flip your hair", "happydance": "do a victory dance", "heart": "make heart hands",
    "hips": "put your hands on your hips", "hop": "hop", "kiss": "blow a kiss", "lookaround": "look around",
    "lookback": "look back over your shoulder", "model": "strike a model pose", "point": "point",
    "pose": "strike a pose", "runway": "walk the runway", "slowdance": "slow dance", "spin": "spin around",
    "step": "take a step", "stretch": "stretch", "stretches": "stretch", "taichi": "do some tai chi",
    "tilt": "tilt your head", "toss": "toss your hair", "turn": "turn around", "uncross": "uncross your arms",
}
# Words in a place's description that say nothing about it ("... looking up at the viewer").
PLACE_FILLER = {"viewer", "looking", "toward", "towards", "beside", "small", "held", "drawn", "their", "while", "whole"}
# Her seats at the campfire circle (the group stage after dark; clip_roles.SEATS): the room's, not
# moves of hers. A request for the fire with any of these words asks for the whole room around it.
SEATS = ("circle", "circleside")
TOGETHER = {"together", "all", "everyone", "everybody", "us", "we", "sisters", "group", "circle", "gather"}
MOVE_FRESH_S = 180  # a move she asked for plays within three minutes, or not at all


def words(text):
    return [w for w in re.findall(r"[a-z]+", (text or "").lower()) if w not in STOP]


def canon(tokens):
    """Each word, plus the garment and colour family it belongs to."""
    out = set()
    for w in tokens:
        out.add(w)
        if w in NIGHT_WORDS:
            out.add("night")
        if w in GARMENT_OF:
            out.add(GARMENT_OF[w])
        if w in COLOR_OF:
            out.add(COLOR_OF[w])
    return out


def name_words(outfit):
    """evening, dress from "eveningdress"; day, denim from "daydenim"."""
    for when in WHEN:
        if outfit.startswith(when) and outfit != when:
            return [outfit[len(when):]] if when == "chosen" else [when, outfit[len(when):]]  # nobody asks for "chosen"
    return [outfit]


def wearing(subject, main_subject=""):
    """What she wears in a look, from its subject line: "a long burgundy dress with thin straps". A
    look without a "wearing" phrase (Genesis without her motes) is the part of its subject that isn't
    in her main one: "natural skin, a delicate necklace and a dark top with thin straps"."""
    # Up to where the scene starts (", against a plain pure black background", ", glows softly"), not the
    # first comma: "a long, soft ivory cotton nightgown" came back as "a long". A new Choom's subject goes
    # on with ", glowing softly against".
    m = re.search(r"\bwearing (.+?)(?:, (?:glows|glowing|softly|against|in clean|in soft|in a pool|her |standing|holding)|$)", subject or "")
    return m.group(1).strip().rstrip(",. ") if m else changes(subject, main_subject)


def changes(subject, main_subject):
    """The parts of a look's subject line that aren't in her main one: what a look without a
    "wearing" phrase has instead (Genesis without her motes: "natural skin")."""
    if not main_subject:
        return ""
    main = {s.strip() for s in main_subject.split(",")}
    return ", ".join(s.strip() for s in (subject or "").split(",")[1:]
                     if s.strip() not in main and "background" not in s)


# Something she holds in a subject line, and where: "holding a glowing fire agate heart in front of her".
HELD = re.compile(r"^(?:holding|carrying|cradling|clutching|with)\s+(.+?)"
                  r"(?:\s+(?:in front of her|in (?:both )?her hands?|close to her chest|against her chest|beside her))?$")


def same_clothes(subject, main_subject):
    """What a look in her usual clothes, changed some other way, is in her closet. What she holds in her
    main look and not here is named ("your usual clothes, without a glowing fire agate heart"), and
    so is clothing added here. A pose isn't clothes, so it stays out: listing Optic's heart-aside
    look as "leaning slightly forward with her empty hands loosely clasped" told her nothing she
    could wear."""
    def parts(s):
        return [p.strip() for p in (s or "").split(",")[1:] if p.strip() and "background" not in p]
    look, main = parts(subject), parts(main_subject)
    gone = [m.group(1) for p in main if p not in look and (m := HELD.match(p))]
    added = [p for p in look if p not in main and any(w in GARMENT_OF or w in COLOR_OF for w in words(p))]
    return ", ".join(["your usual clothes"] + [f"without {g}" for g in gone] + added)


def usual_clothes(closet, main_subject=""):
    """Her usual clothes as words a request can match (match_outfit's `usual`): closet.json's "usual"
    and what she holds in her main look (Optic's heart), or, when her usual look names no clothes
    (Genesis's motes), her main subject line without the person and the scene. Never her hair or eyes:
    "blue eyes" would have made Eve's usual dress "my blue dress"."""
    parts = [p.strip() for p in (main_subject or "").split(",")[1:]
             if p.strip() and "background" not in p and " light" not in p]
    held = [m.group(1) for p in parts if (m := HELD.match(p))]
    usual = (closet or {}).get("usual") or ", ".join(p for p in parts if not HELD.match(p))
    return ", ".join(t for t in [usual] + held if t)


def default_tags(look_id, subject, main_subject=""):
    """Closet words for a look: its garments, colours and materials, and its name."""
    tokens = words(wearing(subject, main_subject))
    tags = [w for w in tokens if w in GARMENT_OF or w in COLOR_OF or w in MATCH_EXTRA]
    tags += [GARMENT_OF[w] for w in tokens if w in GARMENT_OF] + [COLOR_OF[w] for w in tokens if w in COLOR_OF]
    outfit = look_id.split("@")[1] if "@" in look_id else look_id
    tags += [w for w in name_words(outfit) if w]
    if outfit.startswith("night"):
        tags.append("pajamas")  # "my pajamas" finds them, whatever they are (Eve's are a lace teddy)
    return sorted(set(tags))



# Her clothes in a few words, for a list: "your light denim overalls". (The kitchen screen's too.)
GARMENT_WORDS = r"shirt|t-shirt|tee|top|blouse|sweater|cardigan|jacket|coat|dress|gown|slip|nightgown|nightie|teddy|pajamas|" \
                r"overalls|outfit|set|blanket|wrap|hoodie|fleece|tank top|camisole|sundress|apron|henley|trousers|jeans"


def short_wear(text, usual=""):
    """Her clothes in a few words, from the closet's description: "glowing orange ring headphones and a light
    denim jacket over a mint t-shirt" -> "light denim jacket"; "a long, soft ivory cotton nightgown with long
    sleeves" -> "long soft ivory cotton nightgown". Accessories go (headphones, a necklace), so do what's
    under or with it, and at most six words are kept from the end, where the garment's name is."""
    text = str(text or "").strip()
    if text.lower().startswith("your usual clothes"):
        return short_wear(usual)
    if "wireframe" in text:
        return "glowing wireframe dress"
    text = re.sub(r"^.*?\b(?:headphones|glasses|necklace|earrings|pendant)\s+and\s+", "", text)  # her headphones first
    parts = [p for p in re.split(r"\s+and\s+(?=(?:a|an|the)\s)|,\s+(?=(?:a|an)\s)", text) if p.strip()]
    main = [p for p in parts if not re.search(r"headphones|glasses|necklace|earrings|pendant|bracelet|sandals|boots|hat\b",
                                              re.split(r" with | over ", p)[0], re.I)] or parts
    piece = re.split(r" with | over | under | that | which |;|\. ", main[0] if main else "", maxsplit=1)[0]
    cut = re.search(rf"\b({GARMENT_WORDS}),", piece)  # "work shirt, open at the collar": the garment ends at its comma
    if cut:
        piece = piece[:cut.end() - 1]
    first = re.search(rf"\b({GARMENT_WORDS})\b", piece)  # a long tail after it ("blanket in deep red, rust and ... wrapped
    if first and len(piece[first.end():].split()) > 4:  # around her shoulders") goes; a short one stays
        piece = piece[:first.end()]
    found = re.sub(r"^(a|an|the|her)\s+", "", piece.replace(",", " ").strip(), flags=re.I).split()[-6:]
    while found and found[0].lower() in ("and", "or"):
        found = found[1:]
    return " ".join(found)


def labels(available, usual=""):
    """{outfit: a few words for it} for a list of her clothes ("light denim overalls"), each one's own:
    two that come out the same (her long and her short pajamas) get when she wears them."""
    out = {o: (v.get("name") or short_wear(v.get("wearing") or " ".join(v.get("tags", [])), usual) or o) for o, v in available.items()}
    for o, label in list(out.items()):
        if sum(1 for other in out.values() if other == label) > 1:
            when = [w for w in name_words(o) if w in WHEN or w in ("warm", "cold")] or [o]
            extra = {"nightcold": "for cold nights", "nightwarm": "for warm nights"}.get(o) or f"for {' '.join(when)}"
            out[o] = f"{label} {extra}"
    return out



# ---- What's on the glass ---------------------------------------------------------------------
def load(portraits, cid):
    """(alive.json, closet.json) for a Choom; either may be {}."""
    def read(name):
        try:
            return json.loads((Path(portraits) / cid / name).read_text())
        except (OSError, ValueError):
            return {}
    worn = read("closet.json")
    names = read("moves.json")  # Glass Studio's names for her moves, kept out of the public repo
    return read("alive.json"), ({**worn, "moveNames": names} if names else worn)


def lounge(workspace, cid):
    """Her lounge closet: the stage clothes she sings in (Donny, Dec 9: its own closet, apart from the clothes
    she wears on the glass; an outfit built for both shows up in both). One folder per stage outfit in
    <workspace>/songs/pictures/, its set.json saying whose it is, its name, what it is, the views (start
    pictures) a song is shown from, and the songs sung in it (tools/songs/job.py adds them).
    {key: {name, wearing, views: [words], songs: [song ids], regular: her outfit of the same clothes or None}}"""
    found = {}
    if not workspace:
        return found
    for f in sorted((Path(workspace) / "songs" / "pictures").glob("*/set.json")):
        try:
            st = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if st.get("choom", "genesis") != cid:
            continue
        words = st.get("view_words", {})
        found[f.parent.name] = {
            "name": st.get("name") or f.parent.name, "wearing": st.get("wearing", ""),
            "views": [words.get(v, v) for v in st.get("pictures", {})],
            "songs": sorted({s for used in st.get("used", {}).values() for s in used}),
            "regular": st.get("regular")}
    return found


def catalog_song(workspace, what):
    """A song from her song list (<workspace>/songs/catalog.json) named in what she asked: (id, entry) for the
    longest title in it, or None. So "sing Ashtray Confessions" is told it isn't made yet, rather than the glass
    playing a song she has."""
    try:
        catalog = json.loads((Path(workspace) / "songs" / "catalog.json").read_text())
    except (OSError, ValueError, TypeError):
        return None
    flat = lambda t: " " + re.sub(r"[^a-z0-9]+", " ", t.lower()).strip() + " "  # noqa: E731
    said = flat(what)
    hits = [(len(e["title"]), sid, e) for sid, e in catalog.items() if len(flat(e.get("title", "")).strip()) >= 4 and flat(e["title"]) in said]
    return max(hits, key=lambda h: h[0])[1:] if hits else None


PLAIN = {"black", "white", "dress", "with", "and", "the", "her", "gown", "long", "thin", "small", "wide", "high", "soft",
         "lounge", "stage", "closet", "clothes", "outfit", "song", "sing"}  # every song wish says "your lounge closet clothes"


STAGE_COLORS = {**COLOR_OF, "oxblood": "red", "oatmeal": "brown", "midnight": "blue", "forest": "green"}


def lounge_outfit(workspace, cid, what, title=""):
    """The stage outfit from her lounge closet named in what she asked ("sing Soft As The Night in the slip
    dress"): its key, or None. By its folder name or the telling words of its name (not "black" or "dress").
    A colour she names has to be one of the outfit's own (Dec 12: "a pale grey silk blouse ... and a charcoal
    wool skirt" matched her oxblood silk blouse on "silk" and "blouse", so the song would have been sung in the
    wrong clothes and the new ones never made). Colour words in the song's title don't count ("Blue Smoke")."""
    said = set(re.findall(r"[a-z]+", what.lower()))
    in_title = set(re.findall(r"[a-z]+", title.lower()))
    asked = {STAGE_COLORS[w] for w in said - in_title if w in STAGE_COLORS}
    best = (0, "")
    for key, o in lounge(workspace, cid).items():
        words = {w for w in re.findall(r"[a-z]+", f"{key} {o['name']}".lower()) if len(w) > 3 and w not in PLAIN}
        has = {STAGE_COLORS[w] for w in re.findall(r"[a-z]+", f"{o['name']} {o.get('wearing', '')}".lower())
               if w in STAGE_COLORS}
        if not asked <= has:
            continue
        score = len(words & said) + (2 if key in said else 0)
        best = max(best, (score, key))
    return best[1] if best[0] else None


# The looks every Choom may have (clip_roles.POSES); clothes in any other look are worn only at that place.
FRAMES = ("main", "relaxed", "full", "asleep")


def outfits(alive, closet):
    """The outfits she can wear on the glass: those with a loop she can talk over. {name: {tags, wearing}}
    Not the clothes she wears only at one of her places (place_clothes)."""
    names = sorted({c["from"].split("@")[1] for c in alive.get("clips", [])
                    if "@" in c.get("from", "") and c["from"].split("@")[0] in FRAMES and "talk" in c.get("moods", [])})
    looks = closet.get("looks", {})
    return {o: {"tags": looks.get(o, {}).get("tags") or name_words(o), "wearing": looks.get(o, {}).get("wearing", ""),
                **({"name": looks[o]["name"]} if looks.get(o, {}).get("name") else {})}
            for o in names}


def place_clothes(alive, closet):
    """Clothes she wears only at one of her places (Genesis's long cardigan on her stone patio, Eve's tee
    for her dumbbells and her bike), those with a loop there she can talk over (patio@coolstargaze):
    {name: {tags, wearing, places}}. She changes into them there, and back before she gets up."""
    found = {}
    for c in alive.get("clips", []):
        look = c.get("from", "")
        if "@" in look and look == c.get("to") and "talk" in c.get("moods", []):
            place, o = look.split("@", 1)
            if place not in FRAMES and place not in SEATS and place != "gone" and not o.startswith("sky"):  # a sky is not clothes
                found.setdefault(o, set()).add(place)
    looks = closet.get("placeClothes", {})
    return {o: {"tags": looks.get(o, {}).get("tags") or name_words(o), "wearing": looks.get(o, {}).get("wearing", ""),
                "places": sorted(at)} for o, at in sorted(found.items())}


# A whole-glass place under a sky of its own (porchpost@skysnow), as said to her.
SKY_WORDS = {"skyday": "on a clear day", "skygrey": "on a grey day", "skynight": "at night", "skysnow": "in snow"}


def world_wearing(subject):
    """What she wears in a whole-glass place's picture: the clothes between "wearing" and where the
    picture's light begins (", is lit by a warm lantern ...", ", is in clear, cold winter sunlight").
    wearing() stops at other words and ran on into the porch, or cut her snow clothes at "her scarf"."""
    m = re.search(r"\bwearing (.+?),\s+is (?:lit|in)\b", subject or "")
    return m.group(1).strip() if m else ""


def world_clothes(closet, world):
    """What she wears at a whole-glass place, said to her: its own clothes, then those of any sky where
    they differ (closet.json "worldClothes": {"porch": {"": ..., "skysnow": ...}}). "" for a place that
    isn't one, or whose pictures don't say."""
    worn_at = (closet.get("worldClothes") or {}).get(world) or {}
    base = worn_at.get("")
    if not base:
        return ""
    other = []
    for sky, worn in sorted(worn_at.items()):
        if sky and worn != base:  # the same with something added (a beanie at night) is said as that
            added = worn[:-len(base)].rstrip(", ") if worn.endswith(base) else ""
            other.append(f"{SKY_WORDS.get(sky, sky)} {'also ' + as_you(added) if added else as_you(worn)}")
    return "; ".join([as_you(base)] + other)


def move_word(cid, source):
    """The move a clip makes, from its name: twirl from genesis_fulltwirl.mp4, dance from
    genesis_evening-full_dance.mp4. None for a clip with no move in its name."""
    action = Path(source).stem.removeprefix(f"{cid}_")
    if "-" in action:
        action = action.split("-", 1)[1]
    if action.startswith(("long_", "longpiece_")):  # a long move (studio/longmove.py): its own word, apart from her moves
        return "long" + action.split("_")[1]
    word = action.split("_", 1)[1] if "_" in action else re.sub(r"^(full|pose|relaxed)(?=[a-z])", "", action)
    return re.sub(r"\d+$", "", word) or None


def places(alive, closet):
    """{place: where she is and how}: her places (sitting by her campfire) that the glass can take her
    to, a clip there to get her there (to_campfire) built. From closet.json's "places"."""
    reachable = {c.get("to") for c in alive.get("clips", []) if c.get("moods") == ["go"]}
    # A place that fills the whole glass (Aloy's porch) has no clip that takes her there: she arrives with a
    # cut at one of its spots (closet.json "worlds": {"porch": ["porch", "porchchair", "porchpost"]}), so it's
    # there once one of them has its loop built.
    for world in closet.get("worlds", {}):
        if world_loops(alive, closet, world):
            reachable.add(world)
    return {p: does for p, does in closet.get("places", {}).items() if p in reachable}


def world_loops(alive, closet, world):
    """The loops of a whole-glass place's spots, under its own sky: what the glass is sent when she asks to go."""
    spots = closet.get("worlds", {}).get(world, [])
    return [c["source"] for c in alive.get("clips", []) if c.get("from") == c.get("to") and c.get("from") in spots
            and "talk" in (c.get("moods") or []) and not c.get("bad")]


def moves(cid, alive, closet):
    """{move: [clip sources]}: her selfie moves and full-body clips, clips named for a move she could
    ask for (a dance, a wave, a kiss), any clip the Studio gave words to, and her places (the clip that
    takes her to her campfire, under "campfire")."""
    extra = closet.get("moves", {})
    spots = places(alive, closet)
    out = {}
    for c in alive.get("clips", []):
        src = c.get("source", "")
        word = move_word(cid, src)
        if c.get("moods") == ["windy"]:
            continue  # weather, not a move: it plays on windy days only
        if c.get("moods") == ["change"]:
            continue  # a change of clothes (a full-body one starts in her whole figure): glass_wear plays it
        if "long" in (c.get("moods") or []):
            continue  # a long move: longs()
        if c.get("from", "").split("@")[0] in SEATS:
            continue  # her seat at the campfire circle
        if c.get("moods") == ["go"]:
            if c.get("to") in spots:
                out.setdefault(c["to"], []).append(src)
            continue  # walking on and off the glass is for her turns on it, not to ask for
        askable = "pose" in c.get("moods", []) or c.get("from", "").split("@")[0] == "full" or word in MOVE_WORDS
        for w in ([word] if askable and word else []) + list(extra.get(Path(src).stem, [])):
            out.setdefault(w, []).append(src)
    for world in closet.get("worlds", {}):
        if world in spots and world not in out:
            out[world] = world_loops(alive, closet, world)
    return out


def longs(cid, alive):
    """{word: [clip sources]}: her long moves (Dec 2026, studio/longmove.py), clips named
    <choom>_[<outfit>-]long_<key> under the word long<key>, one source per outfit it's made in. Each runs a
    few minutes from her full body back to it; she's quiet through it and anything said stops it
    (living.js). Their names come from the Studio's names for moves like her other moves."""
    out = {}
    for c in alive.get("clips", []):
        if "long" in (c.get("moods") or []) and not c.get("bad"):
            out.setdefault(move_word(cid, c.get("source", "")), []).append(c["source"])
    return out


def songs(cid, alive):
    """{word: [clip sources]}: the songs she sings on the glass (the lounge shows, Dec 2026), clips named
    <choom>_song_<word>. Each is a whole show: the lounge fades in and she sings the whole song with its
    music, then comes back (living.js). Their names and what they are come from the Studio's names for
    moves (studio/moves.json: justtheecho is "Just The Echo")."""
    out = {}
    for c in alive.get("clips", []):
        if "song" in (c.get("moods") or []) and not c.get("bad"):
            word = move_word(cid, c.get("source", ""))
            if word:
                out.setdefault(word, []).append(c["source"])
    return out


def quiet_moments(cid, alive, taken=()):
    """{word: [clip sources]}: her quiet close-up moments, the small things the glass plays by itself
    between her words (a push of her glasses, a touch of her hair, a daydream, a glance aside). They were
    never in her closet, so she couldn't see them or ask for one: Genesis wished for a push of her
    glasses she had in twelve outfits, and all four said nearly every move they had was for an audience
    (Dec 3, 2026). `taken`: words that are moves of hers already."""
    out = {}
    for c in alive.get("clips", []):
        look, moods = c.get("from", ""), c.get("moods") or []
        if look != c.get("to") or look.split("@")[0] not in ("main", "relaxed") or "idle" not in moods or "pose" in moods:
            continue
        word = move_word(cid, c.get("source", ""))
        # Not her main loop, nor the plain smile each outfit starts with.
        if word and word not in taken and word not in ("base", "idle", "smile", "relaxedsmile") and not re.search(r"talk|listen", word):
            out.setdefault(re.sub(r"^relaxed(?=[a-z])", "", word), []).append(c["source"])
    return out


def move_name(word, spots=None, table=None):
    """A move as something she does. `table`: closet.json's "moveNames" ({word: {name, about}}, kept in
    Glass Studio's moves.json), for the moves written by hand, whose clip names say little ("handyour")."""
    named = ((table or {}).get(word) or {}).get("name")
    if spots and word in spots:  # a place: the Studio's name for going there ("stand at your fence line")
        return named or f"go to your {word}"
    return named or MOVE_NAMES.get(word, word)


def move_about(word, table=None):
    """What a move is, in a line, if the Studio's table says (closet.json "moveNames")."""
    return ((table or {}).get(word) or {}).get("about") or ""


def move_outfits(alive, sources):
    """The clothes a move's clips were rendered in: outfit names, "" for her usual clothes. Every clip is
    its own video made in one set of clothes, so a move exists only where it was rendered."""
    look_of = {c.get("source"): c.get("from", "") for c in alive.get("clips", [])}
    return {look_of[s].split("@", 1)[1] if "@" in look_of[s] else "" for s in sources
            if s in look_of and look_of[s].split("@")[0] in FRAMES}


def by_name(moves, spots=None, table=None):
    """Her moves under the names she sees: {name: {"words": [clip words], "sources": [...], "about"}}.
    Two clip words with one name (kiss and blowkiss, lookup and lookingyou) are one move to her."""
    out = {}
    for word, sources in moves.items():
        entry = out.setdefault(move_name(word, spots, table), {"words": [], "sources": [], "about": ""})
        entry["words"].append(word)
        entry["sources"] += sources
        entry["about"] = entry["about"] or move_about(word, table)
    return out


def as_you(text):
    """A place's description said to her: "her knees drawn up" -> "your knees drawn up"."""
    return re.sub(r"\bshe\b", "you", re.sub(r"\bher\b", "your", text))


def can_sit(alive):
    """Whether she has a seat at the campfire circle on the glass (a loop in one of her seat looks)."""
    return any(c.get("from") in SEATS and c.get("to") == c.get("from") and "talk" in c.get("moods", [])
               for c in alive.get("clips", []))


# ---- Requests ----------------------------------------------------------------------------------
def wants_circle(request):
    """A request for the campfire circle: the fire, and all of them ("let's all sit around the fire")."""
    asked = set(words(request))
    together = bool(asked & TOGETHER) or bool(re.search(r"\blet'?s\b|\blet us\b", (request or "").lower()))
    return together and any("fire" in w for w in asked)


def match_move(request, available, spots=None, table=None):
    """The moves a request asks for: [(word, sources)], best first (ties all kept), or []. spots: her
    places, found by the words of their description too ("sit by the fire" finds her campfire). table:
    the Studio's names for moves ("the glove line" finds gloveline). A move asked for by its whole name,
    or by its clip word, is that move and no other: "the late smile" isn't every move with a smile."""
    said = re.sub(r"[^a-z ]", "", (request or "").lower()).strip()
    squeezed = said.replace(" ", "")
    for word, sources in available.items():
        name = re.sub(r"[^a-z ]", "", move_name(word, spots, table).lower())
        if said and (said in (word, name) or squeezed == word or name in said and len(name.split()) > 1):
            same = [(w, srcs) for w, srcs in available.items() if move_name(w, spots, table) == move_name(word, spots, table)]
            return same
    asked = set(words(request))
    scored = []
    for word, sources in available.items():
        keys = {word} | MOVE_KEYWORDS.get(word, set()) | set(words(move_name(word, spots, table)))
        if spots and word in spots:
            told = {w for w in words(spots[word]) if len(w) > 3 and w not in PLACE_FILLER}
            keys |= told | {"sit" for w in told if w.startswith("sit")} | {"fire" for w in told | {word} if "fire" in w}
        score = len(asked & keys) + (0.5 if word in asked else 0)  # its own name breaks a tie
        if score:
            scored.append((score, word, sources))
    if not scored:
        return []
    best = max(s for s, _, _ in scored)
    return [(w, srcs) for s, w, srcs in scored if s == best]


def match_outfit(request, available, warm=None, usual=""):
    """An outfit for a request: ("usual", None) for her usual clothes, (name, outfit), or None.
    A garment, colour or fabric named must be in the outfit: "a midnight-blue silk slip dress" isn't her
    dark green dress, it's a wish (Eve, 2026-10-14). Other words break ties; a tie between her warm
    and cold night clothes goes by the weather (`warm`: 70°F or more), a tie with her usual clothes goes
    to them, then the outfit with the fewest garments she didn't name ("my tank top"), and any other tie
    is a coin toss.

    `usual` describes her usual clothes (closet.json's "usual" and her main subject line), so they can be
    asked for like any outfit: "my wireframe dress" (Eve) and "my cream blouse" (Aloy) found other outfits
    before, and "my motes" (Genesis) became a wish. "Usual", "normal", "own" alone mean her usual clothes,
    but not beside a garment, colour or fabric: "my own green dress" is her green dress.

    An outfit's own name finds it ("eveningblanket", or the look "main@eveningblanket"), if the name is
    made of two words: "my evening blanket" isn't her "evening" sweater. Clothes she wears only at one of
    her places (`available` entries with "places": her patio blanket) win when she names the place, drop
    out when she says "inside" or "here", and lose a tie with clothes she can wear anywhere. Genesis asked
    for her new evening blanket by its name and it became a wish, then "my evening blanket and nightgown,
    inside" walked her out to the patio for the patio one, whose description has socks "inside fleece-lined
    slippers" (2026-11-21)."""
    said = words(request)
    asked = canon(said)
    joined = {a + b for a, b in zip(said, said[1:])}  # "stargaze blanket" for her eveningstargazeblanket
    garments = asked & set(GARMENTS)
    colors = asked & set(COLORS)
    fabrics = asked & MATERIALS
    if asked & USUAL and not (garments or colors or fabrics):
        return ("usual", None)
    by_name = [n for n in available if n in asked | joined and name_words(n) != [n]]
    if len(by_name) == 1:
        return (by_name[0], available[by_name[0]])
    candidates = dict(available, **({"usual": {"tags": [], "wearing": usual}} if usual.strip() else {}))
    at_named = lambda o: any(p in asked or p.rstrip("s") in asked for p in o.get("places", []))  # noqa: E731
    scored, others = [], {}
    for name, o in candidates.items():
        if o.get("places") and asked & INDOORS and not at_named(o):
            continue
        has = canon(words(" ".join(o["tags"]) + " " + o.get("wearing", "") + " " + " ".join(name_words(name))))
        if any(named and not named & has for named in (garments, colors, fabrics)):
            continue
        score = 10 * len(garments & has) + 3 * len(colors & has) + 2 * len((asked - garments - colors | joined) & has)
        if score:
            scored.append((score + (5 if at_named(o) else 0), name))
            others[name] = len((has & set(GARMENTS)) - garments)  # garments she didn't name
    if not scored:
        return None
    best = max(s for s, _ in scored)
    tied = [n for s, n in scored if s == best]
    if "usual" in tied:  # "my mint tee": her usual tee, not the tee under her cold-day jacket
        return ("usual", None)
    # Clothes for the place she named, else the ones she can wear anywhere (her blanket inside, not the
    # patio one, for "my evening blanket").
    tied = ([n for n in tied if at_named(candidates[n])] or [n for n in tied if not candidates[n].get("places")]
            or tied)
    if warm is not None:  # night clothes for the other weather drop out (not her cold-day clothes: Eve's flannel)
        tied = [n for n in tied if not n.startswith("night") or ("warm" if warm else "cold") in n] or tied
    if garments:  # "my tank top": the outfit that's just one, not the flannel or the overalls over one (Eve's)
        tied = [n for n in tied if others[n] == min(others[m] for m in tied)]
    name = random.choice(tied)
    return (name, available[name])


def read_wishes(f):
    """The wishes in a wishes.json, read so that a half-written file (the Studio letting one go at that
    moment) is read again rather than taken for none. A file that stays unreadable is kept beside it as
    wishes.json.unreadable-<time> instead of being written over."""
    for attempt in range(5):
        try:
            return json.loads(f.read_text())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            time.sleep(0.1)
    try:
        f.replace(f.with_name(f"{f.name}.unreadable-{time.strftime('%Y%m%d-%H%M%S')}"))
    except OSError:
        pass
    return []


def add_wish(portraits, cid, kind, what, **extra):
    """Note something she asked for and hasn't got, for the Studio's Plan page. Written whole (a temp file
    swapped in), so nobody reading it sees half a file."""
    f = Path(portraits) / cid / "wishes.json"
    wishes = read_wishes(f)
    same = next((w for w in wishes if w["kind"] == kind and w["what"].lower() == what.lower()), None)
    if same:
        same["times"] = same.get("times", 1) + 1
        same["last"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    else:
        wishes.append({"kind": kind, "what": what, "times": 1, "first": time.strftime("%Y-%m-%dT%H:%M:%S"),
                       "last": time.strftime("%Y-%m-%dT%H:%M:%S"), **extra})
    tmp = f.with_name(f".{f.name}.{os.getpid()}.part")
    tmp.write_text(json.dumps(wishes, indent=1))
    tmp.replace(f)
