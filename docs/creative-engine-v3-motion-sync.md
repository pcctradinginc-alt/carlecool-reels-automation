# Creative Engine V3 — motion sync

## Two stages (existing code, checked for V3)

1. **Coarse**: a 6 fps greyscale timeline per clip (`look.TIMELINE_FPS`); the strongest residual
   movement in a window gives a candidate impulse at `look.impulse_time(i)` — the *midpoint* of
   the frame pair, so general and sport sync use one definition. This removed the earlier
   ~167 ms difference between the two paths (test `test_one_timing_definition_for_frame_differences`).
2. **Fine**: `look.refine_impulse` decodes the clip around the candidate at full frame rate and
   moves the impulse to the exact frame (`edit_sync.py`, motion alignment).

## V3 additions

- The music side is now on the attack (≈ 36 ms earlier than before, see audio doc), so cuts and
  impulses aim at the audible hit, not at the onset envelope peak.
- Sampling anchors: a shot whose impulse is synced keeps it — a stutter there starts *at* the
  impulse, freeze and split only after it, reverse never (`sampling.plan(anchors=…)`).
- Post-render: motion errors are measured from the rendered file (`validation.measure`):
  within 40/80/120 ms, median, p90, max, signed bias, unmeasurable share.
- A duo with `motion_sync.required: true` (dexter_navy, woodkid, sport, visual_sampling) gets the
  verdict "limited" when no movement at all could be measured.

## Measured (synthetic smoke clips, `scripts/offline_smoke.py`)

See `creative-engine-v3-validation.md` for the per-duo table. On the synthetic moving-box clip
motion within ±80 ms reached **0.33–0.71** (single impulses up to 279 ms off) — **below the V3
target of ≥ 0.80**. The median over cuts and motion was 12–50 ms (target ≤ 45 ms). Real footage
has not been measured on this branch.

Cuts: until V3 every cut was pulled one frame early, which compensated the beat lag. With the
beats on the attack that lead put cuts 34–42 ms early; it is now 0 (`cinematic.CUT_LEAD_FRAMES`),
measured cut bias afterwards −0.1 to −0.3 ms.

## Not implemented

- Classified visual events (ball contact, landing, footfall): every impulse is a general movement peak.
- Automatic re-render passes to improve motion sync (the brief allows two); only the part-length
  correction exists (validation doc).

Sync V4 (movement grid, slow motion, checks after storyboard changes): `docs/sync-v4.md`.
