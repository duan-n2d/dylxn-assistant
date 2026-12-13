"""Stage or append the curated study-library corpus to the isolated demo only."""
import hashlib
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

here=Path(__file__).resolve().parent
root=here.parent
knowledge=(root.parent/'knowledge').resolve()
EMBEDDING_MODEL='@cf/baai/bge-m3'
# Pins the full Worker/account/database/index tuple without publishing the
# account or database identifiers. The ignored config supplies the actual IDs.
DEMO_TARGET_PIN='f1b33200ef80177add98872ad31dcf5f4e290b2c29908b6db00fae4eafcfc22e'

def require(condition,message):
    if not condition:
        raise AssertionError(message)

def require_demo_target(config):
    require(config.get('name')=='dylxn-assistant-demo-1212','Unexpected Worker target')
    dbs=config.get('d1_databases',[])
    indices=config.get('vectorize',[])
    require(len(dbs)==1 and len(indices)==1,'Expected exactly one demo database and vector index')
    require(indices[0].get('index_name')=='dylxn-knowledge-demo-1212','Unexpected Vectorize target')
    target=[config['name'],config.get('account_id'),dbs[0].get('database_id'),indices[0]['index_name']]
    encoded=json.dumps(target,ensure_ascii=True,separators=(',',':')).encode('ascii')
    require(hashlib.sha256(encoded).hexdigest()==DEMO_TARGET_PIN,'Unexpected Cloudflare account or D1 database target')
    require(config.get('vars',{}).get('EMBEDDING_MODEL')==EMBEDDING_MODEL,'Unexpected embedding model for this index')
    return config

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def byte(data):
    return json.dumps(data,ensure_ascii=False).encode()

def split_sections(text):
    sections={}
    fence=None
    head=None
    for line in text.splitlines():
        fence_line=re.match(r'^\s*(`{3,}|~{3,})',line)
        if fence_line:
            marks=fence_line.group(1)
            if not fence: fence=marks[0]
            elif marks[0]==fence: fence=None
        hit=re.match(r'^#{1,6} (.+?)\s*$',line) if not fence else None
        if hit:
            head=hit.group(1)
            sections.setdefault(head,[]).append([])
        elif head:
            sections[head][-1].append(line)
    return sections

def chunks(text,limit=1300):
    acc=''
    for part in re.split(r'\n\s*\n',text.strip()):
        s=part.strip()
        if not s: continue
        if len(acc)+2+len(s)>limit and acc:
            yield acc
            acc=''
        while len(s)>limit:
            n=s.rfind(' ',limit//2,limit)
            if n<0: n=limit
            yield s[:n].strip()
            s=s[n:].strip()
        if s: acc=acc+'\n\n'+s if acc else s
    if acc: yield acc

def stage():
    data=[]
    for rel,heads in read(here/'demo-knowledge.json').items():
        p=(knowledge/rel).resolve()
        assert p.is_relative_to(knowledge) and p.suffix=='.md'
        text=p.read_text(encoding='utf-8-sig')
        sections=split_sections(text)
        for h in heads:
            assert len(sections.get(h,[]))==1,(rel,h)
            raw='\n'.join(sections[h][0])
            for s in chunks(raw):
                if len(s)<45: continue
                assert not re.search(r'(?i)(BEGIN [A-Z ]*PRIVATE KEY|sk-(?:proj-|or-v1-)?[a-z0-9_-]{24,}|gh[pousr]_[a-z0-9]{24,}|AKIA[A-Z0-9]{16})',s)
                name='study-'+hashlib.sha256((rel+'\n'+h+'\n'+s).encode()).hexdigest()[:24]
                data.append((name,'knowledge/'+rel,h,'',s,'{"collection":"dylxn-study"}'))
    assert 15<=len(data)<=75,len(data)
    return data

def sql_batch(rows):
    values=','.join(['(?,?,?,?,?,?)']*len(rows))
    return ('WITH incoming(id,source,title,heading,content,metadata) AS (VALUES '+values+') '
            'INSERT INTO chunks_fts (chunk_id,source,title,heading,content,metadata) '
            'SELECT id,i.source,i.title,i.heading,i.content,i.metadata FROM incoming i '
            'WHERE NOT EXISTS (SELECT 1 FROM chunks_fts f WHERE f.chunk_id=i.id)',
            [v for row in rows for v in row])

def call_api(url,token,payload,content_type='application/json'):
    with urlopen(Request(url,payload,{'Authorization':'Bearer '+token,'Content-Type':content_type}),timeout=50) as r:
        z=json.load(r)
    if not z.get('success'): raise RuntimeError(z.get('errors',[]))
    return z['result']

def append(rows):
    c=require_demo_target(read(root/'wrangler.demo.json'))
    t=json.loads(subprocess.check_output([str(root/'node_modules/.bin/wrangler'),'auth','token','--json','--config','wrangler.demo.json'],cwd=root))['token']
    base='https://api.cloudflare.com/client/v4/accounts/'+c['account_id']
    db=base+'/d1/database/'+c['d1_databases'][0]['database_id']+'/query'
    idx=base+'/vectorize/v2/indexes/'+c['vectorize'][0]['index_name']
    emb=base+'/ai/run/'+c['vars']['EMBEDDING_MODEL']
    mode=call_api(db,t,byte({'sql':"SELECT count(*) n FROM sqlite_master WHERE name='knowledge_pointer'"}))[0]['results'][0]['n']
    if mode:
        active=call_api(db,t,byte({'sql':'SELECT active_release FROM knowledge_pointer WHERE singleton=1'}))[0]['results']
        require(not active,'Use publish-demo-kb.py when the release-managed library is active.')
    def batch(group):
        v=call_api(emb,t,byte({'text':[x[2]+'\n'+x[4] for x in group]}))['data']
        assert len(v)==len(group) and all(len(x)==1024 for x in v)
        return [{'id':r[0],'values':a,'metadata':{'chunk_id':r[0]}} for r,a in zip(group,v,strict=True)]
    with ThreadPoolExecutor(3) as pool:
        vectors=[r for rs in pool.map(batch,[rows[i:i+8] for i in range(0,len(rows),8)]) for r in rs]
    for i in range(0,len(rows),10):
        sql,params=sql_batch(rows[i:i+10])
        assert all(x['success'] for x in call_api(db,t,byte({'sql':sql,'params':params})))
    ndjson=b'\n'.join(map(byte,vectors))+b'\n'
    result=call_api(idx+'/upsert',t,ndjson,'application/x-ndjson')
    print('Vector mutation ID:',result['mutationId'],flush=True)
    for sql in ['SELECT COUNT(*) n FROM chunks_fts','SELECT COUNT(*) n FROM chunks_fts WHERE chunk_id LIKE \'study-%\'','SELECT COUNT(*) n FROM chunks_fts WHERE chunk_id LIKE \'sample-%\'']:
        print(sql,call_api(db,t,byte({'sql':sql}))[0]['results'][0]['n'],flush=True)

if __name__=='__main__':
    rows=stage()
    print('Staged',len(rows),'chunks from',len({x[1] for x in rows}),'documents.',flush=True)
    if '--apply' in sys.argv:
        append(rows)
    else:
        for name,rel,heading,_,content,_ in rows: print(name,heading,len(content))
