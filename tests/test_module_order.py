"""2 Dec: a helper defined BELOW `if __name__ == "__main__"` raised NameError when the
module ran as a script (library, verdicts, performance, publish_notice …)."""
import ast
from pathlib import Path


def test_no_top_level_code_after_the_main_guard():
    for path in sorted(Path("carlecool").glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        guard = next((i for i, n in enumerate(tree.body) if isinstance(n, ast.If)
                      and "__main__" in ast.unparse(n.test)), None)
        if guard is None:
            continue
        after = [n for n in tree.body[guard + 1:]]
        assert not after, f"{path}: code after the __main__ guard: {[type(n).__name__ for n in after]}"


def test_library_memory_is_short():
    from carlecool import library
    assert library.MEMORY_REELS <= 8
