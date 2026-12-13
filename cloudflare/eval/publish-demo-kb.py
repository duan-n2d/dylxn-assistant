"""Prepare, backfill, verify, activate or roll back Dylxn knowledge snapshots."""
import hashlib
import json
import re
import runpy
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

here=Path(__file__).resolve().parent
root=here.parent
old=runpy.run_path(str(here/'sync-demo-kb.py'))
embedding_model=old['EMBEDDING_MODEL']
require=old['require']

def load_demo_config(path):
    return old['require_demo_target'](old['read'](path))

def api(path,payload=None,content_type='application/json'):
    if payload is not None and not isinstance(payload,bytes): payload=old['byte'](payload)
    with urlopen(Request(base+path,payload,{'Authorization':'Bearer '+token,'Content-Type':content_type}),timeout=35) as res:
        data=json.load(res)
    if not data.get('success'): raise RuntimeError(data.get('errors',[]))
    return data['result']

def execute(sql,params=()):
    results=api(db,{'sql':sql,'params':list(params)})
    require(len(results)==1 and results[0]['success'],results)
    return results[0]

def query(sql,params=()): return execute(sql,params)['results']
cols='chunk_id,source,title,heading,content,metadata'
fts_schema="chunk_id UNINDEXED, source, title, heading, content, metadata UNINDEXED, tokenize = 'porter unicode61'"
def member_rows(release):
    return rows_tuple(query(f'SELECT {cols} FROM chunks_fts WHERE chunk_id IN (SELECT chunk_id FROM knowledge_membership WHERE release_id=?) ORDER BY chunk_id',(release,)))
def rows_tuple(data):
    return [tuple(x[key] for key in cols.split(',')) for x in data]

def digest(rows):
    data=['dylxn-kb-v1',embedding_model, sorted(rows)]
    return hashlib.sha256(old['byte'](data)).hexdigest()

def vector_id(release,chunk):
    return hashlib.sha256((release+'\n'+chunk).encode()).hexdigest()[:48]

def check_id(s):
    require(isinstance(s,str) and re.fullmatch(r'kb-[a-f0-9]{16}',s),'Invalid knowledge release ID')
    return s

def search_table(release):
    return 'kb_fts_'+check_id(release)[3:]

def info(release):
    rows=query('SELECT * FROM knowledge_releases WHERE id=?',(check_id(release),))
    require(len(rows)==1,'Unknown knowledge release: '+release)
    return rows[0]

def verify_rows(rows,meta,label):
    require(
        len(rows)==meta['expected_count'] and digest(rows)==meta['manifest_sha'],
        label+' manifest mismatch',
    )

def verify_search(release,meta=None):
    meta=meta or info(release)
    table=search_table(release)
    schema=query('SELECT sql FROM sqlite_master WHERE type=? AND name=?',('table',table))
    definition=schema[0]['sql'] if schema else ''
    match=re.match(
        r'^\s*CREATE\s+VIRTUAL\s+TABLE\b.*?\bUSING\s+fts5\s*\((.*)\)\s*;?\s*$',
        definition,
        re.I|re.S,
    )
    require(
        match and re.sub(r'\s+','',match[1]).casefold()==re.sub(r'\s+','',fts_schema).casefold(),
        'Missing or unexpected isolated FTS5 table; run backfill-search: '+table,
    )
    verify_rows(rows_tuple(query(f'SELECT {cols} FROM {table} ORDER BY chunk_id')),meta,'Isolated FTS5')

def backfill_search(release):
    """Copy a sealed manifest into its own FTS5 corpus, without replacing rows."""
    meta=info(release)
    verify_rows(member_rows(release),meta,'D1')
    table=search_table(release)
    execute(f'CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING fts5({fts_schema})')
    # A single statement is write-atomic and its NOT EXISTS makes retries safe.
    execute(f"""
        INSERT INTO {table} ({cols})
        SELECT c.chunk_id,c.source,c.title,c.heading,c.content,c.metadata
        FROM chunks_fts c
        INNER JOIN knowledge_membership m ON m.chunk_id=c.chunk_id
        WHERE m.release_id=?
          AND NOT EXISTS (SELECT 1 FROM {table} t WHERE t.chunk_id=c.chunk_id)
    """,(release,))
    verify_search(release,meta)
    print('Verified isolated FTS5:',table,'chunks:',meta['expected_count'],flush=True)

def select_manifest():
    samples=rows_tuple(query(f"SELECT {cols} FROM chunks_fts WHERE chunk_id IN ('sample-moc-17','sample-oltp') ORDER BY chunk_id"))
    require(len(samples)==2,'Seed notes missing')
    rows=sorted([*samples,*old['stage']()])
    require(len({r[0] for r in rows})==len(rows)<=100,'Invalid manifest size or duplicate chunk ID')
    return rows

def stage(rows):
    sha=digest(rows)
    release='kb-'+sha[:16]
    existing=query('SELECT id,status FROM knowledge_releases WHERE id=?',(release,))
    if existing and existing[0]['status']=='verified':
        backfill_search(release)
        print('Already verified:',release,flush=True)
        return release
    if not existing:
        require(query('SELECT count(*) AS n FROM knowledge_releases')[0]['n']<3,'Retain at most three snapshots; explicitly retire one before staging another.')
    execute('INSERT OR IGNORE INTO knowledge_releases(id,manifest_sha,namespace,expected_count) VALUES (?,?,?,?)',(release,sha,release,len(rows)))
    require(info(release)['manifest_sha']==sha,'Release digest collision')
    for i in range(0,len(rows),10):
        group=rows[i:i+10]
        execute(*old['sql_batch'](group))
        execute('INSERT OR IGNORE INTO knowledge_membership(release_id,chunk_id) VALUES '+','.join(['(?,?)']*len(group)),[x for row in group for x in (release,row[0])])
    backfill_search(release)
    def emb(group):
        data=api('/ai/run/'+embedding_model,{'text':[row[2]+'\n'+row[4] for row in group]})['data']
        require(len(data)==len(group) and all(len(v)==1024 for v in data),'Unexpected embeddings shape')
        return [{'id':vector_id(release,row[0]),'namespace':release,'values':v,'metadata':{'chunk_id':row[0]}} for row,v in zip(group,data,strict=True)]
    with ThreadPoolExecutor(3) as pool:
        vectors=[d for rr in pool.map(emb,[rows[i:i+8] for i in range(0,len(rows),8)]) for d in rr]
    data=b'\n'.join(map(old['byte'],vectors))+b'\n'
    mutation=api(index+'/upsert',data,'application/x-ndjson')['mutationId']
    print('Staged:',release,'chunks:',len(rows),'mutation:',mutation,flush=True)
    return release

def verify(release,attempts=1):
    meta=info(release)
    rows=member_rows(release)
    verify_rows(rows,meta,'D1')
    verify_search(release,meta)
    expected={vector_id(release,x[0]):x[0] for x in rows}
    keys=list(expected)
    for i in range(attempts):
        got={}
        for a in range(0,len(keys),20):
            found=api(index+'/get_by_ids',{'ids':keys[a:a+20]})
            for v in found:
                require(v['namespace']==meta['namespace'] and len(v['values'])==1024,'Unexpected Vectorize namespace or dimensions')
                got[v['id']]=v['metadata']['chunk_id']
        print('Verified vector IDs:',len(got),'/',len(expected),flush=True)
        if got==expected: break
        if i+1<attempts: time.sleep(5)
    else: raise RuntimeError('Vectorize snapshot is not ready; no activation performed.')
    execute("UPDATE knowledge_releases SET status='verified', verified_at=CURRENT_TIMESTAMP WHERE id=?",(release,))

def pointer(): return query('SELECT active_release,previous_release FROM knowledge_pointer WHERE singleton=1')

def activate(release,allow_initialize=False,expected_current=None):
    p=pointer()
    if expected_current is not None:
        require(p and p[0]['active_release']==expected_current,'Active version changed; no overwrite.')
    verify(release)
    if not p:
        require(allow_initialize,'No active knowledge release.')
        result=execute('INSERT OR IGNORE INTO knowledge_pointer(singleton,active_release) VALUES(1,?)',(release,))
        require(result['meta']['changes']==1,'Active version changed; no overwrite.')
    elif p[0]['active_release']!=release:
        result=execute('UPDATE knowledge_pointer SET previous_release=active_release, active_release=?, activated_at=CURRENT_TIMESTAMP WHERE singleton=1 AND active_release=?',(release,p[0]['active_release']))
        require(result['meta']['changes']==1,'Active version changed; no overwrite.')
    print(pointer(),flush=True)

if __name__=='__main__':
    runner=sys.argv[1] if len(sys.argv)>1 else 'status'
    actions={'status':0,'stage':0,'backfill-search':1,'verify':1,'activate':1,'rollback':0}
    if runner not in actions or max(0,len(sys.argv)-2)!=actions[runner]:
        raise SystemExit('Use: status | stage | backfill-search <release> | verify <release> | activate <release> | rollback')
    if actions[runner]:
        check_id(sys.argv[2])
    c=load_demo_config(root/'wrangler.demo.json')
    token=json.loads(subprocess.check_output([str(root/'node_modules/.bin/wrangler'),'auth','token','--json','--config','wrangler.demo.json'],cwd=root))['token']
    base='https://api.cloudflare.com/client/v4/accounts/'+c['account_id']
    db='/d1/database/'+c['d1_databases'][0]['database_id']+'/query'
    index='/vectorize/v2/indexes/'+c['vectorize'][0]['index_name']
    if runner=='stage':
        release=stage(select_manifest())
        verify(release,attempts=10)
        print('Ready:',release,flush=True)
    elif runner=='backfill-search':
        backfill_search(sys.argv[2])
    elif runner=='verify':
        verify(sys.argv[2],attempts=10)
    elif runner=='activate':
        activate(sys.argv[2],allow_initialize=True)
    elif runner=='rollback':
        p=pointer()
        require(p and p[0]['previous_release'],'No previous verified snapshot.')
        activate(p[0]['previous_release'],expected_current=p[0]['active_release'])
    elif runner=='status':
        print(pointer(),query('SELECT id,status,expected_count FROM knowledge_releases ORDER BY created_at'))
