"""Jobs that only look something up (whose turn is it, is a Reel overdue, was it rejected?) install next to nothing. On 2 Jan an
import at the top of blur_club.py brought numpy along: the whole test suite passed, and the daily plan could no longer be read."""
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WITH = {"requests": ["requests", "urllib3", "certifi", "idna", "charset_normalizer"], "numpy": ["numpy"]}


def light_jobs() -> list[tuple[str, str, tuple]]:
    """(workflow, module it runs, packages it installs) of every job without requirements.txt."""
    out = []
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values():
            installed = ""
            for step in job.get("steps") or ():
                run = step.get("run") or ""
                installed += " ".join(re.findall(r"pip install ([^\n]*)", run))
                if "requirements" in installed:
                    break
                packages = tuple(p for p in WITH if re.search(rf"\b{p}\b", installed))
                out += [(path.name, module, packages) for module in re.findall(r"python3? -m (carlecool\.\w+)", run)]
    return sorted(set(out))


ONLY = """
import sys
allowed = set(sys.stdlib_module_names) | {"carlecool"} | set(sys.argv[2].split(","))
class Missing:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in allowed and not name.startswith("_"):
            raise ModuleNotFoundError("not installed in this job: " + name)
sys.meta_path.insert(0, Missing())
import importlib
importlib.import_module(sys.argv[1])
from carlecool import project, rotation
from datetime import date
assert len(rotation.blur_club_day(date(2027, 1, 3))) == 3 and len(project.songs()) == 3
"""


def test_the_daily_plan_is_one_of_them():
    assert {"carlecool.rotation", "carlecool.reel_watchdog", "carlecool.verdicts"} <= {module for _, module, _ in light_jobs()}


@pytest.mark.parametrize("workflow,module,packages", light_jobs())
def test_it_runs_with_what_it_installs(workflow, module, packages):
    allowed = ",".join(name for p in packages for name in WITH[p])
    ran = subprocess.run([sys.executable, "-c", ONLY, module, allowed], capture_output=True, text=True, cwd=ROOT,
                         env={**os.environ, "CARLECOOL_ACTIVE_PROJECT": "blur_club", "PYTHONPATH": str(ROOT)})
    assert ran.returncode == 0, f"{workflow}: {ran.stderr[-600:]}"
