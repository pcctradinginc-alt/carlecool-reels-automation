# Audit remediation 2 December 2026

Baseline: issue #73 (sleepwell, Lana/Hamptons, 15.6 s). This is a fixed owner preference reference, not a measured universal quality standard. See data/favourites.json and docs/validation.md.

- CLI persistence failures are non-zero; helper order is guarded by regression tests.
- Library selection reports each exclusion reason and penalizes whole-reel feedback rather than banning clips. Cache residency is distinct from catalogue size. The builder may rediscover evicted IDs via the original provider search and re-run its checks. No arbitrary URL download, fake entries or rights bypass.
- Target 3,000 catalogue entries, minimum milestone 1,500, reached only by real provider searches and analysis. Cache remains bounded. A catalogue entry is not human approval or definitive clearance for promotional use.
- Blind comparisons use identical input hashes and independent A/B assignment. Record ratings before revealing the key; test multiple songs and both directors. No superiority is claimed until rated.
- Bootstrap intervals with a multiple-comparison correction are descriptive associations, not causal evidence. Do not equate publication with artistic quality.
- Human storytelling remains experimental; temporal event classification and personal/privacy rights require validation. Optional unproven components should be disabled through existing switches rather than deleted without ablation evidence.

## Experimental controls

`CARLECOOL_HUMAN_ARC=on` enables same-clip setup/payoff edge scoring; unknown or staged-looking results are not considered. It is an opt-in experimental heuristic and does not establish a real story or authenticity. Automatic critic re-edits default off; `CARLECOOL_EXPERIMENTAL_REEDIT=on` restores at most two retries. The final technical gate remains mandatory. Analytics collapse repeated tracks before estimating uncertainty. Missing track IDs are still treated as distinct posts, so observational results must remain provisional.

Catalogue and provider-ledger writes re-merge the latest remote data on each optimistic-lock conflict, rather than overwriting a concurrent update. Production performance steering defaults off (`CARLECOOL_PERFORMANCE_APPLY=on` is explicit opt-in after validation). Cache restoration is bounded to two matching Coverr/Pexels IDs per builder run; the ordinary provider API and existing quality gates still apply. New clips have source/licence provenance; this is not a legal clearance for all uses. The builder uses the existing optional Pexels credential, caps admissions at eight across sources, and is scheduled four times per day. Missing semantic reference scores are not accepted as verified builder footage. No paid API was added; catalogue growth depends on real eligible material and available provider budgets.

## Fixed benchmark and blinded validation

The actual #73 production run was 46032138235, source commit f0a3e71338c20b80c8872fcfa7cab5d4284d2c13. Its original MP4 SHA-256 and track ID are pinned in data/favourites.json; the media remains private. The comparison workflow defaults to that exact source commit. The matched-input comparison is a render comparison, not a byte-identical reconstruction of #73. `blind_evaluation.summarize` reports a two-sided exact sign test on explicit A/B choices for at least 12 distinct songs, with ties reported separately. It never creates or assumes votes, and a significant result is evidence of preference for the tested versions only.
