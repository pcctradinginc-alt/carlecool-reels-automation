"""process() is a chain of stages (audit, 13 Dec). Every name a stage takes from the
ReelRun must be kept by an earlier stage, or the daily run fails with a KeyError."""
import ast
import inspect

from carlecool import main, reel_run


def _calls(fn, method):
    names = []
    for node in ast.walk(ast.parse(inspect.getsource(fn))):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == method and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "run"):
            names += [a.value for a in node.args if isinstance(a, ast.Constant)]
    return names


def _stages():
    tree = ast.parse(inspect.getsource(main.process))
    return [getattr(main, n.func.id) for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id.startswith("_")]


def test_process_only_orchestrates_the_stages():
    stages = _stages()
    assert len(stages) >= 10
    assert len(inspect.getsource(main.process).splitlines()) < 30


def test_every_taken_name_was_kept_before():
    available = {"publish", "track_id", "creative_profile"}
    for stage in _stages():
        missing = set(_calls(stage, "take")) - available
        assert not missing, f"{stage.__name__} takes {sorted(missing)} that no earlier stage keeps"
        available |= set(_calls(stage, "keep"))


def test_reel_run_keeps_only_bound_names():
    run = reel_run.ReelRun(a=1)
    run.keep({"b": 2}, "b", "c")
    assert run.take("a", "b") == (1, 2) and "c" not in run


def test_stage_variables_named_like_methods_do_not_shadow_them():
    run = reel_run.ReelRun(keep={"clip"}, take=1)
    run.keep({"keep": {"x"}}, "keep")
    assert run.take("keep", "take") == ({"x"}, 1)
