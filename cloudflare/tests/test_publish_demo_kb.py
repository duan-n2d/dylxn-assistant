"""Local SQLite and fake Vectorize tests for the release control plane."""
import json
import runpy
import sqlite3
import tempfile
import unittest
from pathlib import Path

root=Path(__file__).resolve().parents[1]
A='kb-'+('a'*16)
B='kb-'+('b'*16)

class KnowledgeRelease(unittest.TestCase):
    def setUp(self):
        self.code=runpy.run_path(str(root/'eval/publish-demo-kb.py'))
        self.g=self.code['activate'].__globals__
        self.db=sqlite3.connect(':memory:')
        self.db.row_factory=sqlite3.Row
        for f in ['0001_init.sql','0004_knowledge_releases.sql']:
            self.db.executescript((root/'migrations'/f).read_text(encoding='utf-8-sig'))
        self.rows={}
        self.g['execute']=self.execute
        self.g['index']='/vector'
        self.g['api']=self.api
        self.missing=set()
        for rel,chunk in [(A,'row-a'),(B,'row-b')]:
            row=(chunk,chunk+'.md',chunk,'',chunk+' content','{}')
            self.db.execute('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)',row)
            self.db.execute('INSERT INTO knowledge_releases(id,namespace,manifest_sha,expected_count) VALUES (?,?,?,?)',(rel,rel,self.g['digest']([row]),1))
            self.db.execute('INSERT INTO knowledge_membership VALUES(?,?)',(rel,chunk))
            vid=self.g['vector_id'](rel,chunk)
            self.rows[vid]={'id':vid,'namespace':rel,'values':[0]*1024,'metadata':{'chunk_id':chunk}}
    def execute(self,sql,params=()):
        cur=self.db.execute(sql,params)
        return {'results':[dict(row) for row in cur.fetchall()],'meta':{'changes':cur.rowcount}}
    def api(self,path,payload,content_type='application/json'):
        if path=='/vector/get_by_ids':
            return [self.rows[x] for x in payload['ids'] if x in self.rows and x not in self.missing]
        if path.startswith('/ai/run/'):
            return {'data':[[0]*1024 for _ in payload['text']]}
        if path=='/vector/upsert':
            self.assertEqual(content_type,'application/x-ndjson')
            for line in payload.splitlines():
                row=json.loads(line)
                self.rows[row['id']]=row
            return {'mutationId':'local-mutation'}
        self.fail('Unexpected mock API path: '+path)
    def backfill(self,*releases):
        for release in releases:
            self.g['backfill_search'](release)
    def test_pairing_and_rollback(self):
        self.backfill(A,B)
        self.g['activate'](A,allow_initialize=True)
        self.g['activate'](B)
        self.assertEqual(self.g['pointer']()[0],{'active_release':B,'previous_release':A})
        self.g['activate'](A,expected_current=B)
        self.assertEqual(self.g['pointer']()[0],{'active_release':A,'previous_release':B})
    def test_missing_vectors_cannot_change_pointer(self):
        self.backfill(A,B)
        self.g['activate'](A,allow_initialize=True)
        self.missing.add(self.g['vector_id'](B,'row-b'))
        with self.assertRaisesRegex(RuntimeError,'not ready'):
            self.g['activate'](B)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
    def test_wrong_namespace_or_text_cannot_change_pointer(self):
        self.backfill(A,B)
        self.g['activate'](A,allow_initialize=True)
        self.rows[self.g['vector_id'](B,'row-b')]['namespace']=A
        with self.assertRaises(AssertionError):
            self.g['activate'](B)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
        self.db.execute("UPDATE chunks_fts SET content='changed' WHERE chunk_id='row-b'")
        with self.assertRaisesRegex(AssertionError,'manifest mismatch'):
            self.g['activate'](B)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
    def test_stale_expected_pointer_does_not_overwrite(self):
        self.backfill(A,B)
        self.g['activate'](A,allow_initialize=True)
        with self.assertRaisesRegex(AssertionError,'Active version changed'):
            self.g['activate'](B,expected_current=B)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
    def test_backfill_is_idempotent_and_leaves_the_active_pointer_untouched(self):
        self.backfill(A)
        self.g['activate'](A,allow_initialize=True)
        table=self.g['search_table'](A)
        before=self.db.execute(f'SELECT rowid,content FROM {table}').fetchall()
        self.backfill(A,A)
        self.assertEqual(self.db.execute(f'SELECT rowid,content FROM {table}').fetchall(),before)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM chunks_fts').fetchone()[0],2)
    def test_missing_or_corrupt_search_table_cannot_change_pointer(self):
        self.backfill(A)
        self.g['activate'](A,allow_initialize=True)
        with self.assertRaisesRegex(AssertionError,'backfill-search'):
            self.g['activate'](B)
        table=self.g['search_table'](B)
        self.backfill(B)
        self.db.execute(f'UPDATE {table} SET content=?',('wrong',))
        with self.assertRaisesRegex(AssertionError,'Isolated FTS5 manifest mismatch'):
            self.g['activate'](B)
        # Filling a corrupted release neither hides the fault nor replaces rows.
        with self.assertRaisesRegex(AssertionError,'Isolated FTS5 manifest mismatch'):
            self.backfill(B)
        self.assertEqual(self.db.execute(f'SELECT content FROM {table}').fetchone()[0],'wrong')
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
    def test_staging_new_corpus_cannot_change_active_bm25_scores(self):
        self.backfill(A)
        self.g['activate'](A,allow_initialize=True)
        table=self.g['search_table'](A)
        sql=f'SELECT chunk_id,bm25({table}) AS score FROM {table} WHERE {table} MATCH ? ORDER BY score'
        before=self.db.execute(sql,('content',)).fetchall()
        new_rows=[
            (f'new-{i}',f'new-{i}.md',f'New {i}','','content '*40,'{}')
            for i in range(5)
        ]
        release=self.g['stage'](new_rows)
        self.g['verify'](release)
        self.assertEqual(self.db.execute(sql,('content',)).fetchall(),before)
        self.assertEqual(self.g['pointer']()[0]['active_release'],A)
        staged=self.g['search_table'](release)
        self.assertEqual(self.db.execute(f'SELECT COUNT(*) FROM {staged}').fetchone()[0],5)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM chunks_fts').fetchone()[0],7)
    def test_normal_table_cannot_pass_search_gate_even_with_exact_rows(self):
        table=self.g['search_table'](A)
        self.db.execute(f'CREATE TABLE {table} (chunk_id,source,title,heading,content,metadata)')
        self.db.execute(f'INSERT INTO {table} SELECT * FROM chunks_fts WHERE chunk_id=?',('row-a',))
        with self.assertRaisesRegex(AssertionError,'unexpected isolated FTS5'):
            self.g['activate'](A,allow_initialize=True)
        self.assertFalse(self.g['pointer']())
    def test_search_table_with_wrong_indexed_columns_cannot_pass_gate(self):
        table=self.g['search_table'](A)
        wrong_schema=self.g['fts_schema'].replace('metadata UNINDEXED','metadata')
        self.db.execute(f'CREATE VIRTUAL TABLE {table} USING fts5({wrong_schema})')
        self.db.execute(f'INSERT INTO {table} SELECT * FROM chunks_fts WHERE chunk_id=?',('row-a',))
        with self.assertRaisesRegex(AssertionError,'unexpected isolated FTS5'):
            self.g['activate'](A,allow_initialize=True)
        self.assertFalse(self.g['pointer']())
    def test_invalid_release_id_and_wrong_config_fail_before_network(self):
        with self.assertRaisesRegex(AssertionError,'Invalid knowledge release ID'):
            self.g['backfill_search']("kb-aaaaaaaaaaaaaaaa; DELETE FROM chunks_fts")
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'test-config.json'
            path.write_text('{"name":"dylxn-assistant"}',encoding='utf-8')
            with self.assertRaisesRegex(AssertionError,'Unexpected Worker target'):
                self.g['load_demo_config'](path)

if __name__=='__main__':
    unittest.main()
