# Sync V4 — phase 1: measure and repair

Switch: `CARLECOOL_SYNC_V4` (repository variable, read by `daily-reel.yml` and `revise-reel.yml`).
Default in the code **off**. The owner decided on 24 December 2026 to switch it on with phase 6 (the
variable is `on`); how to take it back is at the end of this document. Code: `carlecool/sync_v4.py`, used by `edit_sync.py`.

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

# Phase 5: proof

`scripts/sync_v4_pairs.py fetch|render|report WORK` renders one pair per director through the real
production (`carlecool.main`, offline) at 1080x1920: same song, same song part, same fixed pool of
permitted private clips, only `CARLECOOL_SYNC_V4` differs. The finished MP4 is measured. The videos
stay on the computer; clips and results are never written to this public repository.

23 December 2026, six pairs, three with a break or drop. The songs are SYNTHETIC with known events
(no real song was available offline), and the pool clips were measured locally only.

| off → on | Goal | Result |
|---|---|---|
| Cuts within 80 ms | ≥ 90 % | 98 % → 98 % |
| Planned movements | | 9 → 13 |
| Measured in the MP4 (coverage of the movements) | ≥ 80 % | 2 of 9 → 12 of 13 (92 %) |
| Measured movements within 80 ms | ≥ 80 % | 2 of 2 → 12 of 12 |
| Median of the movements | ≤ 45 ms | 60 ms → 14 ms |
| Visible movements on an accent | | 9 of 34 → 20 of 36 |
| Drop | ≤ 1 frame | 0, 2 and 17 ms → 0, 2 and 17 ms |

Not reached or not proven:

* The coverage of the CUTS is below 80 % in three of six Reels with V4 (dexter_navy 62 %,
  diamond_visuals 73 %, sport 70 %). The detector does not see every cut between similar or fast
  moving pictures. Such cuts are reported as not measured.
* anthony_mandler has no planned movement: cut sync only. 12 movements are few; the percentages are
  a first indication, not a proof for real songs.
* diamond_visuals has 7 very dark frames (2 without V4), from a clip that is dark for two seconds.
* Loop and audio end violate the same limits with and without V4 (synthetic songs).

Both halves of a pair use the same draw (colour world, experiment, story format); an earlier run
without that was not comparable and is not reported.

Found by the pairs and corrected (only with V4 on):

* Accents are the ones heard in the song part (`validation.transients`); a beat without a sound is
  none, a heard sound beside the beat counts half.
* Story format, ending and loop seam exchange clips after the planning: those shots are planned again.
* A cut of the clip 1-2 frames after the start of a shot passed as clean and flashed at the drop.
* A movement near the end of its clip may be used; the next cut is then hard instead of a dissolve.
* A nearly black stretch of a brighter clip is avoided where the clip offers a better one.

# Phase 6: real songs (24 December 2026)

The proof of phase 5 used synthetic songs. Runs with real songs (private archive clips, V4 on, no
publication, no approval request) showed what was missing. Changed, all of it only with V4 on:

| Finding | Change |
|---|---|
| In a mastered song hardly any beat makes the whole mix 6 dB louder: only 7-46 % of the beats were heard | `validation.band_accents`: the same detector and limits listen to the mix and to three bands (kick, snare body, attack) |
| Accents near the threshold were heard in the song part but not in the Reel | `_heard_accents` listens to the sound of the export: same loop crossfade, loudness and encoder |
| Cuts sat on beats nobody hears | `sync_plan.cuts_on_heard`: all free cuts are placed together on heard accents, at most one beat away; cuts on a break end or drop and the director's shot lengths stay |
| First and last shot had no movement on the music | `sync_plan.ends`, last of all, when their clips are final; the measured opening may lose at most 0.03 |
| Crop, grade, grain or a flash hid a movement that was clear in the clip | every synced shot is measured after rendering. Not clear, a clear movement beside the accent, or a picture that stands still: the shot is rendered again, moved by exactly the measured error, else from the next best moment of the same clip, three times at most (`sync_plan.again`) |
| The fast opening push pulled the movement about 0.1 s forward | the same zoom at an even pace on these shots |
| Slow motion softened the hit | the slowed shot is previewed; not clear: real time |
| Clips with a clear movement were given up first | they are given up last (`reel_direction.py`); all checks before are unchanged |
| Only 40 % of the private scenes of a Reel had to have a clear movement, although 1014 of 2089 have one | 70 %, and "clear" is judged as the planner does; 20 % stay calm for the breaks (`scene_store.beat_mix`). Rights, quality and repeat checks come first, as before |
| The pixel difference missed cuts between similar pictures | `validation.flow_cuts` first, the pixel difference only for cuts it does not see |

No quality, rights or approval check and no threshold was changed. A movement is compared with the
accent it was planned on, never with another sound that happens to be near.

## Results: six pairs, real private clips, synthetic songs with known events

For the cuts, V3 is measured with a coarser detector than V4 here; phase 7 uses the same ones for both.

| off → on | Goal | Result |
|---|---|---|
| Cuts within 80 ms | ≥ 90 % | 98 % → 100 % |
| Coverage of the cuts, lowest of the six Reels (V4) | ≥ 80 % | 80 % |
| Movements planned → measured in the MP4 | ≥ 80 % | 2 of 9 → 18 of 18 |
| Measured movements within 80 ms | ≥ 80 % | 2 of 2 → 18 of 18 |
| Median of the movements | ≤ 45 ms | 60 ms → 14 ms |
| Visible movements on an accent | | 9 of 34 → 14 of 40 |
| Drop | ≤ 1 frame | 0, 2 and 17 ms → 0, 2 and 16 ms |

Still open there: the end of the sound, the musical loop and one loop picture violate the same limits
with and without V4; diamond_visuals has 4 black frames (2 without V4), from the dark clip of phase 5.

## Results: real songs

Six runs, one per director, with this code except for the new share of clips with movement:

| Director | Cuts within 80 ms | Coverage of the cuts | Movements planned → measured |
|---|---|---|---|
| visual_sampling | 100 % | 80 % | 2 → 2 |
| dexter_navy | 100 % | 50 % | 1 → 1 |
| anthony_mandler | 100 % | 100 % | 0 |
| woodkid | 100 % | 75 % | 0 |
| sport | 100 % | 50 % | 0 |
| diamond_visuals | 100 % | 100 % | 1 → 0 |

The sound is exactly where it was planned in all six (at most 0.1 ms, no drift). The measured movements are at
most 13 ms beside their accent. **Not reached:** three Reels had no movement on the music, one planned
movement was not measurable, and the coverage of the cuts is below 80 % in three. Reason: too few
clips with a clear movement in the edit, and few audible accents inside short shots. That is why the
share of such clips was raised; its effect on real songs was not yet measured when this was written.

# Phase 7: twelve controlled pairs with the owner's songs (27 December 2026)

`.github/workflows/sync-v4-pairs.yml` (started by hand only): two pairs per director, each with another of the owner's
songs, real private clips, 1080x1920, with the settings of the production. Both halves of a pair get the same song, the
same part of it, the same fixed pool of clips and the same draws; only `CARLECOOL_SYNC_V4` differs. Nothing is mailed or
published. The videos and logs are in the private repository, this table has no title and no clip. The assignment asked
for 30 pairs; twelve were made (the reason is below). Each pair has a song of its own, so with the 20 songs that are
available at most 20 such pairs are possible, not 30.

**In short:** measured with V4's own detectors V4 meets every goal over the twelve pairs. Measured with detectors that
neither version plans with, its lead is small: clear for one of three, not for the other two. The owner did not prefer it.

## Measured with V4's own detectors

V4 plans on the accents of `band_accents` and finds movements with `sync_plan.measure`; this table judges both versions
with exactly these two. That is the right check of "does V4 do what it plans", and the goals of the assignment are held
against it. It is **not** a fair comparison with V3, which plans on the beats and kicks of librosa.

| V3 → V4, 12 Reels each | Goal | Result | V4 reaches it |
|---|---|---|---|
| Cuts within 80 ms, of the measured ones | ≥ 90 % | 84 % (11 Reels) → 100 % | yes |
| … of all 103 planned cuts | | 65 % → 89 % | |
| Coverage of the cuts | ≥ 80 % | 72 % → 88 % | yes |
| Movements within 80 ms | ≥ 80 % | 100 % (3 measured) → 97 % (30 measured) | yes |
| Coverage of the movements | ≥ 80 % | 18 % (3 of 17) → 81 % (30 of 37) | just, not secured |
| Median error of the movements | ≤ 45 ms | 65 ms → 13 ms | yes |
| Drift of the sound | ≤ 1 frame | 0 ms → 0 ms | yes |
| Break end / drop | ≤ 1 frame | no break or drop inside the twelve song parts | not measurable |

"Not secured": with 37 movements the true coverage may lie anywhere between 66 and 91 % (95 % interval).

## Measured with detectors neither version plans with

The same number of accents per song for every detector. "Chance" is the share a randomly placed cut would reach.

| All 103 planned cuts within 80 ms of an accent | V3 | V4 | Chance | Difference, 12 pairs |
|---|---|---|---|---|
| Change of the sound spectrum | 79 % | 84 % | 42 % | not significant (p = 0.28) |
| Percussive part only | 77 % | 73 % | 42 % | not significant (p = 0.44) |
| Rise of the loudness | 51 % | 65 % | 42 % | clear (p = 0.001) |

| Movements | V3 | V4 |
|---|---|---|
| Planned movements found by V3's measure (`measure_sync`) | 11 of 17, 10 within 80 ms | 11 of 37, 8 within 80 ms |
| Visible movements on an accent (chance 40 % for both) | 29 of 66 (44 %) | 38 of 68 (56 %), difference not significant (p = 0.40) |

So both versions cut on the music, far more often than by chance. V4 follows the loudness better, which is what one hears as
a hit; for the other two there is no proven difference. Each version finds its own movements better than those of the
other one. A first run on the same day, without the settings of the production, gave the same picture with the
same songs (spectrum 72 → 80 %, percussive 74 → 72 %, loudness 50 → 64 %, p = 0.05).

## Impulses and single pairs

| Movements | V3 | V4 |
|---|---|---|
| Clear impulses in the clips shown | 123 | 137 |
| Planned on an accent | 17 | 37 |
| Measured in the MP4 | 3 | 30 |
| Planned, not measurable in the MP4 | 14 | 7 |
| Not used although visible in the shot | 62 | 43 |
| … of these on an accent anyway | 26 | 13 |
| Given up because the shot changed later | 0 | 1 |
| Reels without a planned movement | 6 | 1 |

| Pair | Theme | Cuts ±80 ms | Coverage of the cuts | Movements measured | … within 80 ms | Visible ones on an accent |
|---|---|---|---|---|---|---|
| 01 sport | running | 100 % → 100 % | 56 % → 100 % | 0 of 2 → 3 of 4 | 0 → 3 | 2 of 4 → 3 of 7 |
| 02 woodkid | ballet_dance | – → 100 % | 0 % → 50 % | 0 of 0 → 0 of 0 | 0 → 0 | 0 of 1 → 1 of 3 |
| 03 dexter_navy | streetball | 83 % → 100 % | 60 % → 80 % | 0 of 0 → 1 of 1 | 0 → 1 | 3 of 5 → 1 of 4 |
| 04 anthony_mandler | california_skate | 40 % → 100 % | 83 % → 100 % | 0 of 0 → 2 of 2 | 0 → 2 | 1 of 1 → 2 of 4 |
| 05 visual_sampling | archive_remix | 75 % → 100 % | 62 % → 69 % | 2 of 5 → 3 of 5 | 2 → 3 | 2 of 6 → 3 of 4 |
| 06 diamond_visuals | grace_grit | 100 % → 100 % | 100 % → 100 % | 1 of 3 → 3 of 3 | 1 → 3 | 2 of 3 → 3 of 4 |
| 07 sport | basketball | 100 % → 100 % | 89 % → 100 % | 0 of 2 → 1 of 3 | 0 → 1 | 1 of 6 → 2 of 4 |
| 08 woodkid | boxing | 100 % → 100 % | 25 % → 75 % | 0 of 0 → 3 of 3 | 0 → 3 | 2 of 11 → 6 of 10 |
| 09 dexter_navy | nightlife_dj | 80 % → 100 % | 100 % → 100 % | 0 of 0 → 3 of 5 | 0 → 2 | 6 of 14 → 4 of 11 |
| 10 anthony_mandler | road_trip | 88 % → 100 % | 89 % → 89 % | 0 of 0 → 2 of 2 | 0 → 2 | 3 of 5 → 4 of 6 |
| 11 visual_sampling | infinite_motion | 64 % → 100 % | 100 % → 100 % | 0 of 3 → 6 of 6 | 0 → 6 | 3 of 4 → 5 of 6 |
| 12 diamond_visuals | street_sports | 100 % → 100 % | 100 % → 89 % | 0 of 2 → 3 of 3 | 0 → 3 | 4 of 6 → 4 of 5 |

The goals hold for all twelve together, **not for every single Reel**:

* All goals at once are met in 6 of 12 Reels (V3: 0). The one for cuts in 12 (V3: 5), the coverage of the cuts in 9
  (V3: 7), all those for movements in 7 (V3: 0).
* woodkid (ballet) still has no movement on the music. Of the 16 clips of the fixed pool few pass the director's checks,
  and none in the edit has a movement that is clear and fits an accent. Production chooses from more clips than this
  pool; whether that is enough there was not measured.
* One movement missed its accent clearly although the plan had it on it (115 ms, dexter_navy nightlife). The first
  run measured four of the six movements of this pair differently from an independent repetition: dark, flickering
  club pictures are at the limit of what can be measured.
* The musical loop is outside its limit in 9 of 12 Reels with V4 and in 8 with V3. That is a matter of the song part, not
  of the movements; it is the most frequent violation left.
* The dark frames in dexter_navy (nightlife, 187 with V3, 133 with V4) are dark club scenes of the archive.
* Better numbers do not prove a better film, and the owner's blind comparison did not show one either.

### The owner's blind comparison: 6 to 6

The owner saw all twelve pairs of the **first run** as A and B without knowing which was which (`sync_v4_pairs.py page`):
same songs, same places in them, nearly the same clips, but without the settings of the production. They chose one of
each: **six times V4, six times V3**, no ties (`votes`, exact two-sided p = 1.0). A preference would have needed 10 of
12. Every director has one of each. The videos of the second run were not voted on.

* **V4 hits its own accents more exactly, and the owner does not visibly prefer it.** Twelve pairs cannot rule out a small
  preference in either direction (95 % interval for V4: 21 to 79 %).
* The measured values do not predict the choice. Of the ten pairs in which V4 had more measured movements on the music,
  V4 was chosen in four; of the eight with more cuts on the beat, in four. The version with the larger share of visible
  movements on an accent was chosen in 9 of 12 (p = 0.15). That is the best of six values looked at afterwards, so it is
  a question for later, not a result.
* **Pairs 13 to 30 are not made.** The assignment asked for 30; the owner decided on 27 December 2026 to stop at twelve.
  V4 would have to win 15 of the other 18 for a preference. The goal of 30 pairs is therefore not met, on purpose.
* V4 stays on: it meets the technical goals over all twelve pairs, is not worse with any other detector beyond chance, and
  nothing speaks for going back.

An earlier start of the same day lost six of the twelve pairs without saying so: the processes ended within seconds. The
most likely reason is a compiler cache that two parallel first starts shared; since every start has its own, all 24
productions came through, twice. A pair that is missing is now named in the report and turns the run red. Production
starts one Reel at a time and is not affected.

## A small zoom on the beat (`beat_zoom.py`)

Many clips have no movement that fits the music. With V4 on such a shot now moves by itself: within two
frames the picture grows by 7 % (woodkid and anthony_mandler: 5 %), centred on an accent people hear,
and eases back within 0.45 s.

| Rule | Value |
|---|---|
| Only in shots without a movement on the music and without an effect of the V3 engine | |
| Distance to the cuts | at least 0.25 s after the first; at rest again before the next, so the loop seam and dissolves stay |
| In a break | none |
| Per shot | one; two from 2.6 s on, at least 1.2 s apart |
| Which accent | the strongest one heard |
| In a running comparison | the one-scene test and the hook variants: none; the opening test: none in the first shot, in both arms |

The edit decides it as the last step (`edit._beat_zooms`), it is part of the locked plan (`EditPlan.beat`), and the
renderer only draws it.

It is measured in the finished file by the growth of the picture (`beat_zoom.measure`), reported as
`beat_zoom` and shown in the mail. **It does not count as a movement of the clip:** the motion check
and its limits in `validation.py` are unchanged, and a Reel without any movement still fails it.

Planned movements are also kept more often. The ending and the loop format exchange clips after the
planning; of two nearly equal clips (0.05) they now take the one whose shot has no movement on the music.

Results on the same six Reels with real private clips, synthetic songs (26 December, V4 before → with the zoom):

| Director | Shots with a movement on the music | … or a zoom on the beat | Zooms planned → told apart in the file | Largest distance |
|---|---|---|---|---|
| dexter_navy | 1 of 9 | 6 of 9 | 5 → 2 | 15 ms |
| woodkid | 2 of 6 | 6 of 6 | 7 → 2 | 20 ms |
| anthony_mandler | 2 of 10 | 10 of 10 | 8 → 6 | 53 ms |
| diamond_visuals | 3 of 16 | 9 of 16 | 6 → 6 | 21 ms |
| sport | 2 of 11 | 8 of 11 | 6 → 6 | 19 ms |
| visual_sampling | 6 of 16 | 13 of 16 | 7 → 7 | 20 ms |
| **all** | 16 of 68 | 52 of 68 | 39 → 29 | |

* Every zoom that can be told apart lies within 80 ms. The others lie in pictures of a shaking camera and
  count as not measured. Control: at the same places in the Reels made before, without a zoom, the
  measurement finds one in 39.
* The cuts, the loop seam and the result of every check in `validation.py` are as before.
* Movements of the clips: 18 of 18 measured, 17 within 80 ms (before: 18). The one is a boxing scene
  without a zoom: 15 ms beside in the Reel, 112 ms after the compression for the test mail, where
  a second punch right behind it is picked.

## Switch on, switch off, take back

* **On:** repository variable `CARLECOOL_SYNC_V4` = `on`. It applies from the next run.
* **Off:** set it to `off` or delete it. The next Reel is made as before; nothing has to be
  repaired and no stored data has to be changed.
* **Take the code back:** this work is one squash commit. "Revert" on its pull request undoes it.
* With the switch off the renderer gives the same result as before this change (checked with the
  same inputs: same cuts, same clips, same frames).

