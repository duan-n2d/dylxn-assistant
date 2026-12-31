// Replay production source selection against cached scores, with no cloud calls.
// --refresh-cache reads the two response files from a separately authorized AI run.
import { readFileSync, writeFileSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import { buildMatchQuery, fuse } from '../src/rag.ts'
import { RERANK_LIMIT, selectRelevant } from '../src/relevance.ts'
const read=p=>JSON.parse(readFileSync(p,'utf8'))
const fixturePath=new URL('./retrieval-vi.json',import.meta.url)
const cachePath=new URL('./retrieval-vi-scores.json',import.meta.url)
const f=read(fixturePath)
if(process.argv.includes('--refresh-cache')){
  const vec=read('/tmp/dylxn-retrieval-embeddings.json')
  const rank=read('/tmp/dylxn-retrieval-rerank.json')
  function cos(x,y){let v=0,a=0,b=0;for(let i=0;i<x.length;i++){v+=x[i]*y[i];a+=x[i]**2;b+=y[i]**2}return v/Math.sqrt(a*b)}
  const score=Object.fromEntries(f.queries.map(q=>[q.id,{
    semantic:f.documents.map(d=>cos(vec[d.id],vec[q.id])),
    rerank:f.documents.map((_,i)=>rank[q.id].response.find(x=>x.id===i)?.score??0),
  }]))
  writeFileSync(cachePath,JSON.stringify({embedding:'@cf/baai/bge-m3',reranker:'@cf/baai/bge-reranker-base',score},null,2)+'\n')
}
const scores=read(cachePath).score
const db=new DatabaseSync(':memory:');db.exec(readFileSync(new URL('../migrations/0001_init.sql',import.meta.url),'utf8'))
const corpus=f.documents.map(d=>({chunk_id:d.id,title:d.title,source:d.id+'.md',heading:null,content:d.content}))
for(const d of corpus)db.prepare('INSERT INTO chunks_fts VALUES(?,?,?,?,?,?)').run(d.chunk_id,d.source,d.title,'',d.content,'{}')
const byId=id=>corpus.find(x=>x.chunk_id===id)
const equal=(a,b)=>a.length===b.length&&a.every(i=>b.includes(i))
const results=[]
for(const q of f.queries){
 const s=scores[q.id]
 const semantic=corpus.map((d,i)=>({...d,score:s.semantic[i]})).sort((a,b)=>b.score-a.score)
 const lexical=db.prepare('SELECT chunk_id,bm25(chunks_fts) score FROM chunks_fts WHERE chunks_fts MATCH ? ORDER BY score')
  .all(buildMatchQuery(q.question)).map(x=>({...byId(x.chunk_id),score:-x.score}))
 const pool=fuse(semantic,lexical,RERANK_LIMIT)
 const rerank=pool.map((v,i)=>({id:i,score:s.rerank[corpus.findIndex(c=>c.chunk_id===v.chunk_id)]}))
 const before=pool.slice(0,5).map(x=>x.chunk_id)
 const after=selectRelevant(pool,rerank,5).map(x=>x.chunk_id)
 results.push({id:q.id,set:q.set,expected:q.expected,before,after,beforeOk:equal(before,q.expected),afterOk:equal(after,q.expected)})
}
for (const set of ['all','calibration','holdout','validation']){
 const items=results.filter(r=>set==='all'||r.set===set)
 const old=items.filter(x=>x.beforeOk).length,newCount=items.filter(x=>x.afterOk).length
 const extras=mode=>items.flatMap(r=>r[mode].filter(x=>!r.expected.includes(x))).length
 const found=mode=>items.flatMap(r=>r[mode].filter(x=>r.expected.includes(x))).length
 const possible=items.flatMap(x=>x.expected).length
 const empty=items.filter(x=>!x.expected.length)
 console.log(set,JSON.stringify({total:items.length,exactSet:[old,newCount],correctSources:[found('before'),found('after'),possible],extraSources:[extras('before'),extras('after')],noSource:[empty.filter(x=>!x.before.length).length,empty.filter(x=>!x.after.length).length,empty.length]}))
}
for (const x of results.filter(x=>!x.afterOk)) console.log('MISS',JSON.stringify(x))
if(process.argv.includes('--details'))for(const x of results)console.log(JSON.stringify(x))

if(!results.length||results.some(x=>!x.afterOk))process.exitCode=1
