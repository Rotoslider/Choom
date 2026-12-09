"""The words that drove Genesis's body in "Just The Echo" (Dec 8-9, 2026): the opening of every line (BASE for her
singing, SAX for the saxophone stretches), the tail (TAIL: candles and haze), and one line per 3.2-second window
for the opening (LINES_A, test I) and the ending (LINES_B, SAX_B, test J). build_song.py adds the middle.
What these taught is in README.md (both hands named in every line, hips sway in every line, eyes closed only on
long held notes)."""

BASE = ("A seasoned blues singer with long wavy blonde hair and round glasses, wearing a midnight blue velvet off-the-shoulder gown "
        "with long sleeves, sings a slow blues song into a vintage chrome stand microphone on a small stage in a dim, smoky lounge. "
        "She is relaxed and completely at ease, her whole body moving with the music: her hips sway slowly from side to side with the beat "
        "and her shoulders roll and dip loosely. ")
SAX = ("A seasoned blues singer with long wavy blonde hair and round glasses, wearing a midnight blue velvet off-the-shoulder gown "
       "with long sleeves, stands at a vintage chrome stand microphone on a small stage in a dim, smoky lounge while a saxophone plays. "
       "Her lips are closed in a soft, contented smile. ")
TAIL = (" Candles flicker softly on the tables behind her and haze drifts through the warm amber spotlight. "
        "Steady framing, the camera does not move.")

LINES_A = [
    "The band plays the opening bars. Her hips sway slowly to the music, her left hand rests lightly on the stand and her right hand hangs loose at her side, her eyes looking out over the room, her lips closed.",
    "Still waiting for her cue, she lets go of the stand and both arms hang loose at her sides; she shifts her weight onto her other hip and rolls her shoulders slowly with the beat, her lips closed.",
    "Her hips still swaying, she takes the stand again in her left hand and leans in toward the microphone, her right hand loose at her side, ready to sing.",
    "Her hips sway slowly and her head tilts with the melody as she sings softly close into the microphone, her eyes half open, her left hand loose on the stand, her right hand at her side.",
    "She closes her eyes, deep in the song, as she holds the long note, her shoulders dipping slowly and her hips rocking from side to side, the fingers of her left hand loosening and sliding a little down the stand, her right hand drifting with the music.",
    "In the pause she opens her eyes and lets go of the stand, leaning back from the microphone, both arms loose at her sides, shifting her weight onto her other hip and rolling her shoulders with the band.",
    "Her body swaying with the music, she takes the stand again in her left hand and leans back in to sing, her right hand rising slowly in front of her.",
    "Her hips sway and her head tilts slowly to one side as she sings, her eyes looking out over the room, her left hand loose on the stand and her right hand drifting down to her side.",
    "Her weight shifts from hip to hip as she sings, her left hand sliding slowly down the stand and back up, her right hand loose at her side.",
    "Her shoulders lift and her head tilts back slightly as she pulls back a little from the microphone and sings out strongly on the big line, her left hand on the stand, her right hand opening toward the room.",
    "Her hips sway slowly and her shoulders are loose as she leans back in close to the microphone and sings softly again, her left hand on the stand, her right hand at her side.",
]
LINES_B = [
    "Her hips sway slowly from side to side and her shoulders roll with the beat as she sings into the microphone, her eyes half open, her left hand loose on the stand, her right hand at her side.",
    "Her weight shifts onto one hip and her head tilts as she leans in close for the soft line, her left hand light on the stand, her right hand loose at her side.",
    "She sings the line, then lets go of the stand and leans back a little while the backing singers answer, both arms loose at her sides, rolling her shoulders and swaying her hips to their harmony.",
    "Her body swaying, she takes the stand again in her left hand and leans back in to sing, her right hand rising slowly toward the room, her eyes on the room.",
    "She holds the note into the microphone, then shifts her weight to her other hip and lets her right hand fall to her side, her left hand loose on the stand, swaying to the band.",
    "Her hips rock slowly and her shoulders dip with each phrase as she draws the stand a little toward her with her left hand and sings, her right hand at her side.",
    "She holds the long note, then lets go of the stand and pulls back from the microphone to listen to the backing singers, both arms loose at her sides, swaying her hips, her lips closed.",
    "Her hips sway and her head tilts slowly as she takes the stand again in her left hand and leans back in to sing, her eyes looking out over the room, her right hand loose at her side.",
    "She closes her eyes, deep in the song, as she holds the long note with her mouth open into the microphone, then sings out strongly, pulling back a little on the big line, her shoulders lifting, her left hand on the stand, her right hand opening toward the room.",
    "She opens her eyes and her hips sway as she leans back in and sings softly, her left hand sliding slowly down the stand and back up, her right hand loose at her side.",
    "Her hips sway slowly and her head bows slightly as she sings the last lines softly, close into the microphone, her left hand on the stand, her right hand at her side.",
]
SAX_B = [
    "The singing is over. She lets go of the stand and both arms hang loose at her sides, her eyes lowered. Her feet stay still; only her hips sway slowly and her shoulders dip with the saxophone.",
    "Her feet stay still and both arms hang loose at her sides. She tips her head back slightly and lets her shoulders roll with the saxophone, her hips swaying, her lips closed.",
]
assert len(LINES_A) == 11 and len(LINES_B) + len(SAX_B) == 13
