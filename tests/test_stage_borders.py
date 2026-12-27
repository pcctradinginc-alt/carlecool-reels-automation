"""One area, one place that decides (docs/architecture.md): seen in what the stages of a Reel import."""
import ast
from pathlib import Path

import carlecool

FOLDER = Path(carlecool.__file__).parent
STAGES = ("reel_direction", "reel_footage", "reel_delivery")


def used(name: str) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse((FOLDER / f"{name}.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            out |= {node.module.split(".")[0]} if node.module else {a.name for a in node.names}
    return out


def test_main_only_orders_the_stages():
    assert used("main") & {"render", "edit", "video", "library", "themes", "stylegate", "critic"} == set()
    assert len((FOLDER / "main.py").read_text(encoding="utf-8").splitlines()) < 250


def test_no_stage_calls_another_or_the_main_program():
    for name in (*STAGES, "reel_run"):
        assert not used(name) & {"main", *STAGES}, name


def callers(name: str) -> set[str]:
    return {p.stem for p in FOLDER.glob("*.py") if name in used(p.stem)}


def test_only_delivery_orders_an_edit_and_only_the_edit_decides_it():
    assert callers("render") == {"reel_delivery", "variant_compare"}     # the second one: local previews by hand
    assert callers("edit") == {"render", "reel_footage"}                 # footage asks how many shots are planned
    assert callers("edit_sync") == callers("framing") == {"edit"}
    assert callers("reel_check") == {"render"}
