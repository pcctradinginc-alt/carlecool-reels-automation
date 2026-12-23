"""Opening test end to end (carlecool/opening_test.py): two runs of the same director through the
real production; the second gets the other arm. No network, no mail, no post."""
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from offline_edit_smoke import prepare, run  # noqa: E402


def main():
    from carlecool.review import review_html, review_plain_text
    done = {}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        history = prepare(root)
        for _ in range(2):
            meta = run(root, "", CARLECOOL_REGULAR="", CARLECOOL_THEME="california_skate")
            facts = meta["reel_facts"]
            assert facts["experiment"] == "opening" and facts["excerpt"] == "hook", facts
            assert meta["final_quality"]["errors"] == [] and "edit_arm" not in facts
            assert "Anfangs-Test" in review_plain_text("", meta) + review_html("", meta)
            done[facts["opening_arm"]] = meta
            history.write_text(json.dumps({"version": 1, "previews": [
                {"at": "2026-12-23T08:00:00+00:00", "kind": "daily", "run_id": 1, "sha256": meta["sha256"],
                 "track_id": meta["track_id"], "video_ids": [], "director": facts["director"],
                 "opening_arm": facts["opening_arm"]}]}))
    assert set(done) == {"usual", "peak"}, list(done)
    peak, usual = done["peak"]["reel_facts"], done["usual"]["reel_facts"]
    assert peak["hook_strategy"] == "peak" and usual["hook_strategy"] == "music"
    assert peak["format"] == "perfect_sync"
    print("PASS: opening test, both arms rendered; peak opens at "
          f"{done['peak']['edit_plan'][0]['source_offset']:.2f} s of its clip")


if __name__ == "__main__":
    main()
