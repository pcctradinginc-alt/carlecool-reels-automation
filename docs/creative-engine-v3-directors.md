# Creative Engine V3 — the six director duos

| ID | Duo | Identity | Duration | Sampling techniques | Formats |
|---|---|---|---|---|---|
| dexter_navy | Dexter Navy × Gordon von Steiner | YOUTH CULTURE | 8–14 s | freeze (with photo flash), step_print, match_cut | loop .4 / sync .6 |
| woodkid | Woodkid × Fleur Fortuné | EPIC DREAMS | 10–18 s | reverse, match_cut | .5 / .5 |
| anthony_mandler | Anthony Mandler × Ringan Ledwidge | CINEMATIC STORIES | 12–20 s | match_cut | loop .6 / sync .4 |
| diamond_visuals | Diamond Visuals × Pietro Biz Biasia × Tyrus | STREET EDITORIAL | 8–16 s | match_cut, freeze, split_screen, stutter | .35 / .65 |
| sport | Sport × Kim Gehrig | HUMAN ENERGY | 7–15 s | freeze, reverse, impact_ramp | unfinished .4 / loop .3 / sync .3 |
| visual_sampling | François Rousselet × Oscar Hudson | VISUAL SAMPLING | 6–13 s | stutter, reverse, freeze, match_cut, split_screen (≤ 50 % of shots) | .5 / .5 |

The names describe a creative direction for internal planning. No work of these people is
copied, and none of their names appears in the published Reel.

## The v3 block

25 required keys (`v3.REQUIRED`). `v3.validate` refuses unknown techniques, twists, openings,
loop types, branding variants, format weights that do not sum to 1, a duration outside 6–20 s,
a palette that does not point at the v2 grade tables, unknown performance-memory dimensions and a
non-boolean `motion_sync.required`. The production start check runs it for every duo.

`v3.CONSUMERS` names, for every key, the functions that read it; the test
`test_every_v3_key_is_read_by_the_function_the_map_names` imports each function and checks that
its source reads the key. Keys and readers:

| Key | Read by |
|---|---|
| duration | `v3.duration`, `performance.choose_length` |
| narrative_direction | `v3.format_weights` → `formats.choose`; `brief.make` |
| editing_grammar | `v3.techniques`, `sampling.plan` (max share) |
| creative_twist | `twist.choose` |
| branding | `branding.choose` |
| quality_gate, motion_sync | `validation.verdict` |
| footage_strategy, camera_language | `v3.wanted_prompts` → CLIP wanted list |
| negative_rules | `v3.negative_prompts` → CLIP unwanted list |
| hook_strategy | `brief.make`, `opening.measure` |
| performance_memory | `v3.validate`, `manifest.performance_group` |
| color_palette | `v3.validate` (the palette itself stays the v2 grade tables) |
| others (identity, references, story, payoff, loop, fallback …) | `brief.make`, mail, manifest |

## Rotation

Sport stays fixed at 17:17. Once the owner sets `v3_from` in `data/rotation.json`, the four
other slots rotate through the five other duos: `ORDER_V3[(days·4 + slot) % 5]`. Over any
35 days each duo gets 28 slots, 7 per slot position, and every day has 4 different duos (test
across the CET→CEST change on 28 Mar 2027). Until `v3_from` is set nothing changes.


## Owner programme, 22 December 2026

See [16 editorial worlds](director-theme-worlds.md) for the current full reference names and grouped programme. Existing motif IDs and material gates remain the rendering contract.
