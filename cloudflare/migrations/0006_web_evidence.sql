-- Retrieved public documentation, separate from versioned curated knowledge.
-- Store only evidence, never raw questions or generated answers.
CREATE TABLE IF NOT EXISTS web_evidence (
  url TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  heading TEXT NOT NULL,
  content TEXT NOT NULL,
  fetched_at INTEGER NOT NULL
) WITHOUT ROWID;
