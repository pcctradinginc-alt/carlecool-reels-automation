# Creative Engine V3 — baseline (before any V3 change)

Recorded on 15 Dec 2026 from `main` at commit `7368099` (story formats), before the branch
`feature/carlecool-creative-engine-v3` changed anything.

## Code

- Test suite on `main`: **910 passed**.
- Five active directors (v2): dexter_navy, woodkid, anthony_mandler, the_blaze, sport. Sport keeps 17:17.
- Length plan: very_short 6–9 s, short 9–13 s, narrative 13–24 s (V3 narrows narrative to 13–20 s).
- Measured beat timing (new sweep, `scripts/audio_sweep.py`, synthetic clicks): every detected beat
  **35–38 ms late** at all 14 tempi; loop error up to 158 ms (80 BPM) and 125 ms (92 BPM); a true
  70 BPM track was doubled to 139.7 BPM.

## Performance (recomputed from `data/performance.json`, D2 checkpoint, valid posts only)

| Platform | D2 n | Median watch time | Median share watched | Completion | Median views |
|---|---|---|---|---|---|
| TikTok | 55 | 2.06 s | 10.1 % | 0.9 % | 210 |
| Instagram | 16 | 3.75 s | 20.4 % | 0.0 % | 21.5 |

90 posts in the file, 85 with checkpoints. Recomputed with a read-only script; the historical
data were not changed. Too few posts per duo for any duo-level conclusion (see performance doc).
