# Creative Engine V3 — audio and beat engine

## What changed

1. **Beats onto the audible attack** (`analysis.attack_correction`). librosa's onset envelope
   peaks after the hit; on synthetic clicks every beat was 35–38 ms late at all 14 tempi. Per
   beat the attack is searched on the percussive component's 1 ms envelope; the median shift is
   applied to all beats and a beat with its own clear attack moves onto it. No correction when
   fewer than 8 beats show a clear attack or the shifts scatter (IQR > 15 ms) — real songs with
   soft hits are left alone. Since 24 Dec a song with at least 100 measured beats and an IQR of up
   to 35 ms gets the common shift (no beat moves onto its own hit): all ten songs are 40–46 ms late,
   five of them were left uncorrected before. The kick onsets get the same shift (same envelope, same lag). The
   production log prints `Beat timing: …`, and `AudioFeatures.beat_correction_ms` keeps it.
2. **Octave fold at 65 BPM** instead of 70: a true 70 BPM track (tracked 69.85) was doubled.
3. **Irregular end beat**: the tracker squeezes the last beats of a track (80 BPM: 0.750 → 0.604 s);
   `grid_length` then uses the excerpt's own median beat spacing. Past the end of the beat grid it
   extends with that spacing as well, instead of the rounded tempo.

Excerpt boundaries stay on detected downbeats (existing `_hook_start`), the length on whole bars
inside the requested window.

## Measurement (`python scripts/audio_sweep.py`)

Synthetic signals with **known** beat times (kick on 1, hats on 2–4, 50 s), excerpt window
9–13 s. Beat error = distance of each true beat in the excerpt to the nearest detected beat. Loop
error = excerpt length minus the true length of the same number of bars from the true beat at
the start (local tempo). Synthetic only: says nothing about real mixes.

| Case | Detected BPM (after) | Beat error median before → after (ms) | Beat error max after (ms) | Loop error after (ms) |
|---|---|---|---|---|
| straight 70 | 69.8 | 35.5 → 0.4 | 1.2 | 0.3 |
| straight 80 | 80.7 | 35.5 → 0.6 | 1.6 | 5.0 |
| straight 90 | 89.1 | 36.0 → 1.0 | 1.9 | 0.3 |
| straight 92 | 92.3 | 36.5 → 0.5 | 1.3 | 5.2 |
| straight 96 | 95.7 | 34.4 → 0.6 | 1.3 | 0.0 |
| straight 100 | 99.4 | 35.7 → 0.4 | 1.1 | 1.0 |
| straight 110 | 112.3 | 37.9 → 0.3 | 1.2 | 0.1 |
| straight 120 | 117.5 | 37.3 → 0.8 | 1.5 | 1.0 |
| straight 128 | 129.2 | 38.4 → 0.8 | 1.9 | 0.0 |
| straight 140 | 143.6 | 36.4 → 0.6 | 1.6 | 0.3 |
| straight 144 | 143.6 | 32.8 → 0.6 | 1.4 | 0.0 |
| straight 150 | 152.0 | 36.3 → 0.4 | 1.1 | 0.0 |
| straight 160 | 161.5 | 37.1 → 0.3 | 1.0 | 0.0 |
| straight 175 | 172.3 | 37.9 → 0.8 | 1.9 | 0.4 |
| swing 96 | 112.3 | 118.1 → 105.3 | 242.7 | 480.0 |
| half-time feel 140 | 143.6 | 36.4 → 0.6 | 1.6 | 0.3 |
| weak percussion 120 | 123.0 | 30.6 → 30.6 | 51.5 | 5.0 |
| 4 s silent intro 110 | 112.3 | 40.6 → 1.0 | 1.9 | 21.1 |
| break 20–26 s 128 | 129.2 | 35.8 → 0.7 | 15.5 | 16.0 |
| syncopated 100 | 99.4 | 262.2 → 299.6 | 300.6 | 10.0 |
| tempo change 120→126 at 25 s | 123.0 | 36.9 → 0.4 | 1.0 | 0.6 |

### Reading the table honestly

- Straight grooves at 70–175 BPM: median beat error ≤ 1 ms (was 35–38 ms); loop error ≤ 5.2 ms.
- **Correction (Sync V4, 23 Dec 2026):** this table used to show a max beat error of 120–625 ms
  in nine cases, explained as missed or added beats. That was a fault of the sweep: it counted
  the beat exactly ON the excerpt end, which is the first beat of the next repeat and is left
  out of `AudioFeatures.beats` on purpose. Without it the max is ≤ 2 ms for every straight tempo.
  No beat was missing. The position of the end is what the loop error measures.
- **Swing 96**: tempo tracked at 112 BPM, loop error 480 ms — **fails**.
- **Syncopated 100**: beats follow the audible off-beat hits (≈ 300 ms from the notated grid) —
  musically defensible, but not the notated grid.
- **Weak percussion**: correction not applied (attacks below the noise criterion), stays 30.6 ms late.
- **4 s silent intro, break**: loop error 21 / 16 ms (above one frame).
- **Tempo change 120→126**: the excerpt lies after the change; loop error 0.6 ms.

## Not implemented (V3 brief)

- The extended event model `{time_s, event_type, strength, confidence, detector, source}`
  — events stay as separate tuples (beats, downbeats, kicks, snares, hats).
- A unified timebase object; times are seconds relative to the excerpt start, frames via FPS.
- New excerpt candidate search and a new persistent song memory beyond the existing per-song
  length counts ("this song so far") and part scores.
