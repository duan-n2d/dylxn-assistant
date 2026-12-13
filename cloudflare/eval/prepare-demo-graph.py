"""Publish immutable, reviewed one-hop graph overlay for a verified demo release."""
import hashlib
import json
import re
import runpy
import subprocess
import sys
import unicodedata
from pathlib import Path

here=Path(__file__).resolve().parent
root=here.parent
kb=runpy.run_path(str(here/'publish-demo-kb.py'))
g=kb['query'].__globals__

def norm(s):
    s=unicodedata.normalize('NFKC',s).lower()
    return ' '.join(re.findall(r'[^\W_]+',s,re.UNICODE))

def build(manifest,rows):
    entities=manifest['entities']
    found={}
    for edge in manifest['edges']:
        a=sorted({norm(x) for x in entities[edge['from']]})
        b=sorted({norm(x) for x in entities[edge['to']]})
        if not a or not b or not edge['evidence']: raise ValueError('Graph edge is missing an anchor or evidence.')
        matches=[x for x in rows if x[2]==edge['title'] and all(f.lower() in x[4].lower() for f in edge['evidence'])]
        if not matches: raise ValueError(f"No verified evidence for {edge['from']} {edge['rel']} {edge['to']}: {edge['title']}")
        x=sorted(matches,key=lambda x:x[0])[0]
        row=(json.dumps(a,ensure_ascii=False),edge['rel'],json.dumps(b,ensure_ascii=False),x[0])
        edge_id=hashlib.sha256(json.dumps(row,ensure_ascii=False).encode()).hexdigest()[:24]
        found[edge_id]=(edge_id,*row)
    if not 1<=len(found)<=64: raise ValueError('Expected between 1 and 64 evidence-backed edges.')
    return [found[k] for k in sorted(found)]

def promote(release,edges):
    rev='graph-'+hashlib.sha256(json.dumps(edges,ensure_ascii=False).encode()).hexdigest()[:16]
    g['execute']('INSERT OR IGNORE INTO knowledge_graph_revisions (release_id,revision,edge_count) VALUES (?,?,?)',(release,rev,len(edges)))
    for start in range(0,len(edges),10):
        part=edges[start:start+10]
        sql='INSERT OR IGNORE INTO knowledge_graph_edges VALUES '+','.join(['(?,?,?,?,?,?,?)']*len(part))
        g['execute'](sql,[v for edge in part for v in (release,rev,*edge)])
    actual=g['query']('SELECT edge_id,from_aliases,predicate,to_aliases,chunk_id FROM knowledge_graph_edges WHERE release_id=? AND revision=? ORDER BY edge_id',(release,rev))
    if [tuple(x[k] for k in ('edge_id','from_aliases','predicate','to_aliases','chunk_id')) for x in actual]!=edges:
        raise ValueError('Graph overlay verification failed. Existing overlay has not been changed.')
    ok=g['execute']('UPDATE knowledge_graph_revisions SET ready=1 WHERE release_id=? AND revision=? AND edge_count=?',(release,rev,len(edges)))
    if ok['meta']['changes']!=1: raise ValueError('Graph overlay edge count mismatch.')
    g['execute']('INSERT INTO knowledge_graph_active (release_id,revision) VALUES (?,?) ON CONFLICT(release_id) DO UPDATE SET revision=excluded.revision',(release,rev))
    return rev

if __name__=='__main__':
    manifest=json.loads((here/'graph-edges.json').read_text())
    if '--apply' in sys.argv:
        c=kb['load_demo_config'](root/'wrangler.demo.json')
        g['c']=c
        g['token']=json.loads(subprocess.check_output([str(root/'node_modules/.bin/wrangler'),'auth','token','--json','--config','wrangler.demo.json'],cwd=root))['token']
        g['base']='https://api.cloudflare.com/client/v4/accounts/'+c['account_id']
        g['db']='/d1/database/'+c['d1_databases'][0]['database_id']+'/query'
        p=g['pointer']()
        if not p:raise ValueError('No active knowledge release.')
        release=p[0]['active_release']
        meta=g['info'](release)
        if meta['status'] != 'verified':raise ValueError('Release is not verified.')
        rows=g['member_rows'](release)
        g['verify_rows'](rows,meta,'D1')
        edges=build(manifest,rows)
        print(release,promote(release,edges),len(edges),'verified edges.')
    else:
        rows=g['old']['stage']()
        edges=build(manifest,rows)
        print('Prepared',len(edges),'edges with exact source evidence.')
