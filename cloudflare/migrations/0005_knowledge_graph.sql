CREATE TABLE IF NOT EXISTS knowledge_graph_revisions (
  release_id TEXT NOT NULL REFERENCES knowledge_releases(id),
  revision TEXT NOT NULL,
  edge_count INTEGER NOT NULL CHECK(edge_count BETWEEN 1 AND 64),
  ready INTEGER NOT NULL DEFAULT 0 CHECK(ready IN (0,1)),
  PRIMARY KEY(release_id,revision)
);
CREATE TABLE IF NOT EXISTS knowledge_graph_edges (
  release_id TEXT NOT NULL,
  revision TEXT NOT NULL,
  edge_id TEXT NOT NULL,
  from_aliases TEXT NOT NULL,
  predicate TEXT NOT NULL,
  to_aliases TEXT NOT NULL,
  chunk_id TEXT NOT NULL,
  PRIMARY KEY(release_id,revision,edge_id),
  FOREIGN KEY(release_id,revision) REFERENCES knowledge_graph_revisions(release_id,revision),
  FOREIGN KEY(release_id,chunk_id) REFERENCES knowledge_membership(release_id,chunk_id)
);
CREATE TABLE IF NOT EXISTS knowledge_graph_active (
  release_id TEXT PRIMARY KEY,
  revision TEXT NOT NULL,
  FOREIGN KEY(release_id,revision) REFERENCES knowledge_graph_revisions(release_id,revision)
);
