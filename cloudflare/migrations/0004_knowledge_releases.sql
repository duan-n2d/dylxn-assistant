CREATE TABLE IF NOT EXISTS knowledge_releases (
  id TEXT PRIMARY KEY,
  manifest_sha TEXT NOT NULL,
  namespace TEXT NOT NULL UNIQUE,
  expected_count INTEGER NOT NULL CHECK(expected_count > 0),
  status TEXT NOT NULL DEFAULT 'staged' CHECK(status IN ('staged','verified')),
  created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  verified_at TEXT
);
CREATE TABLE IF NOT EXISTS knowledge_membership (
  release_id TEXT NOT NULL REFERENCES knowledge_releases(id),
  chunk_id TEXT NOT NULL,
  PRIMARY KEY(release_id,chunk_id)
);
CREATE TABLE IF NOT EXISTS knowledge_pointer (
  singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
  active_release TEXT NOT NULL REFERENCES knowledge_releases(id),
  previous_release TEXT REFERENCES knowledge_releases(id),
  activated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
