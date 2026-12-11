# Sport editing references

The reference catalogue records the observed visual structure of seven screen
recordings. Each sport preview compares its edit decisions with the individual
reference checks in `reel_facts.sport_references`. These checks describe the
edit structure and do not rate visual likeness or detect the instant of contact
with a ball.

## Licensed footage packages

For footage cleared for edited social-media publication, use the existing
`assets/stock/manifest.json` intake and private object storage supported by
`s3_key`. Give the usable angles from the same game, session or sequence the
same optional `sport_session` value. Add at least five distinct shots and
include the venue, close details, decisive action and reaction. Keep the
original clearance and credits with the source record. A qualified package can
occupy the full cut. Replacing shots in review keeps the selected package.

Segments with the same archive item page may be grouped as a source film. A
source-film match does not establish that the camera angles show the same play.
When no group qualifies, the preview reports that it used a theme montage.

The public reference excerpts are short, silent MP4 files under
`assets/stock/sport-references/`. The manifest records the screen-recording
name, source interval, permitted use, and matching sports profile. The approved
excerpts become available to the render workflow when this branch is merged.
