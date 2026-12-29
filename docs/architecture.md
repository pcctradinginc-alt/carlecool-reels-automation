# Who decides what

One area of responsibility, one place that decides. Around the edit the hand-overs are strict: an order goes in, a
locked plan comes out (`tests/test_stage_borders.py`, `tests/test_edit_plan.py`). Between the stages of `main.py` they
are not strict yet, see [below](#not-strict-yet).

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

* `Brief.of` checks the order: approved clips, permitted sizes, exclusions. Its fields cannot be exchanged afterwards.
* `EditPlan.hand_over` checks the plan before anything is rendered and refuses it (`PlanError`) when a shot uses a clip
  that is not permitted, starts behind the end of its clip, or when the shots miss the length of the Reel by more than
  6 frames (a quarter of a second). A refused plan leads to a new attempt, as too little material does. Small
  weaknesses the renderer has always bridged (a clip a little shorter than its shot, a few missing frames) are named
  in `edit_plan_notes`.
* After that everything the renderer follows is fixed, inside too: shots, tempo, framing, look, moves, effects, pans,
  payoff, format. `facts`, `twist` and `specials` stay open, they are only reported.
* A locked plan can change in one way only: `replace` puts another moment of the **same** clip into the same place, when
  the finished shot does not show its movement. Every change is in `edit_plan_changes` with its reason.

Before, one function of 1,415 lines took these decisions while it was rendering, and counters had to be undone
when a shot was rendered twice.

## Not strict yet

The stages of `main.py` still share named values through `ReelRun` instead of one checked object: Creative Direction
hands 36 names to Footage and 51 to Delivery, Footage hands 16 to Delivery and 10 back to Creative Direction. Two
decisions about clips are also taken outside Footage: Creative Direction leaves clips out that do not fit the director,
and Delivery leaves out clips that belong to neither world of a mix. The stages were moved as they were; giving them one
checked object each is a step of its own.

## How the change was checked

Three real orders of the main program (Sport, Woodkid, Anthony Mandler) were recorded, each with Sync V4 on and off, and
rendered with the old and the new code in 98 variations: all six directors, former looks, formats, twists, wide and
unmoved clips, clips with text, 60 fps clips, second takes, forced faults. To keep this affordable the pictures were
270 x 480 and the clips reduced. The videos are the same bit for bit. So are the reports, except where the plan adds a
note or the file is shrunk for the mail (there the encoder gives slightly different pictures on every run, with the old
code too). These orders run through 943 of the 970 statements of the old function. An independent audit added 664
random orders with a stand-in for the encoder and compared every command given to it.

Of the 49 functions of `main.py`, 38 moved word for word and 10 differ only in where they find a shared name or an
import (comparison of the syntax trees). `_render` has the two changes below.

## What is different

* A plan with a lost shot or an impossible start is refused; before, it was rendered.
* In a mix of two worlds, a clip of neither world cannot become the payoff.
* A second take of a shot sees the final moments of all other shots of its clip; before, only those of the earlier ones.
  In 7 of the 664 random orders it therefore shows another moment.
* A low-resolution HDR clip in landscape, shown whole over a blurred copy, gets no punch-in any more. This was the rule
  for all other clips shown whole; HDR clips escaped it by accident.

To take it back: "Revert" on the pull request. No data and no setting changes.
