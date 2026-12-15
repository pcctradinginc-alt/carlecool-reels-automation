# Creative Engine V3 — storytelling, opening, loop, branding

## Story first

`main._choose_style_and_theme` decides format, twist, branding and the creative brief before the
footage search. `brief.make` fills: director and partner, identity, track and excerpt, theme,
creative concept (duo concept + reference + visual identity), narrative format, visual question,
opening action, development, payoff, resolution, loop concept, required shot roles and visual
events, musical anchors, continuity rules, twist, fallback concept. The brief goes into the
metadata, the mail and the manifest.

Not implemented: the brief does not yet steer the search phrases per shot role (search stays
theme-based), and there is no separate storyboard-candidate stage beyond the existing three
scored storyboards.

## Twist (20 %)

`twist.choose` draws with the duo's rate (0.2) from its allowed types and keeps only realisable
ones: time_reversal → reverse, repetition_with_variation → stutter, surprising_match_cut →
match cut, circular_narrative → impossible loop. Others are declined with the reason. Whether a
drawn twist was really rendered is logged (`realised`). Override: `CARLECOOL_TWIST`.

## First two seconds

The opening score (movement, first frame) is part of each storyboard's total (weight 0.2). After
the render `opening.measure` flags a black first frame, a static opening or an unreadable frame,
and names the opening strategy. The owner's signature stays in the first 2 s.

## Loop

States: planned → rendered → measured → verified. Measured: video/audio seam (`loop_seam`) and
the musical loop error (rendered length vs planned whole bars). Verified only when both are
within the gate.

## Branding

Default stays the owner decision (signature early). With `CARLECOOL_BRANDING=test` the run draws
between the implemented variants early_signature and end_title; integrated_title, corner_identity
and cover_branding fall back to the control.
