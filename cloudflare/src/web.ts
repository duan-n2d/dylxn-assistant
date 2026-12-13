import catalog from './web-catalog.json' with { type: 'json' }
import type { Retrieved } from './rag'

export type Evidence = {url:string; title:string; heading:string; content:string; fetched_at:number}
export type WebCandidate = Retrieved & {evidence:Evidence; cached:boolean}
const AIRFLOW='https://airflow.apache.org/docs/apache-airflow/stable/'
const DBT='https://docs.getdbt.com/'
const DUCK='https://duckdb.org/docs/stable/'
const SQL='https://learn.microsoft.com/en-us/sql/relational-databases/indexes/'
const KAFKA='https://kafka.apache.org/'
const scope = [[KAFKA,/\b(?:apache\s+)?kafka\b/i],[AIRFLOW, /\bairflow\b/i],[DBT,/\bdbt\b/i],[DUCK,/\bduckdb\b/i],[SQL,/\bsql\s*server\b/i]] as const
const allowed = new Map(catalog.map(([url,title])=>[url,title]))
const week = 7*86400
export const fetchLimit=3
const fillers = new Set('a an and are about can do does did for from how in is of on or the to what where when why with work works working use using used it its and as by there this that be between than vs difference explain examples example different get i should many one two la gi nao sao nhu the nao tai sao co bao nhieu su dung hoat dong cach voi trong cua khac giua cho minh biet hay noi tu ve tren duoi duoc khong khi va cac can lam thi mot nhung vai tro airflow dbt duckdb server kafka apache'.split(' '))
const words=(s:string)=>s.toLowerCase().match(/[\p{L}\p{N}]+/gu)??[]
const stem=(w:string)=>w.length>4?w.replace(/(x)es$/u,'$1').replace(/(?:ing|s)$/u,''):w
export function queryTerms(q:string) {
  const withoutVendor=q.replace(/\bsql\s+server\b/gi,'')
  return [...new Set(words(withoutVendor).filter(t=>/^[a-z][a-z0-9]{2,}$/u.test(t)&&!fillers.has(t)).map(stem))].slice(0,16)
}
function tokens(s:string){return new Set(words(s).map(stem))}
function matches(terms:string[],text:string){const keys=tokens(text);return terms.filter(t=>keys.has(t)).length}
const overviewRoutes=[
  {name:'Apache Kafka',label:/^(?:apache )?kafka\b/,url:KAFKA+'intro/',
    components:'main concepts and terminology', definition:'apache kafka'},
  {name:'Apache Airflow',label:/^(?:apache )?airflow\b/,url:AIRFLOW+'core-concepts/overview.html',
    components:'architecture overview',definition:'architecture overview'},
] as const
const normalizeIntent=(q:string)=>q.normalize('NFD').replace(/\p{M}/gu,'').toLowerCase()
  .replace(/đ/g,'d').replace(/[^a-z0-9 ]/g,' ').replace(/\s+/g,' ').trim()

export function overviewRoute(q:string) {
  const normalized=normalizeIntent(q)
  for(const route of overviewRoutes){
    if(!route.label.test(normalized))continue
    const tail=normalized.replace(route.label,'').trim()
    const components=/^(?:gom(?: (?:gi|nhung gi|nhung thanh phan nao|cac thanh phan nao))?|co nhung thanh phan nao|co cac thanh phan nao|thanh phan(?: chinh)?|kien truc|components|architecture)$/.test(tail)
    if(components||/^(?:la gi|tong quan|gioi thieu|overview)$/.test(tail)){
      return {url:route.url,name:route.name,heading:components?route.components:route.definition,components}
    }
  }
  return null
}

// Search for the underlying subject, not a proposed version/date that may be false.
function releaseIntent(q:string){
  return /\b(?:ra mat|xuat hien|gioi thieu|introduced|release date|first released|released in|ra doi|phien ban dau tien)\b/.test(normalizeIntent(q))
}
export function webRankingQuery(q:string){
  const route=overviewRoute(q)
  if(!route){
    if(releaseIntent(q)){
      const terms=queryTerms(q)
      if(terms.length)return terms.join(' ')+' introduction and version first released'
    }
    return q
  }
  return route.components?'What are the main components of '+route.name+' and how are they related?':'What is '+route.name+'?'
}

const index=catalog.map(([url,title])=>{
  const slug=url.split('?')[0].replace(/\/$/,'').split('/').at(-1)!.replace(/\.html$/,'')
  // "deferring" -> "defer" is handled by the official Sphinx title, not query-specific aliases.
  return {url,title,slug,slugKeys:tokens(slug),titleKeys:tokens(title)}
})

/** Local discovery never sends a raw question (or a model-generated URL) to a website. */
export function discoverDocs(q:string):string[] {
  const overview=overviewRoute(q)
  if(overview&&allowed.has(overview.url))return [overview.url]
  const terms=queryTerms(q)
  const vendors=scope.filter(([,re])=>re.test(q)).map(([prefix])=>prefix)
  if(!terms.length)return []
  // Allow a single unscoped identifier only on a clear release-intent query
  // and when the catalog names that exact identifier in very few documents.
  const rare=terms.length===1&&!vendors.length&&releaseIntent(q)&&index.filter(x=>x.slugKeys.has(terms[0])||x.titleKeys.has(terms[0])).length<=5
  if(terms.length===1&&!vendors.length&&!rare)return []
  return index.filter(x=>!vendors.length||vendors.some(v=>x.url.startsWith(v)))
    .map(x=>{
      const matched=terms.filter(t=>x.slugKeys.has(t)||x.titleKeys.has(t)).length
      const exact=terms.filter(t=>x.slugKeys.has(t)).length
      const eligible=matched>=Math.max(vendors.length||rare?1:2,Math.ceil(terms.length*0.55))
      return {url:x.url,score:eligible?matched*5+exact*2-(x.slugKeys.size+x.titleKeys.size)*0.12:0}
    })
    .filter(x=>x.score>0).sort((a,b)=>b.score-a.score||a.url.localeCompare(b.url)).slice(0,fetchLimit).map(x=>x.url)
}

const tidy=(s:string)=>s.replace(/&(amp|lt|gt|quot|nbsp|#x27|#39);/g,m=>({'&amp;':'&','&lt;':'<','&gt;':'>','&quot;':'"','&nbsp;':' ','&#x27;':"'",'&#39;':"'"})[m]??m)
  .replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g,' ').replace(/\s+/g,' ').trim()
const sectionSelector=(url:string)=>url.startsWith(KAFKA)?'main.td-main':url.startsWith(AIRFLOW)?'.rst-content':url.startsWith(DBT)?'.theme-doc-markdown':url.startsWith(DUCK)?'main, #main_content, .wrap, .content':'main, #main'

async function boundedHtml(response:Response, cap:number) {
  const reader=response.body?.getReader()
  if(!reader) return ''
  let size=0,html=''
  const decoder=new TextDecoder()
  try {
    for(;;){
      const {done,value}=await reader.read()
      if(done)return html+decoder.decode()
      size+=value.byteLength
      if(size>cap)throw new Error('Document too large')
      html+=decoder.decode(value,{stream:true})
    }
  } finally {
    await reader.cancel().catch(()=>{})
  }
}

export async function readPublicDoc(url:string, q:string, signal?:AbortSignal):Promise<Evidence|null> {
  // No redirects, authorization, cookies, user query or request fields forwarded.
  if(!allowed.has(url))return null
  const response=await fetch(url,{redirect:'manual',signal:signal?AbortSignal.any([signal,AbortSignal.timeout(4200)]):AbortSignal.timeout(4200)})
  if(!response.ok||!/^text\/html\b/i.test(response.headers.get('content-type')??''))return null
  const html=await boundedHtml(response,1_500_000)
  if(!html)return null
  const terms=queryTerms(q)
  const section=sectionSelector(url).split(', ').flatMap(sel=>['h1','h2','h3','p'].map(tag=>sel+' '+tag)).join(', ')
  const blocks:{heading:string;body:string}[]=[]
  let heading='', title='', chunks: string[]=[]
  const rw=new HTMLRewriter().on(section,{
    element(el){
      chunks=[]
      const kind=el.tagName
      el.onEndTag(()=>{
        const value=tidy(chunks.join('')).replace(/[¶#]$/u,'').trim()
        if(!value)return
        if(kind==='h1'&&!title)title=value
        if(kind!=='p'){heading=value;return}
        if(value.length>=40&&blocks.length<400)blocks.push({heading,body:value})
      })
    },
    text(part){if(chunks.length<100)chunks.push(part.text.slice(0,3000))},
  })
  await rw.transform(new Response(html)).arrayBuffer()
  const overview=overviewRoute(q)
  if(overview?.url===url&&title){
    const relevant=blocks.filter(b=>normalizeIntent(b.heading).includes(overview.heading))
    if(relevant.length){
      const key=normalizeIntent(relevant[0].heading)
      const passages=relevant.filter(b=>normalizeIntent(b.heading)===key).map(b=>b.body)
      return {url,title:overview.name+' · '+title,heading:relevant[0].heading.slice(0,180),
        content:passages.join(' ').slice(0,2950).trim(),fetched_at:Math.floor(Date.now()/1000)}
    }
  }
  const ranked=blocks.map((b,i)=>{
    const neighbors=blocks.slice(i,i+3).filter(x=>x.heading===b.heading)
    const content=neighbors.map(x=>x.body).join(' ').slice(0,1800).trim()
    const score=4*matches(terms,content)+2*matches(terms,b.heading)
    return {heading:b.heading,content,score,i}
  }).filter(x=>matches(terms,x.content)>0)
    .sort((a,b)=>b.score-a.score||a.i-b.i)
  const hit=ranked[0]
  if(!hit||!title)return null
  return {url,title:title.slice(0,180),heading:hit.heading.slice(0,180),content:hit.content,fetched_at:Math.floor(Date.now()/1000)}
}

export async function retrieveWeb(db:D1Database,q:string,signal?:AbortSignal):Promise<{candidates:WebCandidate[];state:string}> {
  const urls=discoverDocs(q)
  if(!urls.length)return {candidates:[],state:'no_match'}
  const cutoff=Math.floor(Date.now()/1000)-week
  const results=await db.prepare(
    'SELECT url,title,heading,content,fetched_at FROM web_evidence WHERE fetched_at>=? AND url IN ('+urls.map(()=>'?').join(',')+')'
  ).bind(cutoff,...urls).all<Evidence>()
  const terms=queryTerms(q)
  const overview=overviewRoute(q)
  const saved=new Map(results.results.filter(x=>overview?.url===x.url
    ?normalizeIntent(x.heading).includes(overview.heading)
    :matches(terms,x.content)>=Math.max(1,Math.ceil(terms.length*0.55))).map(x=>[x.url,x]))
  const found=await Promise.allSettled(urls.map(async url=>{
    const cached=saved.get(url)
    const evidence=cached??await readPublicDoc(url,q,signal)
    if(!evidence)return null
    return {chunk_id:url,source:url,title:evidence.title,heading:evidence.heading,content:evidence.content,
      score:0,keyword:null,semantic:null,evidence,cached:!!cached} satisfies WebCandidate
  }))
  const candidates=found.flatMap(x=>x.status==='fulfilled'&&x.value?[x.value]:[])
  return {candidates,state:candidates.length?'found':found.some(x=>x.status==='rejected')?'unavailable':'no_match'}
}

export function rankWeb(candidates:WebCandidate[],result:unknown) {
  const scores=(result as {response?:{id:number;score:number}[]}|null)?.response
  if(!Array.isArray(scores))return []
  return scores.filter(x=>Number.isInteger(x?.id)&&x.id>=0&&x.id<candidates.length&&Number.isFinite(x.score)&&x.score>=0.30&&x.score<=1)
    .sort((a,b)=>b.score-a.score)
    .filter((x,i,all)=>all.findIndex(y=>x.id===y.id)===i).slice(0,2)
    .map(({id,score})=>({...candidates[id],score}))
}

export async function saveWebEvidence(db:D1Database, selected:WebCandidate[]) {
  const writes=selected.filter(x=>!x.cached&&allowed.has(x.source)).map(({evidence:e})=>db.prepare(`
    INSERT INTO web_evidence(url,title,heading,content,fetched_at) VALUES (?,?,?,?,?)
    ON CONFLICT(url) DO UPDATE SET title=excluded.title,heading=excluded.heading,content=excluded.content,fetched_at=excluded.fetched_at
    WHERE web_evidence.fetched_at<excluded.fetched_at
  `).bind(e.url,e.title,e.heading,e.content,e.fetched_at))
  return writes.length ? (await db.batch(writes)).filter(row=>row.meta.changes>0).length : 0
}
