-- One owner. Neither client addresses nor supplied identities create rows.
CREATE TABLE IF NOT EXISTS owner_access (
  singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
  attempts INTEGER NOT NULL CHECK (attempts BETWEEN 0 AND 5),
  last_attempt INTEGER NOT NULL,
  session_digest TEXT,
  expires_at INTEGER
);
INSERT OR IGNORE INTO owner_access(singleton, attempts, last_attempt) VALUES (1, 0, 0);
