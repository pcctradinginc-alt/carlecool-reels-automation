# Creative Directors

Each file here is one Creative Director: everything that makes its Reels.

| Field | What it steers |
|---|---|
| `label`, `summary` | Name in the review mail / log, short description |
| `active`, `order` | Takes part in the rotation (overridden by the repo variable `CARLECOOL_DIRECTORS`, e.g. `lana,night`) |
| `world`, `variant` | Shared base (reference images, cover detection); `variant: "night"` turns on the night checks (no daylight clips, night grade) |
| `references` | Reference image profile in `data/style-refs/<name>.json` |
| `pace` | Cut pace when the owner left it at "medium" |
| `themes` | One theme per Reel: Coverr search `words` (≤ 2 words), signature `roles`, max. `archive` films, text `lines`, `music` profile |
| `search` | Fallback search words without a theme |
| `roles` | Search words per signature role (woman, friends, flag, car, …) |
| `wanted` | Image descriptions the style gate looks for (CLIP) |
| `look` | Editing language: dissolves, slow motion, light leaks, B/W share of Reels, chromatic aberration, step-printing, … |
| `grade` | FFmpeg colour grade after the cover LUT |
| `weights` | Search-lane weights |
| `fx` | Reach effects: opening push, camera drift, flash cuts |
| `hook_lines` | Fallback text lines |

## Creative Director System V2 (13 Dec 2026)

Active: `dexter_navy`, `woodkid`, `anthony_mandler`, `diamond_visuals`, `sport` (`lana` / `night` retired, kept
for history). Their files add a `v2` block: identity, references, emotions, palette policy,
`bildwelten` (palette hex, base colour, grade, B/W range, search extras), `cut` (avg / min /
max shot, slow-motion, B/W, archive, people and emotion shares, sync grid), `transitions`
(allowed kinds, specials per 20 s), `dramaturgy` (opening / payoff / ending), `music`,
`scoring` (8 weights, sum 100) and optional `quality_floor`. Every V2 theme has `topics`,
`require` and `exclusive` for the binding theme rule (`data/topic-vocabulary.json`).
`python -c "from carlecool import direction; print(direction.validate('woodkid'))"` checks a
file; the daily run refuses an invalid profile. Rotation and slots: `carlecool/rotation.py`.
Full documentation: `docs/creative-director-v2.md`.

**New director:** copy `lana.json`, change `name` and the fields, commit. Start a test run with
style = the new name. Add it to the rotation with `"active": true` or the variable `CARLECOOL_DIRECTORS`.

Global rules stay in code and apply to every director: no AI clips, women only, no couples,
no nudity, no brand logos, the owner's clip blocklist (`data/blocked-clips.json`), US flag and
classic car in every Reel.


### Editorial worlds (22 Dec 2026)

`theme_groups` partitions the automatic motifs of each active director into the 16 owner-facing worlds. See [the programme](../docs/director-theme-worlds.md). The regular selector chooses an available world and then a precise motif. Manual inputs may specify either a world ID or a concrete motif; the stable motif ID remains in history, material selection and feedback. Reference names are internal creative labels, not actual filmmaker credits.
