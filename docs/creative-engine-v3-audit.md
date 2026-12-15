# Creative Engine V3 — audit handover and traceability matrix

Branch `feature/carlecool-creative-engine-v3` from `main` 7368099. Not merged. Nothing published,
no real mail sent, no historical data changed, no new paid service or cloud service, approval path
(Cloudflare, GitHub, SHA-256) unchanged, licence and security checks unchanged.

Statuses: IMPLEMENTED_AND_VERIFIED (code in the production path + test or measured run),
IMPLEMENTED_NOT_FULLY_VERIFIED (in the path, only synthetic or partial evidence), PARTIAL (part of the
requirement), BLOCKED, NOT_IMPLEMENTED.

| # | Requirement (V3 brief) | Status | Code | Evidence |
|---|---|---|---|---|
| 1 | Six duos with validated v3 config | IMPLEMENTED_AND_VERIFIED | `directors/*.json`, `v3.validate`, start check in `main` | `test_every_duo_has_a_valid_v3_block…`, `test_invalid_v3_block_is_refused` |
| 2 | Every config parameter consumed | IMPLEMENTED_AND_VERIFIED | `v3.CONSUMERS` | `test_every_v3_key_is_read_by_the_function_the_map_names` (source check per key) |
| 3 | Duos produce different decisions | IMPLEMENTED_AND_VERIFIED | durations, techniques, formats, prompts | `test_duos_make_different_production_decisions`, smoke per duo |
| 4 | Visual sampling: stutter, reverse, freeze | IMPLEMENTED_AND_VERIFIED | `sampling.plan/filters/verify` | FFmpeg render tests; smoke: stutter verified |
| 5 | Split screen | IMPLEMENTED_NOT_FULLY_VERIFIED | `sampling.split_overlays` | planned + rendered; no post-render check |
| 6 | Match cuts by image analysis | IMPLEMENTED_NOT_FULLY_VERIFIED | `vision.py`, `sampling.match_order/measure_matches` | descriptor test, synthetic order test; 0 measured matches on synthetic smoke material |
| 7 | Recursive zoom, rhythmic collage, object transformation, infinite loop technique | NOT_IMPLEMENTED | — | logged as "not implemented in this version" |
| 8 | Global twist 20 %, logged | IMPLEMENTED_AND_VERIFIED | `twist.choose` | rate test over 500 draws (14–26 %), forced/declined types |
| 9 | Excerpt boundaries on downbeats | IMPLEMENTED_AND_VERIFIED (existing) | `analysis._hook_start`, `grid_length` | audio sweep: loop error ≤ 5.2 ms on straight grooves |
| 10 | Beat timing accurate | IMPLEMENTED_AND_VERIFIED (synthetic) | `analysis.attack_correction` | sweep: median 35–38 ms → ≤ 1 ms at 14 tempi; tests at 70/120/175 BPM |
| 11 | Tempo anomalies (swing, syncopation, breaks, intro, tempo change) | PARTIAL | octave fold, end-beat guard | swing 96 fails (480 ms loop error); syncopation follows off-beats; break/intro 16–21 ms |
| 12 | Extended audio event model, unified timebase | NOT_IMPLEMENTED | — | — |
| 13 | Intelligent excerpt selection + persistent song memory | PARTIAL (existing) | part scores, per-song length counts | no new V3 work |
| 14 | Length system 40/40/20, 6–9 / >9–13 / >13–20, duo ranges, requested vs achieved | IMPLEMENTED_AND_VERIFIED | `performance.choose_length`, reel facts, manifest | length tests incl. owner override |
| 15 | Story-first brief before footage search | IMPLEMENTED_AND_VERIFIED | `brief.make` in `_choose_style_and_theme` | brief test; smoke prints "Creative brief" before search |
| 16 | Role-based search, storyboard candidates | PARTIAL | three scored storyboards (existing) | search still theme-based |
| 17 | Two-stage motion analysis, 167 ms fix | IMPLEMENTED_AND_VERIFIED (existing) | `look.impulse_time`, `refine_impulse` | shared-definition test |
| 18 | Motion sync quality target (≥ 80 % within ±80 ms) | NOT MET | — | smoke 0.33–0.71 |
| 19 | Post-render validation, all listed metrics | IMPLEMENTED_AND_VERIFIED | `validation.measure/verdict` | synthetic MP4 test (cuts, A/V, black frames), smoke ×6 |
| 20 | Correction passes (max 2) | PARTIAL | part frame check + pad (`render`) | 4 corrections logged in smoke; no sync re-render |
| 21 | First-two-seconds engine | IMPLEMENTED_NOT_FULLY_VERIFIED | `opening.candidate_score/measure` | flag test; scores in smoke, no audience data |
| 22 | Loop states planned/rendered/measured/verified | IMPLEMENTED_AND_VERIFIED | `validation.measure` loop dict | smoke: loop error 0.0 ms ×6 |
| 23 | Footage library V3 metadata, source funnel | NOT_IMPLEMENTED (funnel counts existing) | — | — |
| 24 | Branding as experiment | PARTIAL | `branding.choose` | 2 of 6 variants implemented; default unchanged |
| 25 | Performance V3: baseline, modes, 70/30 | PARTIAL | `performance.learning_mode/applied_model` | baseline recomputed; mode tests; no new weighting/statistics |
| 26 | Owner feedback categories | NOT_IMPLEMENTED | — | — |
| 27 | Rotation: sport 17:17 fixed, 5 duos balanced, ≥ 35 days incl. DST | IMPLEMENTED_AND_VERIFIED (inactive) | `rotation.ORDER_V3`, `v3_from` | 35-day test across 28 Mar 2027; off until owner sets `v3_from` |
| 28 | Preview mail V3 | IMPLEMENTED_AND_VERIFIED | `review.v3_rows` | mail row test ("nicht gemessen"); no real mail sent |
| 29 | production_manifest.json, no URLs/tokens | IMPLEMENTED_AND_VERIFIED | `manifest.build/write` | field + no-URL test; smoke asserts |
| 30 | Ablation tests | NOT_IMPLEMENTED | — | — |
| 31 | Audio tests at listed BPMs | IMPLEMENTED_AND_VERIFIED (synthetic) | `scripts/audio_sweep.py` | table in audio doc |

## Defects found and fixed during V3

1. Beats 35–38 ms late (onset-envelope lag) → attack correction.
2. True 70 BPM doubled to 139.7 → fold at 65.
3. Squeezed end beats → loop error 120–158 ms at 80/92 BPM → own-grid length.
4. One-frame cut lead, tuned for the late beats → cuts 34–42 ms early after fix 1 → lead removed (`CUT_LEAD_FRAMES = 0`).
5. Short rendered parts (2 frames) → video 125 ms shorter than music → measured correction pass.
6. A/V end measured as 259 s (regex matched "bitrate") → fixed.
7. Effects before grain made stutter unverifiable → effects after grain.
8. Two moments of one clip scored as perfect match cut → same-clip pairs score 0.
9. `v3.CONSUMERS` named functions that did not exist → rewritten, now machine-checked.

## How to verify independently

```bash
python3 -m pytest -q                                   # full suite
python3 -m pytest -q tests/test_creative_engine_v3.py  # V3 only
SMOKE_DIRECTOR=all python3 scripts/offline_smoke.py    # six synthetic productions
python3 scripts/audio_sweep.py                         # beat / loop timing table
```

Open questions for the auditor: the 2-frame short parts (root cause), motion sync on real footage,
swing material, and whether "limited" Reels should still be mailed (current behaviour: yes, flagged).
