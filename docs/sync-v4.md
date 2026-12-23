# Sync V4 — phase 1: measure and repair

Switch: `CARLECOOL_SYNC_V4` (repository variable, read by `daily-reel.yml` and `revise-reel.yml`).
Default **off**; it is switched on only after the owner has looked at before / after Reels
(phase 5). Code: `carlecool/sync_v4.py`, used by `render.py`.

## Behind the switch

| | V3 (off) | V4 (on) |
|---|---|---|
| Movement grid | the director's cut grid; downbeat / phrase directors only get the One, which is normally the cut itself, so no movement can be placed | per shot: snares and onsets on a tracked beat, else any onset, else the beats. The **cut** grid is unchanged |
| Slow motion, speed ramp | `setpts` moves the aligned movement (1.5×: up to several 100 ms late) | offset computed again with the same time map, `retime()`. Not possible → the shot stays in real time |
| Later storyboard changes | sync points stay, whatever the shot shows | `recheck()` after alignment, hook comparison, story format, ending, loop seam, mix balance and text avoidance; stale points are removed with stage and reason (`sync_engine.dropped`) |

The slow-motion offset only uses footage of the original window: no new pictures, no change to
the director's slow-motion share.

`features.kicks` holds **every** audible onset (librosa), not only bass drums. That is why the
grid prefers onsets that sit on a tracked beat.

## Always active (measurement only, no change to the picture)

* `reel_facts.sync` (`validation.sync_facts`): engine, cut and movement share within ±80 ms,
  medians, coverage, planned / measured / dropped movements, `violations`, `unmeasured`. It
  travels with the approval into `data/state.json`. Every variant stores its own values. No
  sources, clip names or links.
* `scripts/audio_sweep.py` no longer counts the beat on the excerpt end (see the audio document).

## Known limits

* Each shot still gets one movement: strongest peak on the first accent. Several impulses against
  several accents, and payoff shots of every director, are phase 4.
* Removed points are not placed again; fewer planned movements is the honest result.
* In a hook comparison the middle of the edit is fixed. Its slowed shots keep their corrected
  offset, but are not counted as synced there.
* No statement about real songs and real footage yet: that is the before / after proof of phase 5.
