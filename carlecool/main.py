"""One Reel from song to review mail: the stages in their order and what happens when material runs short.

Preview-only CLI. Publication requires separate owner-approved Gmail workflow.

    reel_direction   song, director, theme, shots, hook, story          reel_footage   clips, licences, quality minimum
    reel_delivery    orders the edit (edit.py → render.py → reel_check.py), stores the result and its evidence
"""
from __future__ import annotations

import argparse
import atexit
import os
import sys
from pathlib import Path

from . import funnel, project, reel_run
from .reel_delivery import _render, _write_metadata
from .reel_direction import _choose_song, _choose_style_and_theme, _direct, _plan_hooks, _plan_story
from .reel_footage import (_add_archive_footage, _check_theme_and_coherence, _fill_with_stock, _prepare_shots,
                           _search_stock, _select_stock_and_library, record_provider_usage)
from .reel_run import journal_note, QualityTooLow, ReelRun, regular_slot

atexit.register(lambda: funnel.save("reel"))


MAX_ATTEMPTS = 5  # same theme shorter, then other themes of the same director


def process(publish: bool, *, track_id: str | None = None, creative_profile: dict | None = None) -> None:
    import time as _time
    project.start()             # the one switch: no Reel outside the active project
    reel_run.PRODUCTION_STARTED = _time.time()
    run = ReelRun(publish=publish, track_id=track_id, creative_profile=creative_profile)
    _choose_song(run)
    project.require({"track_id": getattr(run.peek("track"), "id", None), "reel_facts": {"theme": run.peek("theme_v2")}})
    _choose_style_and_theme(run)
    _search_stock(run)
    _select_stock_and_library(run)
    _add_archive_footage(run)
    _fill_with_stock(run)
    _prepare_shots(run)
    _direct(run)
    _plan_hooks(run)
    _check_theme_and_coherence(run)
    _plan_story(run)
    _render(run)
    _write_metadata(run)


def main():
    parser = argparse.ArgumentParser(description="CarleCool video pipeline")
    parser.add_argument("--mode", choices=["preview", "publish"], default="preview")
    args = parser.parse_args()
    # owner, 11 Dec ("ein Formel 1 Ayrton Senna Video"): theme input "sportsday:Ayrton Senna"
    # = theme + focus person (a legend / style icon); the workflow has no free input left
    raw_theme = os.getenv("CARLECOOL_THEME", "")
    if raw_theme.lower().endswith(":dvids"):
        # owner, 12 Dec ("Lauf nur mit Soldier-Homecoming-Szenen von DVIDS"): theme "warm:dvids"
        os.environ["CARLECOOL_THEME"] = raw_theme.split(":", 1)[0].strip()
        os.environ["CARLECOOL_DVIDS_ONLY"] = "1"
        print("Footage: DVIDS homecoming scenes only")
    elif ":" in raw_theme:
        t, focus = raw_theme.split(":", 1)
        os.environ["CARLECOOL_THEME"] = t.strip()
        os.environ["CARLECOOL_FOCUS"] = focus.strip()
        print(f"Focus of this Reel: {focus.strip()} (theme {t.strip()})")
    try:
        while True:
            try:
                process(publish=args.mode == "publish")
                return
            except QualityTooLow as exc:
                # Owner, 14 Dec (run 49255458811 failed with three themes): material shortage
                # first shortens the SAME theme (fewer scenes, longer shots, other windows of
                # the clips), then tries the other themes of the same director.
                journal_note(outcome=f"failed: {str(exc)[:200]}")
                if reel_run.ATTEMPT >= MAX_ATTEMPTS or not (retry_same_theme_shorter(exc) or retry_theme_after(exc)
                                                   or retry_director_after(exc)):
                    raise
                # the attempt's Coverr / NARA requests count against the hour / month:
                # write them down now (the retry's plan reads them), then count afresh
                from . import nara
                record_provider_usage()
                nara.RUN_CALLS = 0
                reset_attempt()
    finally:
        record_provider_usage()  # also after a failed run: the next run must know


def reset_attempt() -> None:
    """Owner, 14 Dec: every attempt starts clean — the failed attempt's downloaded clips,
    windows, thumbnails and render parts are removed (the song is fetched again)."""
    import shutil
    reel_run.ATTEMPT += 1
    out = Path("output")
    removed = 0
    if out.is_dir():
        for item in out.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
                item.mkdir(exist_ok=True)  # later steps expect their working folders
                removed += 1
            elif item.suffix.lower() in (".mp4", ".mov", ".webm", ".jpg", ".png", ".json", ".mp3", ".wav", ".mkv"):
                item.unlink(missing_ok=True)
                removed += 1
    print(f"Attempt {reel_run.ATTEMPT}: started clean ({removed} files of the failed attempt removed)")


def performance_length_forced() -> bool:
    from .performance import length_name
    return length_name(os.getenv("CARLECOOL_LENGTH", "")) is not None


def retry_same_theme_shorter(exc: Exception) -> bool:
    """Same theme again with the short length (fewer scenes, longer shots) — once per theme."""
    from . import direction
    if not reel_run.LAST_THEME or not direction.is_v2(reel_run.LAST_DIRECTOR):
        return False
    if os.getenv("CARLECOOL_THEME", "").strip() and not os.getenv("CARLECOOL_THEME_PINNED"):
        return False  # a theme forced by the owner keeps its own rules
    if performance_length_forced():
        return False  # already short, or a length forced by the owner
    print(f"Theme '{reel_run.LAST_THEME}' had too little material ({exc}); same theme again, short: "
          "fewer scenes, longer shots, other windows of the clips")
    os.environ["CARLECOOL_LENGTH"] = "short"
    os.environ["CARLECOOL_THEME"] = reel_run.LAST_THEME
    os.environ["CARLECOOL_THEME_PINNED"] = "1"
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


V2_THEME_SWITCHES = 2  # Creative Director System V2: other themes of the SAME director before giving up


def retry_theme_after(exc: Exception) -> bool:
    """Prepare one retry with another theme; False = give up (fail closed as before).

    V2 directors: up to V2_THEME_SWITCHES switches to another theme of the same director
    (never an off-theme fallback, never another director); each switch is written to the
    production journal by _choose_song."""
    from . import direction
    excluded = [t for t in os.getenv("CARLECOOL_THEME_EXCLUDE", "").split(",") if t]
    v2 = direction.is_v2(reel_run.LAST_DIRECTOR)
    if os.getenv("CARLECOOL_THEME_PINNED"):  # our own shorter retry of the theme, not the owner's
        os.environ.pop("CARLECOOL_THEME", None)
        os.environ.pop("CARLECOOL_THEME_PINNED", None)
    if os.getenv("CARLECOOL_THEME", "").strip() or not reel_run.LAST_THEME:
        return False
    if excluded and not v2:
        return False
    if v2 and (len(excluded) >= V2_THEME_SWITCHES or reel_run.LAST_THEME in excluded):
        return False
    print(f"Theme '{reel_run.LAST_THEME}' had too little material ({exc}); one more attempt with another theme")
    os.environ["CARLECOOL_THEME_EXCLUDE"] = ",".join(excluded + [reel_run.LAST_THEME])
    # 29 Nov (runs 46204409547, 46240423202, 46244513010): the retry kept the long
    # length (17 shots → 11 distinct clips) and failed again. A short Reel needs far
    # fewer clips and performs better on TikTok, so the retry is short unless forced.
    if not performance_length_forced():
        os.environ["CARLECOOL_LENGTH"] = "short"
        print("Retry uses the short length (fewer shots, fewer distinct clips needed)")
    # run 46241194804 hit the job limit: the retry may wait for Coverr at most 20 min
    os.environ.setdefault("CARLECOOL_COVERR_MAX_WAIT_S", str(20 * 60))
    return True


def retry_director_after(exc: Exception) -> bool:
    """Prepare the last attempt with another active director; False = fail closed."""
    from . import directors, direction
    if direction.is_v2(reel_run.LAST_DIRECTOR) or regular_slot():
        return False  # V2: the slot's director is fixed; a retry never changes it
    if (os.getenv("CARLECOOL_DIRECTORS_RETRY") or os.getenv("CARLECOOL_THEME", "").strip()
            or os.getenv("CARLECOOL_STYLE", "auto").strip().lower() not in ("", "auto") or not reel_run.LAST_DIRECTOR):
        return False
    others = [d for d in directors.active() if d != reel_run.LAST_DIRECTOR]
    if not others:
        return False
    print(f"Director '{reel_run.LAST_DIRECTOR}' had too little material twice ({exc}); last attempt with {others[0]}")
    os.environ["CARLECOOL_DIRECTORS"] = ",".join(others)
    os.environ["CARLECOOL_DIRECTORS_RETRY"] = "1"
    os.environ.pop("CARLECOOL_THEME_EXCLUDE", None)
    return True


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback
        traceback.print_exc()
        print(f"PIPELINE FAILED (fail closed): {type(exc).__name__}: {exc}", file=sys.stderr)
        from .health import note
        note("render", f"no Reel: {type(exc).__name__}: {str(exc)[:200]}", "error")
        sys.exit(1)
