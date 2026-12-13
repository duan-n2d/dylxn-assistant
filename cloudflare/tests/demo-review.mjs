// Usage: node --test tests/demo-review.mjs after a Wrangler dry run to
// /tmp/dylxn-review-build, or set DYLXN_TEST_BUNDLE to the exact bundle path.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import test from 'node:test'
import vm from 'node:vm'
import { isRelationshipQuestion, relatedChunkIds } from '../src/graph.ts'
import { studySearchQuery } from '../src/search-query.ts'
import { citeVerbatim, readAnswer } from '../src/answer.ts'
import { accessClaims, signAccess } from '../src/access.ts'
import { buildGroundedContext } from '../src/rag.ts'

const code=readFileSync(process.env.DYLXN_TEST_BUNDLE||'/tmp/dylxn-review-build/index.js')
const {default:app}=await import('data:text/javascript;base64,'+code.toString('base64'))
const host='https://unit.example'
const makeRow=(id,content)=>({chunk_id:id,title:id,source:id+'.md',heading:null,content,score:1,semantic:1,keyword:1})
const fixture=()=>{
  const db=new DatabaseSync(':memory:')
  db.exec(readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8'))
  db.exec(readFileSync(new URL('../migrations/0002_login.sql',import.meta.url),'utf8'))
  db.exec(readFileSync(new URL('../migrations/0003_pair_links.sql',import.meta.url),'utf8'))
  db.exec(readFileSync(new URL('../migrations/0004_knowledge_releases.sql',import.meta.url),'utf8'))
  db.exec(readFileSync(new URL('../migrations/0005_knowledge_graph.sql',import.meta.url),'utf8'))
  let inference=0
  const env={
    APP_TOKEN:'test-fallback-key',INVITE_SIGNING_KEY:'test-hmac-key',
    EMBEDDING_MODEL:'emb',LLM_MODEL:'gemma',CONTEXT_MAX_CHARS:'180',
    DB:{prepare(sql){return {async all(){return {results:db.prepare(sql).all()}},bind(...args){return {
      async run(){return {meta:{changes:db.prepare(sql).run(...args).changes}}},
      async all(){return {results:db.prepare(sql.replace(/\?\d+/g,'?')).all(...args)}}
    }}}}},
    VECTORIZE:{async query(){return {matches:[]}}},
    AI:{async run(model){if(model==='emb')return {data:[[1]]};inference++;return {response:'SUPPORTED\nĐáp án [Source 1]'}}},
  }
  const req=(path,body,headers={})=>app.request(host+path,body===undefined?{headers}:{method:'POST',headers:{Origin:host,'Content-Type':'application/json',...headers},body:JSON.stringify(body)},env)
  return {req,env,db, count:()=>inference}
}
test('HTML has nonce-based CSP; citation JS parses as rendered',async()=>{
  const {req}=fixture();const res=await req('/');const html=await res.text()
  const m=html.match(/<script nonce="([^"]+)">/)
  assert.ok(m)
  assert.ok(res.headers.get('content-security-policy').includes("'nonce-"+m[1]+"'"))
  assert.doesNotMatch(res.headers.get('content-security-policy'), /unsafe-inline/)
  const script=html.split(m[0])[1].split('</script>')[0]
  new vm.Script(script)
  const pattern=script.split('\n').find(x=>x.includes('matchAll')).match(/matchAll\((.*)\)\)/)[1]
  assert.match('[Source 2]',new vm.Script(pattern).runInNewContext())
})
test('invite is not consumed by GET and can be redeemed once',async()=>{
  const {req,env}=fixture()
  const invite=await signAccess(env.INVITE_SIGNING_KEY,'login',60)
  assert.equal((await req('/#mo='+invite)).status,200)
  assert.equal((await req('/models')).status,401)
  assert.equal((await req('/session',{invite},{Origin:'https://wrong.example'})).status,403)
  const res=await req('/session',{invite}); assert.equal(res.status,200)
  const cookie=res.headers.get('set-cookie')
  assert.match(cookie,/Secure; HttpOnly; SameSite=Strict/)
  assert.equal((await req('/models',undefined,{Cookie:cookie.split(';')[0]})).status,200)
  assert.equal((await req('/session',{invite})).status,401)
})
test('budget-truncated or empty chunks never appear as sources',()=>{
  const a=buildGroundedContext([makeRow('one','a'.repeat(150)),makeRow('two','second')],180)
  assert.equal(a.sources.length,1)
  assert.doesNotMatch(a.context,/two.md/)
  assert.ok(a.context.endsWith(a.sources[0].excerpt))
  const b=buildGroundedContext([makeRow('empty',' '),makeRow('two','second')],180)
  assert.match(b.context,/\[Source 1\][\s\S]*second$/)
  assert.equal(b.sources[0].excerpt,'second')
  assert.equal(buildGroundedContext([makeRow('long','a'.repeat(999))],20).sources.length,0)
})
test('valid ask with no notes returns a refusal without generation',async()=>{
  const f=fixture(), headers={Authorization:'Bearer '+f.env.APP_TOKEN}
  const r=await (await f.req('/ask',{question:'OLTP là gì?'},headers)).json()
  assert.equal(r.grounded,false);assert.deepEqual(r.sources,[]);assert.equal(f.count(),0)
  f.db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('oltp','sample-oltp.md','OLTP','', 'OLTP ghi giao dịch.', '{}')
  const withSource=await (await f.req('/ask',{question:'OLTP là gì?'},headers)).json()
  assert.equal(withSource.grounded,true);assert.equal(f.count(),1)
  assert.equal(withSource.sources[0].excerpt,'OLTP ghi giao dịch.')
})
test('live-route shape: reranker keeps only supported source, and no generation for weak candidates', async()=>{
  const f=fixture()
  const headers={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.RERANK_MODEL='rerank'
  for(const [id,title,body] of [['oltp','OLTP','OLTP ghi giao dịch.'],['moc-17','Thử Mộc-17','Không liên quan OLTP.']]){
    f.db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run(id,id+'.md',title,'',body,'{}')
  }
  f.env.VECTORIZE={async query(){return {matches:[{metadata:{chunk_id:'moc-17'},score:.42},{metadata:{chunk_id:'oltp'},score:.39}]}}}
  const base=f.env.AI.run
  f.env.AI.run=async(model,data)=>{
    if(model!=='rerank')return base(model,data)
    const relevant=data.contexts.findIndex(d=>d.text.startsWith('OLTP\n'))
    assert.ok(relevant>=0)
    return {response:data.contexts.map((_,i)=>({id:i,score:data.query==='OLTP là gì?'&&i===relevant ? .97 : .001})).reverse()}
  }
  const a=await(await f.req('/ask',{question:'OLTP là gì?'},headers)).json()
  assert.equal(a.grounded,true)
  assert.deepEqual(a.sources.map(x=>x.source),['oltp.md'])
  const b=await(await f.req('/ask',{question:'Kubernetes probe?'},headers)).json()
  assert.deepEqual(b.sources,[])
  assert.equal(b.grounded,false)
  assert.equal(f.count(),1)
})

test('answer validation drops truncated, missing-citation and invalid-citation output',()=>{
  assert.deepEqual(readAnswer({choices:[{finish_reason:'length',message:{content:'SUPPORTED\nDở dang [Source 1]'}}]},1),{status:'unverified',check:'truncated'})
  assert.deepEqual(readAnswer({response:'INSUFFICIENT'},1),{status:'insufficient'})
  assert.deepEqual(readAnswer({response:'SUPPORTED\nKhông có nguồn'},1),{status:'unverified',check:'citation'})
  assert.deepEqual(readAnswer({response:'SUPPORTED\nSai số [Source 2]'},1),{status:'unverified',check:'citation'})
  assert.deepEqual(readAnswer({response:'SUPPORTED\nCó nguồn [Source 1]'},1),{status:'supported',answer:'Có nguồn [Source 1]'})
})

test('device link requires a browser session, is one-use, and does not extend expiry',async()=>{
  const {req,env}=fixture()
  const key=env.INVITE_SIGNING_KEY
  assert.equal((await req('/pair',{}, {Authorization:'Bearer '+env.APP_TOKEN})).status,401)
  const originSession=await signAccess(key,'session',120)
  const issuer=await accessClaims(key,originSession,'session')
  const h={Cookie:'__Host-dylxn='+originSession}
  assert.equal((await req('/pair',{}, {...h,Origin:'https://other.example'})).status,403)
  const attempts=await Promise.all([req('/pair',{},h),req('/pair',{},h)])
  assert.deepEqual(attempts.map(x=>x.status).sort(),[200,429])
  const link=await attempts.find(x=>x.status===200).json()
  const url=new URL(link.url)
  assert.equal(url.origin,host);assert.equal(url.pathname,'/');assert.equal(url.search,'')
  assert.ok(link.expiresIn>0&&link.expiresIn<=120)
  const invite=new URLSearchParams(url.hash.slice(1)).get('mo')
  const claims=await accessClaims(key,invite,'pair')
  assert.equal(claims.sessionUntil,issuer.expiresAt)
  assert.equal(await accessClaims(key,invite,'session'),null)
  assert.equal((await req('/models')).status,401)
  const target=await req('/session',{invite})
  assert.equal(target.status,200)
  const cookie=target.headers.get('Set-Cookie')
  assert.match(cookie,/Secure; HttpOnly; SameSite=Strict/)
  const token=cookie.split(';')[0].split('=')[1]
  const otherDevice=await accessClaims(key,token,'session')
  assert.ok(otherDevice.expiresAt<=issuer.expiresAt)
  assert.notEqual(otherDevice.nonce,issuer.nonce)
  assert.equal((await req('/models',undefined,{Cookie:cookie.split(';')[0]})).status,200)
  assert.equal((await req('/session',{invite})).status,401)
})
test('expired and tampered device links cannot open a session',async()=>{
  const {req,env}=fixture()
  const key=env.INVITE_SIGNING_KEY
  const until=Math.floor(Date.now()/1000)+120
  const expired=await signAccess(key,'pair',-60,until)
  assert.equal((await req('/session',{invite:expired})).status,401)
  const good=await signAccess(key,'pair',60,until)
  const changed=(good[0]==='a'?'b':'a')+good.slice(1)
  assert.equal((await req('/session',{invite:changed})).status,401)
})

test('exact vetted study definition is returned as an extract without generation',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('graph','knowledge/Dylxn/graph-engineer-vi.md','Graph Engineer là gì?','','Graph Engineer thiết kế thực thể, quan hệ và pipeline nạp dữ liệu đồ thị.','{}')
  const res=await (await f.req('/ask',{question:'Graph engineer là gì?'},h)).json()
  assert.equal(res.reason,'definition')
  assert.equal(res.provider,'library')
  assert.match(res.answer,/pipeline nạp dữ liệu đồ thị/)
  assert.equal(f.count(),0)
  assert.equal(res.sources.length,1)
  const nuanced=await (await f.req('/ask',{question:'Graph Engineer từng làm ở đâu?',modelId:'cloudflare'},h)).json()
  assert.notEqual(nuanced.reason,'definition')
})

test('request pins one release across FAQ, isolated FTS, and the vector namespace',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.KNOWLEDGE_RELEASES='1'
  const A='kb-aaaaaaaaaaaaaaaa',B='kb-bbbbbbbbbbbbbbbb',P='kb-cccccccccccccccc'
  const schema=readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8')
  const add=(id,status)=>{
    f.db.prepare('INSERT INTO knowledge_releases(id,manifest_sha,namespace,expected_count,status) VALUES(?,?,?,?,?)').run(id,'fake-sha',id,1,status)
    f.db.exec(schema.replaceAll('chunks_fts','kb_fts_'+id.slice(3)))
  }
  add(A,'verified');add(B,'verified');add(P,'staged')
  f.db.prepare('INSERT INTO knowledge_pointer(singleton,active_release) VALUES(1,?)').run(A)
  const addDoc=(k,title,text,src,rel)=>{
    for(const t of ['chunks_fts','kb_fts_'+rel.slice(3)])
      f.db.prepare(`INSERT INTO ${t} VALUES (?,?,?,?,?,?)`).run(k,src,title,'',text,'{}')
    f.db.prepare('INSERT INTO knowledge_membership VALUES (?,?)').run(rel,k)
  }
  addDoc('a-oltp','a OLTP','OLTP phiên bản hiện tại một.','a.md',A)
  addDoc('b-oltp','b OLTP','OLTP phiên bản hiện tại hai.','b.md',B)
  addDoc('draft','Graph Engineer là gì?','Graph Engineer trong bản chưa kiểm tra không được xuất hiện.','knowledge/Dylxn/draft.md',P)
  const namespaces=[]
  f.env.VECTORIZE={async query(_v,options) {
    namespaces.push(options.namespace)
    if(namespaces.length===1) f.db.prepare("UPDATE knowledge_pointer SET previous_release=active_release,active_release=? WHERE singleton=1").run(B)
    return {matches:[
      {metadata:{chunk_id:'a-oltp'},score:.9},{metadata:{chunk_id:'b-oltp'},score:.8}
    ]}
  }}
  const a=await(await f.req('/ask',{question:'Giải thích OLTP'},h)).json()
  assert.equal(a.knowledgeRelease,A)
  assert.deepEqual(a.sources.map(x=>x.source),['a.md'])
  const b=await(await f.req('/ask',{question:'Giải thích OLTP'},h)).json()
  assert.equal(b.knowledgeRelease,B)
  assert.deepEqual(b.sources.map(x=>x.source),['b.md'])
  assert.deepEqual(namespaces,[A,B])
  const inactive=await(await f.req('/ask',{question:'Graph Engineer là gì?'},h)).json()
  assert.notEqual(inactive.reason,'definition')
  assert.ok(inactive.sources.every(x=>x.source!=='knowledge/Dylxn/draft.md'))
  f.db.exec("UPDATE knowledge_pointer SET active_release=previous_release,previous_release=active_release WHERE singleton=1")
  const back=await(await f.req('/ask',{question:'Giải thích OLTP'},h)).json()
  assert.equal(back.knowledgeRelease,A)
  assert.deepEqual(back.sources.map(x=>x.source),['a.md'])
})
test('release-managed app refuses to read unverified pointer',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.KNOWLEDGE_RELEASES='1'
  f.db.exec("INSERT INTO knowledge_releases(id,manifest_sha,namespace,expected_count) VALUES('pending','fake','pending',1); INSERT INTO knowledge_pointer(singleton,active_release) VALUES(1,'pending')")
  const response=await f.req('/ask',{question:'Giải thích OLTP'},h)
  assert.equal(response.status,503)
  assert.equal((await response.json()).reason,'knowledge_unavailable')
  assert.equal(f.count(),0)
})

test('bilingual order identifier expands safely without rewriting unrelated batch queries',()=>{
  assert.equal(studySearchQuery('Ngưỡng nào kích hoạt việc tạm dừng batch vì order ID trống?'),'Ngưỡng nào kích hoạt việc tạm dừng lô vì mã đơn bị thiếu?')
  assert.equal(studySearchQuery('Batch processing khác streaming thế nào?'),'Batch processing khác streaming thế nào?')
})

test('lexical branch can answer alone with reranked evidence and safe timing',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.RERANK_MODEL='rerank'
  f.db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('oltp','oltp.md','OLTP','','OLTP ghi giao dịch.','{}')
  const base=f.env.AI.run
  f.env.AI.run=async(model,data)=>{
    if(model==='emb')throw Error('secret evidence must never be logged')
    if(model==='rerank')return {response:[{id:0,score:.95}]}
    return base(model,data)
  }
  const res=await f.req('/ask',{question:'OLTP làm gì?'},h)
  assert.equal(res.status,200)
  assert.match(res.headers.get('Server-Timing'),/semantic;dur=\d+/)
  assert.match(res.headers.get('Server-Timing'),/generation;dur=\d+/)
  assert.match(res.headers.get('X-Request-ID'),/^[0-9a-f-]+$/)
  const body=await res.json()
  assert.equal(body.retrieval,'degraded');assert.equal(body.grounded,true)
  assert.deepEqual(body.sources.map(x=>x.source),['oltp.md'])
  assert.doesNotMatch(JSON.stringify(body),/secret evidence/)
})
test('semantic branch can answer alone with verified vector and no lexical backend',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.RERANK_MODEL='rerank'
  f.db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('oltp','oltp.md','OLTP','','OLTP ghi giao dịch.','{}')
  const orig=f.env.DB.prepare
  f.env.DB.prepare=sql=>{if(sql.includes(' MATCH ')) throw Error('FTS broken');return orig(sql)}
  f.env.VECTORIZE={async query(){return{matches:[{score:.91,metadata:{chunk_id:'oltp'}}]}}}
  const origAI=f.env.AI.run
  f.env.AI.run=async(m,b)=>m==='rerank'?{response:[{id:0,score:.91}]}:origAI(m,b)
  const res=await f.req('/ask',{question:'OLTP là gì?'},h)
  assert.equal(res.status,200)
  const d=await res.json()
  assert.equal(d.retrieval,'degraded');assert.equal(d.sources[0].source,'oltp.md')
})
test('retrieval outage does not masquerade as missing knowledge',async()=>{
  const f=fixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.AI.run=async()=>{throw Error('embedding offline')}
  const res=await f.req('/ask',{question:'OLTP làm gì?'},h)
  assert.equal(res.status,503)
  const d=await res.json()
  assert.equal(d.reason,'retrieval_unavailable');assert.equal(d.retrieval,'degraded');assert.equal(f.count(),0)
})
test('isolated FTS BM25 is unchanged when a different release is staged',()=>{
  const f=fixture()
  const schema=readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8')
  f.db.exec(schema.replaceAll('chunks_fts','kb_fts_a'))
  f.db.exec(schema.replaceAll('chunks_fts','kb_fts_b'))
  const put=(table,id,content)=>f.db.prepare(`INSERT INTO ${table} VALUES(?,?,?,?,?,?)`).run(id,id+'.md',id,'',content,'{}')
  put('kb_fts_a','a','alpha alpha juice');put('kb_fts_a','b','beta juice water')
  const active=()=>f.db.prepare("SELECT chunk_id, bm25(kb_fts_a) score FROM kb_fts_a WHERE kb_fts_a MATCH 'alpha OR beta' ORDER BY score").all()
  const before=active()
  for(let i=0;i<40;i++)put('kb_fts_b','new-'+i,'alpha juice watermelon')
  assert.deepEqual(active(),before)
})

test('verbatim excerpts cite every sentence without rewriting the evidence',()=>{
  const original='Đồ thị lưu thực thể. Nó cũng lưu quan hệ.'
  const cited=citeVerbatim(original,1)
  assert.equal(cited,'Đồ thị lưu thực thể. [Source 1] Nó cũng lưu quan hệ. [Source 1]')
  assert.equal(cited.replaceAll(' [Source 1]',''),original)
})

const graphQuestion='dbt snapshot liên quan thế nào đến surrogate key?'
const exampleEdge={edge_id:'edge',from_aliases:'["dbt snapshot"]',to_aliases:'["surrogate key"]',chunk_id:'graph-evidence'}
test('graph routing is one hop with two explicit anchors; no expansion for definitions or absent concepts',()=>{
  assert.equal(isRelationshipQuestion('dbt snapshot là gì?'),false)
  assert.deepEqual(relatedChunkIds(graphQuestion,[exampleEdge],new Set()).ids,['graph-evidence'])
  assert.deepEqual(relatedChunkIds('dbt snapshot liên quan thế nào đến giấc ngủ?',[exampleEdge],new Set()).ids,[])
  assert.deepEqual(relatedChunkIds(graphQuestion,[exampleEdge],new Set(['graph-evidence'])),{anchored:1,ids:[]})
  const many=[0,1,2,3].map(i=>({...exampleEdge,chunk_id:String(i)}))
  assert.deepEqual(relatedChunkIds(graphQuestion,many,new Set()).ids,['0','1'])
})
function graphFixture() {
  const f=fixture()
  const A='kb-aaaaaaaaaaaaaaaa',D='kb-bbbbbbbbbbbbbbbb'
  f.env.KNOWLEDGE_RELEASES='1';f.env.GRAPH_MODE='trial';f.env.RERANK_MODEL='rerank';f.env.CONTEXT_MAX_CHARS='1000'
  const schema=readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8')
  for(const [id,status] of [[A,'verified'],[D,'staged']]){
    f.db.prepare('INSERT INTO knowledge_releases(id,manifest_sha,namespace,expected_count,status) VALUES(?,?,?,?,?)').run(id,'fake',id,1,status)
    f.db.exec(schema.replaceAll('chunks_fts','kb_fts_'+id.slice(3)))
    f.db.prepare('INSERT INTO knowledge_graph_revisions VALUES (?,?,?,?)').run(id,'graph-1',1,1)
    f.db.prepare('INSERT INTO knowledge_graph_active VALUES (?,?)').run(id,'graph-1')
  }
  f.db.prepare('INSERT INTO knowledge_pointer(singleton,active_release) VALUES(1,?)').run(A)
  const put=(id,title,content,rel,fts)=>{
    for(const t of fts?['chunks_fts','kb_fts_'+rel.slice(3)]:['chunks_fts'])
      f.db.prepare(`INSERT INTO ${t} VALUES (?,?,?,?,?,?)`).run(id,id+'.md',title,'',content,'{}')
    f.db.prepare('INSERT INTO knowledge_membership VALUES (?,?)').run(rel,id)
  }
  put('base','dbt snapshot','dbt snapshot giữ lịch sử dữ liệu.',A,true)
  put('graph-evidence','Định danh phiên bản','Khóa định danh một phiên bản được tạo từ định danh khách và thời gian hiệu lực.',A,false)
  put('other-release','Chưa xuất bản','Nội dung không thuộc bản đang dùng.',D,false)
  for(const [release,chunk] of [[A,'graph-evidence'],[D,'other-release']])
    f.db.prepare('INSERT INTO knowledge_graph_edges VALUES (?,?,?,?,?,?,?)').run(release,'graph-1',exampleEdge.edge_id,exampleEdge.from_aliases,'based_on',exampleEdge.to_aliases,chunk)
  f.env.VECTORIZE={async query(){return {matches:[{score:.89,metadata:{chunk_id:'base'}}]}}}
  const base=f.env.AI.run
  f.env.AI.run=async(m,b)=>m==='rerank'?{response:b.contexts.map((_,id)=>({id,score:.95-id*.1}))}:base(m,b)
  return f
}
test('graph opt-in adds only same-release evidence, never replaces the baseline pool',async()=>{
  const f=graphFixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  const base=await(await f.req('/ask',{question:graphQuestion},h)).json()
  assert.equal(base.graph.state,'off')
  assert.deepEqual(base.sources.map(x=>x.source),['base.md'])
  const result=await(await f.req('/ask',{question:graphQuestion,graph:true},h)).json()
  assert.equal(result.graph.added,1);assert.equal(result.graph.retained,1)
  assert.deepEqual(result.sources.map(x=>x.source),['base.md','graph-evidence.md'])
})
test('graph failure falls back to baseline; a weak graph candidate is not sent to generation',async()=>{
  const f=graphFixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  const original=f.env.AI.run
  f.env.AI.run=async(m,b)=>m==='rerank'?{response:[{id:0,score:.91},{id:1,score:.05}]}:original(m,b)
  const weak=await(await f.req('/ask',{question:graphQuestion,graph:true},h)).json()
  assert.equal(weak.graph.state,'not_retained')
  assert.deepEqual(weak.sources.map(x=>x.source),['base.md'])
  const prep=f.env.DB.prepare
  f.env.DB.prepare=(sql)=>{if(sql.includes('knowledge_graph_active')) throw Error('graph unavailable');return prep(sql)}
  const result=await(await f.req('/ask',{question:graphQuestion,graph:true},h)).json()
  assert.equal(result.graph.state,'unavailable')
  assert.equal(result.retrieval,'complete')
  assert.deepEqual(result.sources.map(x=>x.source),['base.md'])
})

test('a graph candidate outside the context budget is not recorded as used',async()=>{
  const f=graphFixture(),h={Authorization:'Bearer '+f.env.APP_TOKEN}
  f.env.CONTEXT_MAX_CHARS='180'
  const result=await(await f.req('/ask',{question:graphQuestion,graph:true},h)).json()
  assert.equal(result.graph.added,1)
  assert.equal(result.graph.retained,0)
  assert.deepEqual(result.sources.map(x=>x.source),['base.md'])
})

test('web fallback is opt-in at deploy, local discovery rejects ambiguous or unrelated input', async()=>{
  const {discoverDocs}=await import('../src/web.ts')
  assert.deepEqual(discoverDocs('Cluster Custer là gì'),[])
  assert.deepEqual(discoverDocs('Khi nào trời mưa?'),[])
  assert.ok(discoverDocs('Deferrable Operator trong Airflow hoạt động thế nào?')[0]?.endsWith('/deferring.html'))
  assert.ok(discoverDocs('Clustered index trong SQL Server là gì?')[0]?.includes('learn.microsoft.com'))
  const {req}=fixture()
  const res=await req('/ask',{question:'Deferrable Operator trong Airflow là gì?'},{Authorization:'Bearer test-fallback-key'})
  assert.equal((await res.json()).web,undefined)
})

test('grouped citations are canonical and cannot hide out-of-range IDs',()=>{
  assert.equal(readAnswer({response:'SUPPORTED\nText [Source 1, Source 2]'},2).answer,'Text [Source 1] [Source 2]')
  assert.equal(readAnswer({response:'SUPPORTED\nText [Nguồn 1]'},2).answer,'Text [Source 1]')
  assert.equal(readAnswer({response:'SUPPORTED\nText [Nguồn 1] [Nguồn 9]'},2).status,'unverified')
  assert.equal(readAnswer({response:'SUPPORTED\nText [Source 1, 9]'},2).status,'unverified')
})

test('web ranking requires finite relevance and retains no more than two sources',async()=>{
  const {rankWeb}=await import('../src/web.ts')
  const candidates=[{source:'a'},{source:'b'},{source:'c'}]
  assert.deepEqual(rankWeb(candidates,{response:[{id:0,score:.21},{id:5,score:1},{id:1,score:.69},{id:2,score:.87},{id:2,score:2}]}).map(x=>x.source),['c','b'])
})

test('missing KB can answer from cached public evidence without saving model output or raw question',async t=>{
  const {discoverDocs}=await import('../src/web.ts')
  const {req,env,db}=fixture()
  db.exec(readFileSync(new URL('../migrations/0006_web_evidence.sql',import.meta.url),'utf8'))
  env.WEB_DOCS='1';env.RERANK_MODEL='rank'
  const q='Deferrable Operator trong Airflow là gì?'
  const urls=discoverDocs(q)
  for(const url of urls)db.prepare('INSERT INTO web_evidence VALUES (?,?,?,?,?)').run(url,'Airflow','Deferrable Operators','A deferrable operator can suspend while a trigger runs separately, freeing a worker slot.',Math.floor(Date.now()/1000))
  const fetchMock=t.mock.method(globalThis,'fetch',()=>{throw new Error('Cached page must not refetch')})
  env.AI.run=async(model)=>model==='emb'?{data:[[1]]}:model==='rank'?{response:[{id:0,score:.91}]}:{response:'SUPPORTED\nGiải phóng worker slot trong lúc chờ trigger. [Source 1]'}
  const response=await req('/ask',{question:q},{Authorization:'Bearer test-fallback-key'})
  const value=await response.json()
  assert.equal(response.status,200)
  assert.equal(value.reason,'web_grounded')
  assert.equal(value.web.reused,1)
  assert.equal(value.web.saved,0)
  assert.equal(value.sources[0].source,urls[0])
  assert.equal(fetchMock.mock.callCount(),0)
  assert.equal(db.prepare('SELECT count(*) n FROM web_evidence').get().n,urls.length)
})

test('web fallback does not label a retrieval outage as a knowledge gap',async()=>{
  const {env,req}=fixture()
  env.WEB_DOCS='1';env.RERANK_MODEL='rank'
  env.AI.run=async()=>{throw new Error('AI down')}
  const response=await req('/ask',{question:'Deferrable Operator trong Airflow là gì?'},{Authorization:'Bearer test-fallback-key'})
  const value=await response.json()
  assert.equal(response.status,503)
  assert.equal(value.reason,'retrieval_unavailable')
  assert.equal(value.web,undefined)
})

test('short explicit overview questions route to dedicated official sections, not a guessed subject', async()=>{
  const {discoverDocs,overviewRoute,webRankingQuery}=await import('../src/web.ts')
  assert.deepEqual(discoverDocs('Kafka gồm?'),['https://kafka.apache.org/intro/'])
  assert.equal(overviewRoute('Kafka gồm những gì?')?.heading,'main concepts and terminology')
  assert.equal(overviewRoute('Apache Kafka là gì?')?.heading,'apache kafka')
  assert.equal(overviewRoute('Airflow có những thành phần nào?')?.heading,'architecture overview')
  assert.equal(overviewRoute('Kafka trả lương bao nhiêu?'),null)
  assert.deepEqual(discoverDocs('Cluster Custer là gì'),[])
  assert.match(webRankingQuery('Kafka gồm?'),/main components of Apache Kafka/)
})

test('Kafka overview reuses the matching saved section through the ask route',async t=>{
  const {req,env,db}=fixture()
  db.exec(readFileSync(new URL('../migrations/0006_web_evidence.sql',import.meta.url),'utf8'))
  env.WEB_DOCS='1';env.RERANK_MODEL='rank'
  const url='https://kafka.apache.org/intro/'
  db.prepare('INSERT INTO web_evidence VALUES (?,?,?,?,?)').run(url,'Apache Kafka','Main Concepts and Terminology',
    'Producers publish events to topics. Consumers read them. Topics are partitioned across brokers.',Math.floor(Date.now()/1000))
  const fetchMock=t.mock.method(globalThis,'fetch',()=>{throw new Error('Matching overview must not refetch')})
  env.AI.run=async(model)=>model==='emb'?{data:[[1]]}:model==='rank'?{response:[{id:0,score:.91}]}:{response:'SUPPORTED\nProducer ghi sự kiện vào topic. [Source 1]'}
  const response=await req('/ask',{question:'Kafka gồm?',...openFallback},{Authorization:'Bearer test-fallback-key'})
  const value=await response.json()
  assert.equal(value.reason,'web_grounded')
  assert.equal(value.web.reused,1)
  assert.equal(value.sources[0].source,url)
  assert.equal(fetchMock.mock.callCount(),0)
})


test('grounding packet only renders cited sources and remaps IDs without model-supplied quotes',async()=>{
  const {evidencePacket,validateEvidenceAnswer,renderEvidenceAnswer}=await import('../src/evidence-answer.ts')
  const bodies=['This unused but related source is not shown.','The consumer subscribes to a stream of records.','The producer publishes an event. It can also batch.']
  const docs=bodies.map((body,i)=>({id:i+1,body,title:'Doc',heading:null,source:'doc'+i}))
  const {passages,prompt}=evidencePacket('Question',docs)
  assert.ok(prompt.includes('S3.2'))
  const contract={status:'supported',claims:[
    {text:'Producer ghi sự kiện.',evidenceIds:['S3.1']},
    {text:'Consumer đọc sự kiện.',evidenceIds:['S2.1']},
  ]}
  const verified=validateEvidenceAnswer({response:JSON.stringify(contract)},passages)
  assert.equal(verified.status,'supported')
  const result=renderEvidenceAnswer(verified.claims,bodies.map((excerpt,i)=>({excerpt,id:i+1})),passages)
  assert.deepEqual(result.sourceIds,[3,2])
  assert.deepEqual(result.sources.map(x=>x.id),[3,2])
  assert.equal(result.answer,'Producer ghi sự kiện. [Source 1]\nConsumer đọc sự kiện. [Source 2]')
  assert.equal(result.sources[0].excerpt,'The producer publishes an event.')
})

test('grounding rejects IDs never sent, malformed inline citations and truncated inference',async()=>{
  const {validateEvidenceAnswer,evidencePacket}=await import('../src/evidence-answer.ts')
  const {passages}=evidencePacket('question',[{id:1,body:'Only one sentence was sent.',title:'A',source:'b',heading:null}])
  const make=(evidenceIds,text='Producer ghi dữ liệu.')=>({response:{status:'supported',claims:[{text,evidenceIds}]}})
  assert.equal(validateEvidenceAnswer(make(['S1.2']),passages).check,'citation')
  assert.equal(validateEvidenceAnswer(make(['S2.1']),passages).check,'citation')
  assert.equal(validateEvidenceAnswer(make(['S1.1'],'text [Source 7]'),passages).check,'format')
  assert.equal(validateEvidenceAnswer({response:{status:'insufficient',claims:[]}},passages).status,'insufficient')
  assert.equal(validateEvidenceAnswer({response:'SUPPORTED\nProse [Source 1]'},passages).check,'format')
  assert.equal(validateEvidenceAnswer({...make(['S1.1']),finish_reason:'length'},passages).check,'truncated')
})

test('ask returns server-selected evidence; claiming an unsent ID does not produce an answer or write',async()=>{
  const {req,env,db}=fixture()
  db.exec(readFileSync(new URL('../migrations/0006_web_evidence.sql',import.meta.url),'utf8'))
  env.WEB_DOCS='1';env.WEB_EVIDENCE_CONTRACT='1';env.RERANK_MODEL='rank'
  const url='https://kafka.apache.org/intro/'
  const excerpt='Producers publish events to topics.'
  const evidence=excerpt+' Consumers read them. Topics are partitioned across brokers.'
  db.prepare('INSERT INTO web_evidence VALUES (?,?,?,?,?)').run(url,'Kafka','Main Concepts and Terminology',evidence,Math.floor(Date.now()/1000))
  let id='S1.1'
  env.AI.run=async(model,input)=>{
    if(model==='emb')return {data:[[1]]}
    if(model==='rank')return {response:[{id:0,score:.91}]}
    assert.ok(input.messages[1].content.includes(excerpt))
    return {choices:[{message:{content:JSON.stringify({status:'supported',claims:[{text:'Producer ghi sự kiện vào topic.',evidenceIds:[id]}]})}}]}
  }
  const ask=()=>req('/ask',{question:'Kafka gồm?'},{Authorization:'Bearer test-fallback-key'}).then(r=>r.json())
  const got=await ask()
  assert.equal(got.reason,'web_grounded')
  assert.equal(got.web.contract,'evidence')
  assert.equal(got.web.reused,1)
  assert.equal(got.answer,'Producer ghi sự kiện vào topic. [Source 1]')
  assert.equal(got.sources[0].excerpt,excerpt)
  id='S1.9'
  const rejected=await ask()
  assert.equal(rejected.reason,'web_reference')
  assert.equal(rejected.check,'citation')
  assert.equal(rejected.grounded,false)
  assert.equal(db.prepare('SELECT content FROM web_evidence').get().content,evidence)
})

test('whole-request budget caps two consecutive hung stages and skips work when too little remains',async()=>{
  const {AskTrace}=await import('../src/telemetry.ts')
  const trace=new AskTrace(90)
  let signal
  const hung=s=>{signal=s;return new Promise(()=>{})}
  assert.equal((await trace.run('snapshot',20,hung)).status,'timeout')
  assert.equal(signal.aborted,true)
  let started=false
  assert.equal((await trace.run('generation',900,()=>{started=true;return Promise.resolve(1)},80)).status,'budget')
  assert.equal(started,false)
  assert.equal((await trace.run('web_answer',900,hung)).status,'budget')
  assert.equal(signal.aborted,true)
  assert.equal(trace.stages.web_answer.status,'budget')
})

test('independent judges do not see adjacent passages, and missing, foreign or invalid scores never count as support',async()=>{
  const {verificationInput,scoresFor,SUPPORT_THRESHOLD}=await import('../src/claim-verifier.ts')
  const packet=verificationInput([{claim:'Có hai clustered index.',evidence:['A table supports only one clustered index.']}])
  assert.equal(packet.model,'clef-2')
  assert.deepEqual(Object.keys(packet.questions),['c1'])
  assert.deepEqual(JSON.parse(packet.state),{c1:{claim:'Có hai clustered index.',evidence:['A table supports only one clustered index.']}})
  assert.ok(packet.questions.c1.instructions.includes('number'))
  const item=noul=>({type:'noul',noul})
  assert.deepEqual(scoresFor({answers:{c1:item(0.05),c2:item(0.97)}},2),[0.05,0.97])
  assert.equal(scoresFor({answers:{c1:item(0.95)}},2),null)
  assert.equal(scoresFor({answers:{c1:item(1),c3:item(1)}},2),null)
  assert.equal(scoresFor({answers:{c1:item('1')}},1),null)
  assert.equal(scoresFor({answers:{c1:item(1.01)}},1),null)
  assert.equal(SUPPORT_THRESHOLD,0.8)
})

test('semantic benchmark balances calibration and holdout positives and near-miss negatives',()=>{
  const fixtures=JSON.parse(readFileSync(new URL('../eval/verify-claim-fixtures.json',import.meta.url),'utf8'))
  assert.equal(new Set(fixtures.map(x=>x.id)).size,16)
  for(const split of ['calibration','holdout']){
    const rows=fixtures.filter(x=>x.split===split)
    assert.equal(rows.length,8);assert.equal(rows.filter(x=>x.supported).length,4)
  }
})

test('web answer judge is batched, gates output on every claim, and fails closed when unavailable',async()=>{
  const {req,env,db}=fixture()
  db.exec(readFileSync(new URL('../migrations/0006_web_evidence.sql',import.meta.url),'utf8'))
  env.WEB_DOCS='1';env.WEB_EVIDENCE_CONTRACT='1';env.WEB_VERIFY_CLAIMS='1';env.RERANK_MODEL='rank';env.WEB_NATIVE_JSON='1';env.LLM_MODEL='@cf/google/gemma-4-26b-a4b-it'
  const url='https://kafka.apache.org/intro/'
  const body='Producers publish events to topics. Consumers read them. Topics are partitioned across brokers.'
  db.prepare('INSERT INTO web_evidence VALUES (?,?,?,?,?)').run(url,'Kafka','Main Concepts and Terminology',body,Math.floor(Date.now()/1000))
  let score=0.90;let judgeCalls=0
  env.AI.run=async(model,input)=>{
    if(model==='emb')return {data:[[1]]}
    if(model==='rank')return {response:[{id:0,score:.91}]}
    if(model==='@cf/cloudflare/clef-2'){
      judgeCalls++
      assert.deepEqual(JSON.parse(input.state).c1.evidence,['Producers publish events to topics.'])
      if(score<0)throw new Error('offline')
      return {answers:{c1:{type:'noul',noul:0.92},c2:{type:'noul',noul:score}}}
    }
    assert.equal(input.response_format?.type,'json_schema')
    return {response:{status:'supported',claims:[
      {text:'Producer ghi vào topic.',evidenceIds:['S1.1']},
      {text:'Consumer đọc sự kiện.',evidenceIds:['S1.2']},
    ]}}
  }
  const ask=()=>req('/ask',{question:'Kafka gồm?'},{Authorization:'Bearer test-fallback-key'}).then(r=>r.json())
  const accepted=await ask()
  assert.equal(accepted.reason,'web_grounded')
  assert.equal(accepted.web.verification,'passed')
  assert.equal(judgeCalls,1)
  score=0.40
  const unsupported=await ask()
  assert.equal(unsupported.reason,'web_reference')
  assert.equal(unsupported.check,'verify_unsupported')
  assert.equal(unsupported.grounded,false)
  assert.doesNotMatch(unsupported.answer,/Consumer đọc/)
  score=-1
  const down=await ask()
  assert.equal(down.reason,'web_reference')
  assert.equal(down.check,'verify_error')
  assert.equal(db.prepare('SELECT content FROM web_evidence').get().content,body)
})

test('premise guidance is domain-neutral and does not treat missing evidence as a contradiction',async()=>{
  const {EVIDENCE_SYSTEM}=await import('../src/evidence-answer.ts')
  assert.match(EVIDENCE_SYSTEM,/the cited source explicitly contradicts that premise/)
  assert.match(EVIDENCE_SYSTEM,/neither answers nor explicitly contradicts/)
  assert.doesNotMatch(EVIDENCE_SYSTEM,/SQL Server|Kafka|Airflow/)
})

test('release lookup strips guessed versions from ranking but keeps the subject and never broadens general one-word searches',async()=>{
  const {discoverDocs,webRankingQuery}=await import('../src/web.ts')
  const question='Tại sao TaskFlow API chỉ mới xuất hiện trong Airflow 3.0?'
  assert.match(webRankingQuery(question),/taskflow api.*version/)
  assert.doesNotMatch(webRankingQuery(question),/3\.0/)
  assert.ok(discoverDocs('TaskFlow ra mắt chính xác ngày nào?').some(u=>u.includes('taskflow')))
  assert.deepEqual(discoverDocs('TaskFlow có tốt không?'),[])
  const original='TaskFlow API hỗ trợ truyền dữ liệu như thế nào?'
  assert.equal(webRankingQuery(original),original)
})

test('native JSON schema limits outputs to the same evidence contract as the validator',async()=>{
  const {evidenceResponseFormat}=await import('../src/evidence-answer.ts')
  const schema=evidenceResponseFormat.json_schema
  assert.equal(evidenceResponseFormat.type,'json_schema')
  assert.equal(schema.additionalProperties,false)
  assert.deepEqual(schema.properties.status.enum,['supported','insufficient'])
  assert.deepEqual(schema.properties.claims.items.required,['text','evidenceIds'])
})

test('curated fast mode alters only the built-in model when gated and requested',async()=>{
  const {req,env,db}=fixture()
  env.CURATED_FAST_MODE='trial';env.LLM_MODEL='@cf/google/gemma-4-26b-a4b-it'
  db.prepare('INSERT INTO chunks_fts(chunk_id,source,title,heading,content) VALUES (?,?,?,?,?)').run('base','k.md','Warehouse','Keys','Warehouse uses lookup surrogate keys.')
  let options;let judgeCalls=0
  env.AI.run=async(model,input)=>{
    if(model==='emb')return {data:[[1]]}
    if(model==='@cf/cloudflare/clef-2'){judgeCalls++;return {answers:{c1:{type:'noul',noul:0.98}}}}
    options=input
    if(input.response_format)return {response:{status:'supported',claims:[{text:'Kho dữ liệu dùng khóa thay thế.',evidenceIds:['S1.1']}]}}
    return {response:'SUPPORTED\nKho dữ liệu dùng khóa thay thế. [Source 1]'}
  }
  const ask=(fastCurated)=>req('/ask',{question:'Warehouse surrogate keys',fastCurated},{Authorization:'Bearer test-fallback-key'}).then(r=>r.json())
  assert.equal((await ask(false)).curatedMode,'standard')
  assert.equal(options.chat_template_kwargs,undefined)
  const fast=await ask(true)
  assert.equal(fast.curatedMode,'fast')
  assert.equal(fast.grounded,true)
  assert.equal(fast.verification,'passed')
  assert.equal(judgeCalls,1)
  assert.equal(options.chat_template_kwargs.enable_thinking,false)
  env.CURATED_FAST_MODE='off'
  assert.equal((await ask(true)).curatedMode,'standard')
  assert.equal(options.chat_template_kwargs,undefined)
})

test('pinned definition anchors favor the exact defining passage, not a secondary mention',async()=>{
  const {primaryDefinition}=await import('../src/faq.ts')
  const good={source:'knowledge/Engineering/rag-pipeline.md',title:'Hybrid Search',heading:'',content:'**Hybrid search** kết hợp dense retrieval với sparse retrieval rồi trộn kết quả.',chunk_id:'a',score:0}
  assert.match(primaryDefinition('Hybrid search trong RAG là gì?',good),/^Hybrid search kết hợp/)
  assert.equal(primaryDefinition('Hybrid search trong Kafka là gì?',good),null)
  assert.equal(primaryDefinition('Hybrid search triển khai thế nào?',good),null)
  assert.equal(primaryDefinition('Hybrid search là gì?',{...good,title:'GraphRAG'}),null)
  assert.equal(primaryDefinition('Hybrid search là gì?',{...good,content:'**Lưu ý:** Hybrid search là phương pháp đi kèm với một số hệ thống.'}),null)
  assert.equal(primaryDefinition('Hybrid search là gì?',{...good,content:good.content+' [Source 9]'}),null)
})

test('single-version scoped fast candidates exclude same-family siblings without dropping contrasts or other documents',async()=>{
  const {scopeCuratedVariant}=await import('../src/variant-scope.ts')
  const row=(title,id,source='scd')=>({...makeRow(id,'passage'),title,source})
  const inputs=[row('Type 1 SCD','old'),row('Type 2 SCD','wanted'),row('Type 3 SCD','other'),row('Type 1 CDC','another','cdc'),row('Unqualified context','u')]
  assert.deepEqual(scopeCuratedVariant('SCD Type 2 lưu lịch sử thế nào?',inputs).map(x=>x.chunk_id),['wanted','another','u'])
  assert.deepEqual(scopeCuratedVariant('SCD loại 2 lưu lịch sử thế nào?',inputs).map(x=>x.chunk_id),['wanted','another','u'])
  assert.equal(scopeCuratedVariant('So sánh SCD Type 2 với Type 1',inputs),inputs)
  assert.equal(scopeCuratedVariant('SCD Type 4 là gì?',inputs),inputs)
})

test('contrasting variants get the standard path even when a caller opts into fast',async()=>{
  const {comparesVariants}=await import('../src/variant-scope.ts')
  assert.equal(comparesVariants('So sánh SCD Type 2 với Type 1.'),true)
  assert.equal(comparesVariants('Loại 2 khác kiểu 1 thế nào?'),true)
  assert.equal(comparesVariants('Type 2 khác Type 2 thế nào?'),false)
  assert.equal(comparesVariants('ETL và ELT khác nhau thế nào?'),false)
  const {req,env,db}=fixture()
  env.CURATED_FAST_MODE='trial';env.LLM_MODEL='@cf/google/gemma-4-26b-a4b-it'
  db.prepare('INSERT INTO chunks_fts(chunk_id,source,title,heading,content) VALUES (?,?,?,?,?)').run('base','k.md','SCD','Types','SCD Type 1 overwrites. SCD Type 2 adds a row.')
  let options
  env.AI.run=async(model,input)=>model==='emb'?{data:[[1]]}:(options=input,{response:'SUPPORTED\nType 1 ghi đè. [Source 1]'})
  const d=await req('/ask',{question:'So sánh SCD Type 2 với Type 1.',fastCurated:true},{Authorization:'Bearer test-fallback-key'}).then(r=>r.json())
  assert.equal(d.curatedMode,'standard')
  assert.equal(d.curatedRoute,'contrast')
  assert.equal(options.response_format,undefined)
})

test('direct contrast requires both explicit leads in the same release chapter and exact question scope',async()=>{
  const {directVariantContrast}=await import('../src/variant-scope.ts')
  const doc='knowledge/modeling/scd.md'
  const row=(title,content,source=doc)=>({title,content,heading:null,source})
  const one=row('Type 1 SCD — overwrite','**Type 1 SCD là gì?** Đây là cách ghi đè giá trị hiện tại, không ghi lại các thay đổi lịch sử.')
  const two=row('Type 2 SCD với dbt snapshot','Type 2 giữ toàn bộ lịch sử bằng cách thêm một row mới mỗi lần thay đổi, kèm valid_from và valid_to. Ví dụ cấu hình:')
  assert.equal(directVariantContrast('So sánh SCD Type 2 với Type 1.',[one,two]).length,2)
  assert.match(directVariantContrast('So sánh SCD Type 2 với Type 1.',[one,two])[0].text,/Type 2 giữ.*valid_to\.$/)
  assert.deepEqual(directVariantContrast('So sánh SCD Type 2 với Type 1 cho chi phí lưu trữ.',[one,two]),[])
  assert.deepEqual(directVariantContrast('So sánh SCD Type 2 với Type 1.',[one,{...two,source:'knowledge/other/scd.md'}]),[])
  assert.deepEqual(directVariantContrast('So sánh SCD Type 2 với Type 1.',[one]),[])
  assert.deepEqual(directVariantContrast('So sánh SCD Type 2 với Type 1.',[one,{...two,content:'Trong ghi chú này, Type 2 lưu toàn bộ lịch sử và Type 1 không lưu lịch sử.'}]),[])
})

const roadmap='Một lộ trình cụ thể học AI Engineer'
const fallbackAuth={Authorization:'Bearer test-fallback-key'}
const openFallback={fallbackModelId:'temporary',fallbackCustom:{provider:'openrouter',model:'vendor/test-model',key:'fake-provider-key'}}
const complete=(content,annotations=[],finish_reason='stop')=>Response.json({
  choices:[{finish_reason,message:{content,annotations}}],
})
test('roadmap miss uses one bounded OpenRouter search call, labeled and never written',async t=>{
  const {req,env,db}=fixture()
  db.exec(readFileSync(new URL('../migrations/0006_web_evidence.sql',import.meta.url),'utf8'))
  env.WEB_DOCS='1';env.RERANK_MODEL='rank'
  const fetchMock=t.mock.method(globalThis,'fetch',async(url,options)=>{
    assert.equal(url,'https://openrouter.ai/api/v1/chat/completions')
    assert.equal(options.headers.Authorization,'Bearer fake-provider-key')
    assert.equal(options.redirect,'error')
    const sent=JSON.parse(options.body)
    assert.deepEqual(sent.messages.filter(x=>x.role==='user'),[{role:'user',content:roadmap}])
    assert.deepEqual(sent.tools,[{type:'openrouter:web_search',parameters:{engine:'exa',max_results:3,max_uses:1}}])
    assert.equal(sent.max_tool_calls,1)
    return complete('Tuần 1: Python và API. Tuần 2: xây RAG có kiểm thử.',[
      {type:'url_citation',url_citation:{url:'https://scikit-learn.org/stable/',title:'Scikit-learn'}},
      {type:'url_citation',url:'https://scikit-learn.org/stable/'},
      {type:'url_citation',url:'javascript:alert(1)'},
      {type:'url_citation',url:'https://secret@example.org/'},
      {type:'fabricated',url:'https://example.org/not-a-citation'},
    ])
  })
  assert.equal((await req('/ask',{question:roadmap,...openFallback})).status,401)
  const unconfigured=await(await req('/ask',{question:roadmap},fallbackAuth)).json()
  assert.equal(unconfigured.reason,'no_relevant')
  assert.equal(fetchMock.mock.callCount(),0)
  const res=await req('/ask',{question:roadmap,...openFallback},fallbackAuth)
  const value=await res.json()
  assert.equal(res.status,200)
  assert.equal(value.reason,'api_fallback')
  assert.equal(value.fallback.state,'provider_references')
  assert.equal(value.provider,'openrouter')
  assert.equal(value.grounded,false)
  assert.match(value.answer,/Tuần 1/)
  assert.deepEqual(value.sources.map(x=>x.source),['https://scikit-learn.org/stable/'])
  assert.equal(fetchMock.mock.callCount(),1)
  assert.equal(db.prepare('SELECT count(*) n FROM web_evidence').get().n,0)
})
test('Gemini fallback only receives the question and has no fictitious web attribution',async t=>{
  const {req,env,db}=fixture()
  env.MODEL_PROFILES=JSON.stringify([{id:'my-gemini',name:'Gemini riêng',provider:'gemini',key:'sample-key',model:'test-gemini'}])
  db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('ai','private.md','AI Engineer','','Nội dung không chia sẻ.', '{}')
  env.AI.run=async model=>model==='emb'?{data:[[1]]}:{response:'INSUFFICIENT'}
  const fetchMock=t.mock.method(globalThis,'fetch',async(url,{body})=>{
    assert.equal(url,'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions')
    const sent=JSON.parse(body)
    assert.ok(!sent.tools)
    assert.doesNotMatch(body,/Nội dung không chia sẻ/)
    assert.deepEqual(sent.messages.filter(x=>x.role==='user'),[{role:'user',content:roadmap}])
    return complete('Bắt đầu từ Python và viết một ứng dụng RAG nhỏ.',[{type:'url_citation',url:'https://example.org/'}])
  })
  const d=await(await req('/ask',{question:roadmap,fallbackModelId:'my-gemini'},fallbackAuth)).json()
  assert.equal(d.reason,'api_fallback')
  assert.equal(d.fallback.state,'unverified')
  assert.deepEqual(d.sources,[])
  assert.equal(fetchMock.mock.callCount(),1)
})
test('fallback surfaces only safe provider codes and does not retry billed calls',async t=>{
  const {req}=fixture()
  const outcomes=[new Response('hidden upstream message', {status:401}),
    new Response('hidden upstream message', {status:402}), new Response('', {status:429}),
    Response.json({error:{code:503,message:'hidden upstream message'}}), complete('Dở dang',[],'length'),
    new Error('hidden upstream network message')]
  let calls=0
  t.mock.method(globalThis,'fetch',async()=>{
    const outcome=outcomes[calls++]
    if(outcome instanceof Error)throw outcome
    return outcome
  })
  for(const [state,httpStatus] of [['provider_http',401],['provider_http',402],['provider_http',429],
    ['provider_http',503],['truncated',undefined],['transport',undefined]]){
    const response=await req('/ask',{question:roadmap,...openFallback},fallbackAuth)
    const d=await response.json()
    assert.equal(d.reason,'no_relevant')
    assert.equal(d.fallback.state,state)
    assert.equal(d.fallback.httpStatus,httpStatus)
    assert.equal(d.fallback.provider,'openrouter')
    assert.equal(d.grounded,false)
    assert.deepEqual(d.sources,[])
    assert.doesNotMatch(JSON.stringify(d),/hidden upstream message|fake-provider-key/)
  }
  assert.equal(calls,outcomes.length)
})
test('choosing fallback does not call it on a grounded answer, bad profile, or local outage',async t=>{
  const {req,env,db}=fixture()
  const f=t.mock.method(globalThis,'fetch',()=>{throw new Error('No external call expected')})
  db.prepare('INSERT INTO chunks_fts VALUES (?,?,?,?,?,?)').run('oltp','oltp.md','OLTP','','OLTP ghi giao dịch.', '{}')
  const good=await(await req('/ask',{question:'OLTP là gì?',...openFallback},fallbackAuth)).json()
  assert.equal(good.grounded,true)
  assert.equal((await req('/ask',{question:roadmap,fallbackModelId:'invalid'},fallbackAuth)).status,422)
  env.AI.run=async()=>{throw new Error('embedding unavailable')}
  const failure=await req('/ask',{question:roadmap,...openFallback},fallbackAuth)
  assert.equal(failure.status,503)
  assert.equal((await failure.json()).reason,'retrieval_unavailable')
  assert.equal(f.mock.callCount(),0)
})

test('setup can add both prefilled OpenRouter models with one tab-only key',async()=>{
  const {req}=fixture()
  const html=await(await req('/')).text()
  const script=html.match(/<script nonce="[^"]+">([\s\S]+?)<\/script>/)[1]
  const el=new Map()
  function get(id){
    if(!el.has(id))el.set(id,{id,value:id==='modelPreset'?'custom':'',hidden:false,options:[],dataset:{},
      replaceChildren(...items){this.options=items;this.value=items[0]?.value??''},
      add(item){if(!this.options.length)this.value=item.value;this.options.push(item)},
      reset(){for(const key of ['key','alias','modelName'])get(key).value='';get('modelPreset').value='custom'},
      setCustomValidity(v){this.validity=v},reportValidity(){this.reported=true},
    })
    return el.get(id)
  }
  const box=vm.createContext({
    document:{getElementById:get,querySelectorAll:()=>[]},
    Option:class{constructor(text,value){this.text=text;this.value=value}},
    fetch:()=>{throw Error('Configuring a model must not call APIs')},
  })
  vm.runInContext(script.slice(0,script.indexOf('window.addEventListener'))+
    ';state.saved=[{id:"cloudflare",provider:"cloudflare",model:"gemma",name:"Cloudflare"}];renderModels("cloudflare");',box)
  assert.equal(get('fallbackModel').value,'')
  get('modelPreset').value='both';get('modelPreset').onchange()
  assert.equal(get('modelName').disabled,true)
  assert.equal(get('customFields').hidden,true)
  const ev={preventDefault(){}}
  get('profile').onsubmit(ev)
  assert.equal(get('fallbackModel').options.length,1,'empty key must not add presets')
  get('key').value='fake-provider-key'
  get('profile').onsubmit(ev)
  assert.equal(get('model').value,'cloudflare')
  assert.equal(get('fallbackModel').value,'local-preset-muse')
  assert.deepEqual(get('fallbackModel').options.map(o=>o.value),['','local-preset-muse','local-preset-router'])
  assert.equal(vm.runInContext('state.custom.get("local-preset-muse").model',box),'meta/muse-ember-1.1:free')
  assert.equal(vm.runInContext('state.custom.get("local-preset-router").model',box),'openrouter/free')
  assert.ok(vm.runInContext('[...state.custom.values()].every(p=>p.key==="fake-provider-key"&&p.provider==="openrouter")',box))
  assert.equal(get('modelName').disabled,false,'manual setup returns after reset')
  assert.equal(get('key').value,'')
  get('modelPreset').value='router';get('modelPreset').onchange();get('key').value='fake-provider-key'
  get('profile').onsubmit(ev)
  assert.equal(get('fallbackModel').value,'local-preset-router')
  assert.equal(get('fallbackModel').options.length,3,'repeat does not create duplicate entries')
})
