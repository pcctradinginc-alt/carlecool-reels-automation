# Creative Engine V3 — visual sampling

Pictures are treated like samples: repeated, reversed, frozen, set side by side and joined by
measured shape matches. Only the duos whose `editing_grammar.techniques` list a technique use it;
visual_sampling may use five, on at most 50 % of its shots.

## Implemented (`carlecool/sampling.py`)

| Technique | Rendering | Condition (plan) | Verified after render |
|---|---|---|---|
| stutter | `loop=R:size=S:start=K` after grade/grain, R = 1–3 adaptive | a beat with room for the repeats, movement in the clip | repeated frames found in the decoded part |
| freeze | `trim + tpad=clone` | a musical pause (low beat energy) within the last 0.8 s of the shot; without one a strong hit (≥ 115 % of the median beat energy, or a snare on a normal beat) 0.2–0.6 s before its end. Never the climax, on a hit never a shot whose movement is on the music. `freeze_flash` adds a 4-frame flash, counted in the cap on special transitions | held frames found |
| step_print | `tmix=3`, `framestep=3`: each blurred picture shown three times | dark (luma ≤ 0.45), moving shot of at least 0.7 s, no movement on the music | held and stepping frames found |
| impact_ramp | `setpts` before `fps`: real time, half speed from the hit on | strong hit on a movement, at least 47 different pictures a second after it (`look.distinct_fps`; the file's own rate is not enough: 289 of the archive's 585 clips at 47 fps or more only repeat pictures) | frames after the hit compared with the source at half speed and in real time |
| reverse | `trim=end_frame,reverse` | clip with clear global movement, not an anchored shot | sign of the global shift flips against the source |
| split_screen | overlay of a partner clip | two clips with movement | **not verified** (no check implemented) |
| match_cut | shot order (`match_order`) | descriptor similarity of the last frame / next first frame | `measure_matches` on the output |

Image descriptors (`vision.py`): Hu moments of the main shape, Hough circles, centroid, Lab
colour, edge orientation. Sanity check: circle vs circle in another colour 0.81, circle vs
square 0.47, circle vs bars 0.21. Two moments of the same clip score 0 (a jump cut, not a match).

Which technique chooses first rotates from Reel to Reel (fixed per storyboard); with a budget of one
effect the first in the list used to win every time.

Every effect chain ends with `fps`: `setpts` forgets the frame rate, and FFmpeg would then write 25 pictures a
second unless the output sets it.

Every rejection is counted with its reason (e.g. "no musical pause or strong hit in the shot ×4") and logged.

## Not implemented

- recursive zoom, rhythmic collage (`skipped: "not implemented in this version"`)
- infinite loop as a sampling effect (the `impossible_loop` *format* exists), object transformation.

## Measured

Smoke runs: stutter rendered and verified in visual_sampling and sport Reels; freeze, reverse
and stutter verified on real FFmpeg renders in `tests/test_creative_engine_v3.py`. Match cuts on
the synthetic material: planned in one run, but 0 measured matches in others (too little shape
variety in two synthetic clips). Not measured on real footage.
