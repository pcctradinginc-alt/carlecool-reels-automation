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

# Phase 2: song structure

Same switch. Code: `song_structure.py` (events, cut rules), `song_markers.py` (the owner's values).

## Events

`AudioFeatures.song_events`, seconds from the start of the excerpt:
`{time_s, type, strength, confidence, source}` plus `end_s` for `break_start`, `build` and `stop`,
and `uncertain: true` below a confidence of 0.6. Types: `break_start`, `break_end`, `drop`,
`build`, `stop`, `fill`. `structure_events`, `kicks`, `downbeats` … are unchanged.

* Searched on the whole song: per beat the bass, the drums and the whole level against the song's
  own active level, plus the change of the sound. At least two of three must be missing.
* Break: 4 beats or more. Stop: 1–3 beats, and clearly quieter than the same beat of the bars
  before, so a sparse groove is no stop.
* Break end, drop and the end of a stop are moved onto the audible attack.
* Uncertain events are written down, but do not change the edit. No events is a valid result.

## The owner's markers: `data/song-markers.json`

One entry per song of the pool, values empty. All times in seconds of the **song**.

| Field | Example | |
|---|---|---|
| `bpm` | `96.0` | sets the beat grid; tracked beats close by are followed, so a rounded value does not drift |
| `first_downbeat_s` | `0.31` | the first "one" |
| `breaks` | `[[62.5, 72.5]]` | from – to |
| `drops` | `[72.5]` | |
| `stops` | `[88.0, [41.2, 41.8]]` | one time (lasts one beat) or from – to |

`null` = the analysis decides, `[]` = there is none in this song. A filled-in field replaces what
was found for that kind. Times are used exactly as written, so give two decimals: a cut follows
the number, not the nearest hit. A wrong entry is reported in the log and the whole entry of that
song is ignored. New songs: `python scripts/song_markers.py` (never changes filled-in values).

## Cut rules (inside each director's shortest and longest shot)

| Event | Edit |
|---|---|
| Break | as few shots as the maximum length allows |
| Build | shots get shorter towards the drop (8 beats: 4, 2, 1, 1); never more shots than clips |
| Stop | no cut until the music is back; no freeze frame |
| Drop | hard cut (no dissolve) and the clip with the strongest movement, if the slot is free |

End of a break and drop are protected cuts: `merge_to_count`, `shape_cuts` and `hold_payoff` keep
them, and so do the entry cut, the burst, the held payoff and the group interlude (these optional
steps are left out if they would remove one). What does not fit is left out and listed with the
reason in `song_structure.rules`. `reel_facts.sync.structure` stores the number of events and how
many protected cuts sit within one frame in the finished MP4.

## Measured (`python scripts/structure_sweep.py`, synthetic songs)

17 songs, 34 known events: 34 found, 0 false. Break end and drop within 1 ms, start of breaks and
stops within 12 ms. Four of the songs have no event at all, and none is reported.

## Known limits

* Synthetic songs only so far. Real mixes are softer: check the first runs against the markers.
* A loud noise riser covers the first hit of the drop. The render check then hears that hit about
  140 ms late and counts the cut as a miss, although it sits on the drop: the review mail then says "limited" for the cuts. Thresholds unchanged.
* In a break there may be no audible hit to measure a cut against; such cuts lower the coverage.
* A wrong "one" from the beat tracker is not corrected by a drop; `first_downbeat_s` does that.
* The calm part gets long shots, but not yet calm clips on purpose (phase 4).

# Phase 3: movement data of the clips

Code: `clip_motion.py` (measurement, store), `clip_windows.py` (shown part), `scripts/motion_backfill.py`.

## Finding: picture difference does not find real movement

The first version used the existing test (`look.impulse_evidence`: one frame step far above the
rest). On 50 archive clips its strongest hits were missed cuts, dropped frames and a score board,
because a kick or a turn runs over several frames. The records therefore use optical flow: the
speed of the subject against the camera, in picture heights per second. An impulse is the moment of
highest speed when it stands clearly above the half second before and after.

## Record per clip

`{v, sha256, duration, fps, real_fps, slowmo, impulses: [{t, strength, confidence}], calm, cuts, speed, fit, fits}`

* `real_fps`: without repeated frames; `slowmo`: possible slow-down at 24 fps without repeated ones.
* `cuts`: no movement explains the new picture, and it changes at least 35 % of the area.
* `fit`: `hit` (clear impulse), `hold` (calm for 60 % or more), `flow` (the rest).

## Store

Release `scenes-v1-motion` of the private repository, folder `motion/` in S3: batches named by
their content and written once. Clips and index are not touched. A record counts only for the
clip id **and** SHA-256 it was measured on; `VERSION` in `clip_motion.py` makes old ones invalid.

* New imports are measured automatically. A failure there never stops the import.
* Existing clips: workflow *Private scenes — measure movement*. Default: 50 clips, dry run. It
  skips what is done, stores every 50 clips and can be started again. `limit` 0 = all missing.
* Clips without a stored record are measured during the Reel run.

## Whole clips (only with `CARLECOOL_SYNC_V4=on`)

`analyse_shots` no longer cuts private clips to 8 s. Each shot looks for its own window: never
across a cut inside the clip while there is another one, not blurred or black, footage already
shown last; the analysed best window is a bonus. The text check looks at the shown window, and
moving away from text keeps clear of cuts too. Report: `clip_windows`.

# Phase 4: clip and song planned together

Code: `sync_plan.py` (replaces `look.align_motion`, `_refine_sync` and `sport_edit.align_action`
while V4 is on), `scene_store.beat_mix`, `clip_motion.shown` / `preview`.

* **Loading:** `hydrate` and `library.private_first` keep the order (preference, quality, source
  rotation) but bring at least 40 % `hit` and 25 % `flow`/`hold` clips when the permitted clips
  offer them. Clips without a stored record count as neither.
* **Planning:** every clear impulse against every accent in the shot. Score: accent 0.40, strength
  0.25, confidence 0.25, picture 0.10; a second hit counts half, strong movement beside the music
  costs. Coherence decides about exchanging clips (also with unused clips of the Reel's own pool).
  Footage is never shown twice, no window crosses a cut, the GRACE & GRIT mix stays.
* **Payoff:** takes part for every director and stays within 0.5 s of its chosen moment.
* **Tempo 0.92–1.08:** only for a second hit, and only with at least 24 different source frames
  per second. Otherwise real time.
* **No clear impulse:** cut sync only; not planned and not counted as motion sync.
* **Preview:** before a movement counts as planned, exactly the frames the Reel will show are
  measured. Weak movements (below 0.25) and ones with a nearly equal rival are left out.

## Two findings

* A shot that started between two source frames was shown up to 47 ms early: ffmpeg's `fps` filter
  dropped the first tick. With V4 on, `start_time=0` keeps the clock (at most 18 ms remain at 24 fps).
* The finished file is now measured with the detector used for planning (`sync_plan.measure`, same
  thresholds). The old test looked for a single-frame jump and missed real movements. A planned
  movement that is not clear in the file stays "not measured", never a hit.

## Limits

A subject that fills less than about a tenth of the picture is not measured as a movement, and
small tempo changes were never needed on the 50 archive clips (only on synthetic ones).

Reports: `sync_plan` and `motion_sync` in the render details.
