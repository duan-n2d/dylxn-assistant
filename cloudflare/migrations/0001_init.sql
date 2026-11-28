-- Keyword index (BM25). Vectors live in Vectorize; chunk_id links the two.
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  chunk_id UNINDEXED,
  source,
  title,
  heading,
  content,
  metadata UNINDEXED,
  tokenize = 'porter unicode61'
);
