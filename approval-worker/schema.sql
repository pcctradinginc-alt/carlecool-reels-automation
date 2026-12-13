-- A single reviewed issue may be confirmed or discarded only once.
-- Atomic INSERT OR IGNORE prevents links for competing targets being used.
CREATE TABLE IF NOT EXISTS used_approvals (
  issue INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL,
  sha256 TEXT NOT NULL,
  action TEXT NOT NULL CHECK(action IN ('instagram','tiktok','both','discard')),
  created_at INTEGER NOT NULL
);

-- Song clicks (audit, 13 Dec): aggregated per day, platform and optional track only.
-- No IP address, user agent, cookie or referrer is stored.
CREATE TABLE IF NOT EXISTS song_clicks (
  day TEXT NOT NULL,
  platform TEXT NOT NULL CHECK(platform IN ('tt','ig','yt','bio')),
  track TEXT NOT NULL DEFAULT '',
  clicks INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(day, platform, track)
);
