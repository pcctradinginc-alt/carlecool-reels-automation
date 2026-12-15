# Creative Engine V3 — migration and activation

The branch changes production code paths, but nothing that publishes. Activation is in steps,
each one an owner decision:

1. **Merge** the PR after review. From then on every production
   - validates the v3 blocks at start (a broken block stops the run before any download),
   - writes the creative brief, the V3 checks and `output/production_manifest.json`,
   - uses the duo length windows and the corrected beat timing,
   - may place sampling effects for the duos that allow them,
   - learning stays `report_only`.
2. **Rotation**: set `"v3_from": "YYYY-MM-DD"` in `data/rotation.json`. Before that date the old
   rotation (five v2 directors) runs unchanged in the scheduled slots; visual_sampling runs in a
   manual production with `CARLECOOL_STYLE=visual_sampling`, and a manual run with style "auto"
   may pick it as the least used active director.
3. **Learning**: `CARLECOOL_LEARNING=controlled_application` as a repository variable, only after
   decided entries exist.
4. **Branding test**: `CARLECOOL_BRANDING=test`.

Rollback: revert the merge commit; no data migration is involved. `data/performance.json` and
other historical data are not touched by V3.

Behaviour changes after merge that the owner should know:

- Beats and kicks sit ≈ 36 ms earlier (on the attack). Cut timing changes accordingly.
- Narrative length is 13–20 s (was up to 24 s).
- The review mail has a V3 block (duo, concept, length, music, sync, loop, twist, sampling,
  match cuts, first 2 s, experiment, technique); missing values read "nicht gemessen".
