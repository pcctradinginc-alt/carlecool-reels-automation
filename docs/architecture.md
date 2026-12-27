# Who decides what

One area of responsibility, one place that decides. The hand-overs are the values named below; nothing else is passed
back and forth. `tests/test_stage_borders.py` and `tests/test_edit_plan.py` keep it that way.

| Area | Decides | Module | Hands over |
|---|---|---|---|
| Creative Direction | song, director, theme, wanted shots, hook, story | `reel_direction.py` | direction plan, story, look |
| Footage | which clips are in the Reel: search, own library, archives, licences, theme, minimum | `reel_footage.py` | approved clips with shot DNA |
| Storytelling | cuts, order of the clips, format, ending, effects | `edit.py` | `EditPlan` |
| Sync | which movement meets which accent, second takes | `edit_sync.py` | clip windows, tempo, sync points |
| Framing | the 9:16 window of a shot, text left out | `framing.py` | `Framing` per shot |
| Rendering | nothing; it renders the plan | `render.py` | the finished file |
| Quality | nothing about the edit; it measures the file and may move the sound back into place (at most twice) | `reel_check.py` | measurements, verdict |
| Learning | which creative scores count at all | `score_audit.py` ([scores.md](scores.md)) | "decides" or "report only" |
| Delivery | when an edit is ordered (second opinion of the critic), caption, credits, evidence | `reel_delivery.py` | review mail material |

`main.py` runs the stages in order and decides only what happens when material runs short (same theme shorter, other
theme, as before). `reel_run.py` holds the state they share. Publishing still needs the owner's approval by e-mail;
nothing of that was touched.

## The binding plan

    reel_delivery → Brief → edit.plan_edit → EditPlan (locked) → render → reel_check
                                                 ↑ retake: another moment of the same clip

* `Brief.of` checks the order: approved clips, permitted sizes, exclusions. Afterwards it cannot be changed.
* `EditPlan.hand_over` checks the plan before anything is rendered. A plan that names a clip that is not permitted, has a
  gap, or an impossible time stops the Reel. Weaknesses that the renderer has always bridged (a clip shorter than its
  shot, a few missing frames) are named in `edit_plan_notes`.
* A locked plan can change in one way only: `replace` puts another moment of the **same** clip into the same place, when
  the finished shot does not show its movement. Every change is in `edit_plan_changes` with its reason.

Before, one function of 1,415 lines took these decisions while it was rendering, and counters had to be undone
when a shot was rendered twice.

## How the change was checked

Six real orders of the main program were recorded and rendered with the old and the new code in 98 variations (all six
directors, former looks, Sync V4 on and off, formats, twists, wide and unmoved clips, clips with text, 60 fps clips,
second takes, forced faults): the videos are the same bit for bit, and in 96 of the 98 so are the reports. The other two
shrink the file for the mail; there the encoder gives slightly different pictures on every run, with the old code too. The
logs have the same lines, apart from the new notes of the plan. These orders run through 943 of the 970 statements of the old function; of
the other 27, six refuse a wrong order and most are fallbacks for clips that cannot be measured.

The 49 functions of `main.py` moved word for word; a comparison of their syntax trees proves it.

To take it back: "Revert" on the pull request. No data and no setting changes.
