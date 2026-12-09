"""Where a song's working files live, for the song scripts in this folder: SONG_WORK, or by default the folder of
Genesis's first song ("Just The Echo") in the Studio workspace, songs/justtheecho. The scripts read and write their
pieces, patches and checks there (not in git); tool(name) is the path of a script beside this one."""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "studio"))
from config import WORKSPACE  # noqa: E402

WORK = Path(os.environ.get("SONG_WORK") or WORKSPACE / "songs" / "justtheecho")


def tool(name):
    return str(HERE / name)
