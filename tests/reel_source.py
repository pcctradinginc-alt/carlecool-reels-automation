"""The program text of one Reel from song to mail: main.py and its stages, read as one.

Several tests make sure that a rule is (or is no longer) in the production code. They look at all stages, wherever a
stage lives."""
from pathlib import Path

import carlecool

STAGES = ("main", "reel_run", "reel_direction", "reel_footage", "reel_delivery")


def text() -> str:
    folder = Path(carlecool.__file__).parent
    return "\n".join((folder / f"{name}.py").read_text(encoding="utf-8") for name in STAGES)
