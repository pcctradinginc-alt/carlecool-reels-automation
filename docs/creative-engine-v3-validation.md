# Creative Engine V3 — post-render validation

`validation.measure` decodes the finished MP4 and measures, per production:

| Metric | How |
|---|---|
| cut_sync_within_40/80/120ms, median/p90/max/signed bias | cuts found in the picture (frame difference) vs nearest beat/kick/downbeat |
| motion_sync_within_40/80/120ms … | impulses found at full frame rate in the finished file (`render.measure_sync`) |
| median / p90 / max / signed bias over all | cut + motion errors together |
| av_start_offset_ms, av_end_offset_ms | stream start times and durations (ffprobe, else FFmpeg showinfo) |
| loop_audio_error_ms | rendered length vs planned whole bars |
| coverage | matched cuts / planned cuts; motion unmeasurable share |
| black frames, unplanned frozen picture, clipping, unexpected silence | decoded frames, ebur128 / astats / silencedetect |

`verdict` uses the duo's `quality_gate` (cuts ±80 ms ≥ 90 %, motion ±80 ms ≥ 80 %, median ≤ 45 ms,
A/V and loop ≤ 1 frame). **A missing measurement is listed as "unmeasured", never counted as a
hit.** A duo with `motion_sync.required` is "limited" when no movement could be measured. The verdict
goes into the metadata, the mail ("nicht gemessen" for missing values) and the manifest. It does
not block the review mail: the owner decides.

## Correction passes

- **Implemented**: after each shot is rendered, its frame count is measured (`render.count_frames`).
  A part that came out short is padded with its last frame and logged (`Correction pass, shot N`).
  Found in the smoke runs: 2 frames missing on dissolve-tail shots — without the pass the whole video
  was 125 ms shorter than the music. Root cause of the missing frames not yet found.
- **Not implemented**: re-rendering a Reel to improve sync when the verdict is "limited" (the brief
  allows up to two passes).

## Measured — synthetic smoke productions (`SMOKE_DIRECTOR=all`, 15 Dec 2026, final branch state)

Synthetic tone + two synthetic clips (moving box, colour pattern), 270 × 480, 24 fps. **Not real
footage, not real music**: these numbers prove the measurement chain, not creative quality.

| Duo | Length | Cuts ±80 ms | Cut bias | Motion ±80 ms (n) | Median all | A/V end | Loop | Verdict |
|---|---|---|---|---|---|---|---|---|
| dexter_navy | 12.00 s | 1.0 | −0.3 ms | 0.33 (6) | 50 ms | 10.7 ms | 0.0 ms | limited |
| woodkid | 12.00 s | unmeasured (dissolves) | – | none measured | – | 10.7 ms | 0.0 ms | limited (motion required) |
| anthony_mandler | 12.00 s | unmeasured | – | – | – | 10.7 ms | 0.0 ms | ok (with unmeasured) |
| the_blaze | 12.00 s | unmeasured | – | – | – | 10.7 ms | 0.0 ms | ok (1 correction pass) |
| sport | 12.00 s | 1.0 | −0.1 ms | 0.71 (7) | 29 ms | 10.7 ms | 0.0 ms | limited |
| visual_sampling | 12.00 s | 1.0 | −0.2 ms | 0.56 (9) | 12 ms | 10.7 ms | 0.0 ms | limited; stutter verified |

A/V start offset 0.0 ms in all six. Smoke editions are random per run; earlier runs on this branch
gave other formats and lengths (e.g. visual_sampling 8.00 s very_short).

**Against the V3 targets**: cuts ±80 ms ≥ 90 % — met where measurable. Motion ±80 ms ≥ 80 % —
**not met** (0.33–0.71; single impulses 196–279 ms off on the synthetic box). Median ≤ 45 ms — met in
2 of 3 measurable runs (dexter 50 ms). A/V and loop ≤ 1 frame (41.7 ms) — met.

Before the cut fix (same branch, one frame cut lead left over from the old beat lag) the cut bias was
−34 to −42 ms; see the audit doc.
