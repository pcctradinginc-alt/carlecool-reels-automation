# Creative Engine V3 — performance learning

## Baseline

Recomputed from `data/performance.json` without changing it (see baseline doc): TikTok D2 n = 55,
median watch 2.06 s, 10.1 % watched; Instagram D2 n = 16, 3.75 s, 20.4 %. With 90 posts over
six duos no duo-level effect can be decided yet.

## Modes (`CARLECOOL_LEARNING`)

| Mode | Effect |
|---|---|
| `off` | no model, no report |
| `report_only` (**default**) | model computed and reported (mail, metadata), production unchanged |
| `controlled_application` | only **decided** entries (min. 30 posts, lift ≥ 15 %) are applied; 30 % of runs stay exploration (deterministic per run key) and are marked as such |

The learning state of every production is stored in reel facts and the manifest
(`learning_applied`). Platforms stay separate (the existing model keeps TikTok and Instagram apart).

## Length

Plan 40/40/20 over very_short 6–9 s / short > 9–13 s / narrative > 13–20 s, intersected with the
duo's range (at least 1 s overlap, else the duo range alone). The owner's `CARLECOOL_LENGTH`
wins. Requested window and achieved category are stored separately.

## Performance memory

Each duo names the dimensions its Reels are grouped by (`performance_memory.dimensions`), e.g.
visual_sampling: platform, track, director_version, format, technique, duration. The manifest
writes this production's values (`performance_group`).

## Not implemented

- A V3 analysis that groups measured performance by these dimensions and weights them.
- New controlled experiments and statistical tests beyond the existing decided-flag logic.
- Owner feedback categories (V3 brief) — the existing free-text owner feedback is unchanged.
