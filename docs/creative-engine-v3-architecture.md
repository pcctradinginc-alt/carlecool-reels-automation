# Creative Engine V3 — architecture

V3 adds a validated `v3` block to every director file and a set of small modules that read it.
Nothing is published by V3; the existing approval (Cloudflare worker, GitHub, SHA-256 check) is
unchanged.

## Order of a production (carlecool/main.py)

Which module decides what since 27 Dec 2026: [architecture.md](architecture.md).

1. `_choose_song` — song, excerpt and **length window** (`performance.choose_length(..., director=)`:
   the length plan intersected with the duo's `duration`). Start check validates all v3 blocks.
2. `_choose_style_and_theme` — **story first**: format (`formats.choose` with the duo's weights),
   twist (`twist.choose`), branding (`branding.choose`) and the **creative brief** (`brief.make`)
   are decided *before* the footage search. The brief is printed and stored.
3. Search — the duo's `camera_language` + `footage_strategy.prompts` join the CLIP wanted list,
   `negative_rules` the unwanted list (`stylegate`).
4. `_render` → `render.render_reel(v3_director=..., twist=...)` → `edit.plan_edit` (the plan):
   three storyboards measured, the opening on its first frame (`opening.candidate_score`), one chosen by
   `critic.choose` ([scores.md](scores.md)) →
   frame-exact cuts → **match-cut ordering** (`sampling.match_order`, image descriptors) →
   motion alignment → format → loop seal → **sampling plan** (`sampling.plan`) → locked `EditPlan` → per-shot FFmpeg
   (effects after grain) → **part frame check / correction pass** → join → audio mux →
   **post-render validation** (`reel_check.check`: `validation.measure`, `opening.measure`, `sampling.measure_matches`).
5. `_write_metadata` — reel facts (requested vs achieved length, learning, twist, branding,
   verdict), `creative_brief`, then `output/production_manifest.json` (`manifest.write`, git-ignored).

## New modules

| Module | Role |
|---|---|
| `v3.py` | schema, defaults, `validate`, `CONSUMERS` (key → reading functions, checked by tests) |
| `vision.py` | image descriptors (Hu moments, circles, centroid, Lab colour, edge orientation) |
| `sampling.py` | stutter / reverse / freeze / split screen / match cut: plan, filters, verify |
| `twist.py` | 20 % twist draw, realisable types only |
| `validation.py` | post-render measurements and verdict |
| `opening.py` | first-two-seconds score and flags |
| `brief.py` | the creative brief |
| `branding.py` | branding variant (owner default: early signature) |
| `manifest.py` | production_manifest.json (no URLs, no tokens) |

Modes: `CARLECOOL_LEARNING` (off / report_only default / controlled_application),
`CARLECOOL_TWIST`, `CARLECOOL_BRANDING`, `CARLECOOL_LENGTH`; rotation via `data/rotation.json`
`v3_from` (null = V3 rotation off).
