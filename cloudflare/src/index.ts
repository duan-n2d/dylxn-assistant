import { Hono } from 'hono'
import { buildGroundedContext, buildMatchQuery, fuse, SYSTEM_PROMPT, userPrompt, type Candidate } from './rag'
import { PAGE } from './page'
import { normalizeStudyQuestion, primaryDefinition, verifiedDefinition } from './faq'
import { studySearchQuery } from './search-query'
import { citationNumbers, citeVerbatim, readAnswer } from './answer'
import { rankWeb, retrieveWeb, saveWebEvidence, webRankingQuery } from './web'
import { EVIDENCE_SYSTEM, evidencePacket, evidenceResponseFormat, renderEvidenceAnswer, validateEvidenceAnswer } from './evidence-answer'
import { VERIFIER, SUPPORT_THRESHOLD, verificationInput, scoresFor } from './claim-verifier'
import { comparesVariants, directVariantContrast, scopeCuratedVariant } from './variant-scope'
import { AskTrace } from './telemetry'
import { expandGraph, isRelationshipQuestion } from './graph'
import { RERANK_LIMIT, selectRelevant, type RelevanceScore } from './relevance'
import { accessClaims, accessNonce, fromCookie, sessionAge, sessionCookie, signAccess } from './access'
import { callExternal, callFallback, savedProfiles, temporaryProfile } from './models'

interface Env {
  AI: { run(model: string, input: unknown): Promise<unknown> }
  VECTORIZE: VectorizeIndex
  DB: D1Database
  APP_TOKEN?: string
  INVITE_SIGNING_KEY?: string
  MODEL_PROFILES?: string
  EMBEDDING_MODEL: string
  RERANK_MODEL?: string
  KNOWLEDGE_RELEASES?: string
  ASK_TELEMETRY?: string
  GRAPH_MODE?: string
  WEB_DOCS?: string
  WEB_EVIDENCE_CONTRACT?: string
  WEB_VERIFY_CLAIMS?: string
  WEB_NATIVE_JSON?: string
  CURATED_FAST_MODE?: string
  LLM_MODEL: string
  RETRIEVAL_LIMIT: string
  CONTEXT_MAX_CHARS: string
}

type Row = Omit<Candidate, 'score'>
type Snapshot = {id:string; namespace:string}
async function readSnapshot(env:Env): Promise<Snapshot|null> {
  if(env.KNOWLEDGE_RELEASES!=='1')return null
  const result=await env.DB.prepare(`
    SELECT r.id, r.namespace FROM knowledge_pointer p
    JOIN knowledge_releases r ON r.id=p.active_release
    WHERE p.singleton=1 AND r.status='verified'
  `).all<Snapshot>()
  const active=result.results[0]
  if(!active||!/^kb-[a-f0-9]{16}$/.test(active.id)||active.namespace!==active.id)throw new Error('No verified knowledge release')
  return active
}
const membership=(active:Snapshot|null)=>active?' AND chunk_id IN (SELECT chunk_id FROM knowledge_membership WHERE release_id=?)':''
const scoped=(active:Snapshot|null, params:Array<string|number>)=>active?[...params,active.id]:params
const lexicalTable=(active:Snapshot|null)=>active?'kb_fts_'+active.id.slice(3):'chunks_fts'


const app = new Hono<{ Bindings: Env }>()

function safeEqual(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a)
  const y = new TextEncoder().encode(b)
  let diff = x.length ^ y.length
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0)
  return diff === 0
}

app.use('*', async (c, next) => {
  await next()
  c.header('Cache-Control', 'no-store')
  c.header('Referrer-Policy', 'no-referrer')
  c.header('X-Content-Type-Options', 'nosniff')
})
app.get('/', (c) => {
  const nonce=crypto.randomUUID()
  c.header('Content-Security-Policy', `default-src 'none'; script-src 'nonce-${nonce}'; style-src 'nonce-${nonce}'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'`)
  return c.html(PAGE.replace('<script>', `<script nonce="${nonce}">`).replace('<style>', `<style nonce="${nonce}">`))
})
app.get('/health', (c) => c.json({ status: 'ok', ui: 'curated-contrast-extract-v27' }))

app.post('/session', async (c) => {
  if (c.req.header('Origin') !== new URL(c.req.url).origin) return c.json({detail:'Yêu cầu không hợp lệ.'},403)
  const key=c.env.INVITE_SIGNING_KEY
  if (!key) return c.json({detail:'Chưa bật đăng nhập.'},503)
  const body=await c.req.json<{invite?:unknown}>().catch(() => ({invite:undefined}))
  const claims=typeof body.invite==='string'
    ? (await accessClaims(key,body.invite,'login')??await accessClaims(key,body.invite,'pair')) : null
  if (!claims) return c.json({detail:'Link đăng nhập không hợp lệ hoặc đã hết hạn.'},401)
  const ttl=claims.sessionUntil===null ? sessionAge : Math.min(sessionAge,claims.sessionUntil-Math.floor(Date.now()/1000))
  if(ttl<=0)return c.json({detail:'Link đăng nhập đã hết hạn.'},401)
  const used=await c.env.DB.prepare('INSERT OR IGNORE INTO used_demo_invites(nonce) VALUES (?)').bind(claims.nonce).run()
  if (!used.meta.changes) return c.json({detail:'Link đăng nhập đã dùng.'},401)
  c.header('Set-Cookie',sessionCookie(await signAccess(key,'session',ttl,claims.sessionUntil??undefined),ttl))
  return c.json({ok:true})
})
app.post('/pair', async (c) => {
  const origin=new URL(c.req.url).origin
  if(c.req.header('Origin')!==origin)return c.json({detail:'Yêu cầu không hợp lệ.'},403)
  const key=c.env.INVITE_SIGNING_KEY
  const current=await accessClaims(key,fromCookie(c.req.header('Cookie')??''),'session')
  if(!key||!current)return c.json({detail:'Cần đăng nhập trên thiết bị này trước.'},401)
  const now=Math.floor(Date.now()/1000)
  const expiresIn=Math.min(300,current.expiresAt-now)
  if(expiresIn<15)return c.json({detail:'Phiên hiện tại sắp hết hạn. Hãy đăng nhập lại.'},401)
  const row=await c.env.DB.prepare(`
    INSERT INTO demo_pair_issued(session_nonce,issued_at) VALUES (?,?)
    ON CONFLICT(session_nonce) DO UPDATE SET issued_at=excluded.issued_at
    WHERE demo_pair_issued.issued_at<=excluded.issued_at-60
  `).bind(current.nonce,now).run()
  if(!row.meta.changes)return c.json({detail:'Chờ một phút trước khi tạo link mới.'},429)
  const token=await signAccess(key,'pair',expiresIn,current.expiresAt)
  return c.json({url:origin+'/#mo='+token,expiresIn})
})
app.post('/logout', (c) => {
  if (c.req.header('Origin') !== new URL(c.req.url).origin) return c.json({detail:'Yêu cầu không hợp lệ.'},403)
  c.header('Set-Cookie',sessionCookie('',0))
  return c.json({ok:true})
})
const requireAccess = async (c: import('hono').Context<{Bindings:Env}>, next: import('hono').Next) => {
  const origin=c.req.header('Origin')
  if (origin && origin!==new URL(c.req.url).origin) return c.json({detail:'Yêu cầu không hợp lệ.'},403)
  const token=c.env.APP_TOKEN
  if (!token&&!c.env.INVITE_SIGNING_KEY) return c.json({detail:'Demo chưa được cấu hình.'},503)
  if (!((token && safeEqual(c.req.header('Authorization')??'', 'Bearer '+token)) ||
    await accessNonce(c.env.INVITE_SIGNING_KEY,fromCookie(c.req.header('Cookie')??''),'session'))) {
    return c.json({detail:'Bạn cần mở link đăng nhập riêng trước khi hỏi.'},401)
  }
  await next()
}
app.use('/ask',requireAccess)
app.use('/models',requireAccess)
app.get('/models',(c)=>c.json({graphTrial:c.env.GRAPH_MODE==='trial',webDocs:c.env.WEB_DOCS==='1',models:[
  {id:'cloudflare',name:'Cloudflare · Gemma (mặc định)',provider:'cloudflare',model:c.env.LLM_MODEL},
  ...savedProfiles(c.env.MODEL_PROFILES).map(({id,name,provider,model})=>({id,name,provider,model})),
]}))

async function semanticCandidates(env: Env, question: string, limit: number, active:Snapshot|null): Promise<Candidate[]> {
  const emb = (await env.AI.run(env.EMBEDDING_MODEL, { text: [question] })) as { data?: number[][] }
  const vector = emb.data?.[0]
  if (!vector) throw new Error('Embedding model returned no vector')
  // returnMetadata "all" caps topK at 20.
  const res = await env.VECTORIZE.query(vector, { topK: Math.min(limit, 20), returnMetadata: 'all', ...(active?{namespace:active.namespace}:{}) })
  const scores = new Map<string, number>()
  for (const m of res.matches) {
    const id = (m.metadata as { chunk_id?: string } | undefined)?.chunk_id
    if (id) scores.set(id, m.score)
  }
  if (!scores.size) return []
  const ids = [...scores.keys()]
  const rows = await env.DB.prepare(
    `SELECT chunk_id, source, title, heading, content FROM chunks_fts WHERE chunk_id IN (${ids.map(() => '?').join(',')})${membership(active)}`,
  )
    .bind(...scoped(active,ids))
    .all<Row>()
  return rows.results
    .map((r) => ({ ...r, heading: r.heading || null, score: scores.get(r.chunk_id) ?? 0 }))
    .sort((a, b) => b.score - a.score)
}

async function keywordCandidates(env: Env, question: string, limit: number, active:Snapshot|null): Promise<Candidate[]> {
  const match = buildMatchQuery(question)
  if (!match) return []
  const table=lexicalTable(active)
  const rows = await env.DB.prepare(
    `SELECT chunk_id, source, title, heading, content, bm25(${table}) AS score
     FROM ${table} WHERE ${table} MATCH ? ORDER BY bm25(${table}), chunk_id LIMIT ?`,
  )
    .bind(match,limit)
    .all<Row & { score: number }>()
  // bm25() is negative (more negative = better); flip it so higher is better.
  return rows.results.map((r) => ({ ...r, heading: r.heading || null, score: -r.score }))
}

app.post('/ask', async (c) => {
  const body = await c.req.json<{ question?: unknown; modelId?: unknown; custom?: unknown; graph?: unknown; fastCurated?: unknown; fallbackModelId?:unknown; fallbackCustom?:unknown }>().catch(() => ({} as Record<string,unknown>))
  const question = typeof body.question === 'string' ? body.question.trim() : ''
  if (!question || question.length > 2000) return c.json({ detail: 'question is required (max 2000 chars)' }, 422)

  const modelId=body.modelId ?? 'cloudflare'
  const profile=modelId==='temporary' ? temporaryProfile(body.custom) :
    savedProfiles(c.env.MODEL_PROFILES).find(p=>p.id===modelId)
  if (modelId!=='cloudflare' && !profile) return c.json({detail:'Model hoặc khóa không hợp lệ.'},422)
  const fallback=body.fallbackModelId==='temporary'?temporaryProfile(body.fallbackCustom):
    savedProfiles(c.env.MODEL_PROFILES).find(p=>p.id===body.fallbackModelId)
  if(body.fallbackModelId!==undefined&&!fallback)return c.json({detail:'Model hoặc khóa dự phòng không hợp lệ.'},422)
  const reserve=fallback?14000:0

  const trace=new AskTrace()
  let active:Snapshot|null=null
  let degraded=false
  const graph={state:body.graph===true?'not_applicable':'off',added:0,retained:0}
  const provider=profile?.provider??'cloudflare'
  const model=profile?.model??c.env.LLM_MODEL
  const fastRequested=!profile&&model==='@cf/google/gemma-4-26b-a4b-it'&&(c.env.CURATED_FAST_MODE==='on'||c.env.CURATED_FAST_MODE==='trial'&&body.fastCurated===true)
  const contrast=fastRequested&&comparesVariants(question)
  const fastCurated=fastRequested&&!contrast
  const output=(body:Record<string,unknown>,status:200|502|503,outcome:string)=>{
    c.header('X-Request-ID',trace.id)
    c.header('Server-Timing',trace.finish(outcome,status,active?.id??null,
      typeof body.provider==='string'?body.provider:provider,Array.isArray(body.sources)?body.sources.length:0,c.env.ASK_TELEMETRY==='1'))
    return c.json({provider,model,knowledgeRelease:active?.id,retrieval:degraded?'degraded':'complete',curatedMode:fastCurated?'fast':'standard',curatedRoute:contrast?'contrast':undefined,graph,...body},status)
  }
  const unavailable=(reason:string,detail:string,status:502|503=503)=>output({
    detail,reason,grounded:false,sources:[],
  },status,reason)
  const snapshot=await trace.run('snapshot',3500,()=>readSnapshot(c.env))
  if(snapshot.status!=='ok')return unavailable('knowledge_unavailable','Kho tài liệu tạm thời chưa sẵn sàng. Bạn thử lại sau nhé.')
  active=snapshot.value
  if(!profile && normalizeStudyQuestion(question).endsWith(' là gì')) {
    const table=lexicalTable(active)
    const faq=await trace.run('faq',2500,()=>c.env.DB.prepare(
      `SELECT chunk_id,source,title,heading,content FROM ${table} WHERE ${table} MATCH ? ${active?'':"AND source LIKE 'knowledge/Dylxn/%'"} ORDER BY bm25(${table}),chunk_id LIMIT 24`
    ).bind(buildMatchQuery(question)??'""').all<Row>())
    if(faq.status==='ok'){
      const rows=faq.value.results.map(row=>({...row,score:1}))
      const special=rows.map(row=>({row,text:verifiedDefinition(question,row)})).find(x=>x.text)
      const matches=active?rows.map(row=>({row,text:primaryDefinition(question,row)})).filter(x=>x.text):[]
      const unique=new Set(matches.map(x=>x.text))
      const choice=special??(unique.size===1?matches[0]:null)
      if(choice?.text){
        const {row,text}=choice
        return output({
          provider:'library',model:'Dylxn study guide',answer:citeVerbatim(text,1),
          grounded:true,reason:'definition',
          sources:[{title:row.title,source:row.source,heading:row.heading||null,score:1,excerpt:text}],
        },200,'definition')
      }
    }
  }
  const limit=Math.min(8,Math.max(1,Number(c.env.RETRIEVAL_LIMIT)||5))
  const candidates=limit*4
  const searchQuestion=studySearchQuery(question)
  const [semantic,keyword]=await Promise.all([
    trace.run('semantic',8500,()=>semanticCandidates(c.env,searchQuestion,candidates,active)),
    trace.run('keyword',4000,()=>keywordCandidates(c.env,searchQuestion===question?question:question+' '+searchQuestion,candidates,active)),
  ])
  degraded=semantic.status!=='ok'||keyword.status!=='ok'
  if(active&&!profile&&!degraded&&keyword.status==='ok'){
    const exact=directVariantContrast(question,keyword.value)
    if(exact.length===2)return output({
      answer:exact.map(({row,text},i)=>row.title+': '+citeVerbatim(text,i+1)).join('\n\n'),
      grounded:true,reason:'comparison',provider:'library',model:'Dylxn study guide',curatedMode:'extractive',curatedRoute:'direct_contrast',
      sources:exact.map(({row,text})=>({title:row.title,source:row.source,heading:null,score:1,excerpt:text})),
    },200,'comparison')
  }
  const baseline=fuse(semantic.status==='ok'?semantic.value:[],keyword.status==='ok'?keyword.value:[],RERANK_LIMIT)
  let pool=baseline
  const graphOnly=new Set<string>()
  if(body.graph===true && c.env.GRAPH_MODE==='trial' && c.env.RERANK_MODEL && active && !degraded &&
     baseline.length && isRelationshipQuestion(question)){
    const release=active.id
    const attempt=await trace.run('graph',1400,()=>expandGraph(c.env.DB,release,question,new Set(baseline.map(x=>x.chunk_id))))
    if(attempt.status==='ok'){
      graph.state=attempt.value.state
      graph.added=attempt.value.candidates.length
      for(const x of attempt.value.candidates)graphOnly.add(x.chunk_id)
      pool=[...baseline,...attempt.value.candidates]
    }else graph.state='unavailable'
  }
  let rerank:RelevanceScore[]|undefined
  if(c.env.RERANK_MODEL && pool.length) {
    const score=await trace.run('rerank',8500,()=>c.env.AI.run(c.env.RERANK_MODEL!,{
      query:searchQuestion,contexts:pool.map(x=>({text:(x.title+'\n'+x.content).slice(0,2200)})),
    }))
    if(score.status==='ok'){
      const rows=(score.value as {response?:RelevanceScore[]}|null)?.response
      if(Array.isArray(rows)&&rows.length)rerank=rows
    }
    if(!rerank)degraded=true
  }
  // During an outage require relevance evidence; never feed unfiltered results
  // from the remaining branch merely to avoid an error.
  const chunks=(c.env.RERANK_MODEL||degraded)
    ?selectRelevant(rerank?pool:baseline,rerank,limit)
    :baseline.slice(0,limit)
  const selectedChunks=fastCurated?scopeCuratedVariant(question,chunks):chunks
  const {context,sources,usedChunkIds,bodies}=buildGroundedContext(selectedChunks,Number(c.env.CONTEXT_MAX_CHARS)||12000)
  graph.retained=usedChunkIds.filter(x=>graphOnly.has(x)).length
  if(graph.added&&!graph.retained)graph.state='not_retained'
  const generate=(evidence:string,maxTokens:number,webFallback=false,signal?:AbortSignal)=>{
    const messages=[
      {role:'system' as const,content:SYSTEM_PROMPT},
      {role:'user' as const,content:userPrompt(question,evidence)},
    ]
    return profile?callExternal(profile,messages,512,signal):c.env.AI.run(c.env.LLM_MODEL,{messages,max_tokens:maxTokens,...(webFallback?{temperature:0,chat_template_kwargs:{enable_thinking:false}}:{})})
  }

  // Only a healthy miss can trigger public documentation lookup.
  // A retrieval outage, model timeout, or invalid citation is not evidence of a missing document.
  const missing=async(reason:'no_relevant'|'insufficient')=>{
    const base={answer:'Tài liệu hiện tại không đủ thông tin để trả lời.',grounded:false,reason,sources:[]}
    const afterMiss=async(candidate:Record<string,unknown>)=>{
      if(!fallback||degraded)return output(candidate,200,String(candidate.reason))
      // Intentionally send only the question, not the retrieved private context.
      const reply=await trace.run('api_fallback',18500,signal=>callFallback(fallback,question,signal),3500)
      const result=reply.status==='ok'?reply.value:{state:reply.status}
      if(result.state==='provider_http')trace.recordFallbackHttpError(result.httpStatus)
      if(result.state!=='answered')return output({...candidate,
        fallback:{...result,provider:fallback.provider}},200,String(candidate.reason))
      return output({...candidate,answer:result.answer,sources:result.sources,provider:fallback.provider,model:fallback.model,
        reason:'api_fallback',grounded:false,
        fallback:{state:result.sources.length?'provider_references':'unverified'}},200,'api_fallback')
    }
    if(c.env.WEB_DOCS!=='1'||!c.env.RERANK_MODEL||degraded)return afterMiss(base)
    const noAnswer=(state:string,check?:string)=>afterMiss({...base,check,web:{state}})
    const attempt=await trace.run('web',5800,signal=>retrieveWeb(c.env.DB,question,signal),5500,reserve)
    if(attempt.status!=='ok')return noAnswer(attempt.status==='budget'?'budget':'unavailable')
    const {candidates,state}=attempt.value
    if(!candidates.length)return noAnswer(state)
    const ranks=await trace.run('web_rank',5500,()=>c.env.AI.run(c.env.RERANK_MODEL!,{
      query:webRankingQuery(question),contexts:candidates.map(x=>({text:x.title+'\n'+x.content})),
    }),1,reserve)
    if(ranks.status!=='ok')return noAnswer(ranks.status==='budget'?'budget':'unavailable')
    const selection=rankWeb(candidates,ranks.value)
    const web=buildGroundedContext(selection,5000)
    if(!web.sources.length)return noAnswer('no_match')
    const contract=c.env.WEB_EVIDENCE_CONTRACT==='1'
    const reference=(check:string)=>{
      if(!contract&&(selection[0]?.score??0)<0.65)return noAnswer('answer_unverified',check)
      return afterMiss({answer:'Mình tìm được tài liệu chính thức, nhưng chưa đối chiếu được câu trả lời với đoạn nguồn. Bạn có thể xem tài liệu bên dưới.',
        grounded:false,reason:'web_reference',check,sources:web.sources.slice(0,1),web:{state:'reference',contract:contract?'evidence':'legacy'}})
    }
    const packet=contract?evidencePacket(question,web.sources.map(({title,heading,source},i)=>({id:i+1,title,heading,source,body:web.bodies[i]}))):null
    const answer=await trace.run('web_answer',profile?30000:32000,signal=>{
      if(!packet)return generate(web.context,1400,true,signal)
      const messages=[
        {role:'system' as const,content:EVIDENCE_SYSTEM},
        {role:'user' as const,content:packet.prompt},
      ]
      return profile?callExternal(profile,messages,1200,signal):c.env.AI.run(c.env.LLM_MODEL,{
        messages,max_tokens:1100,temperature:0,chat_template_kwargs:{enable_thinking:false},
        ...(c.env.WEB_NATIVE_JSON==='1'&&c.env.LLM_MODEL==='@cf/google/gemma-4-26b-a4b-it'?{response_format:evidenceResponseFormat}:{}),
      })
    },4500,reserve)
    if(answer.status!=='ok')return reference(answer.status)
    const result=packet?validateEvidenceAnswer(answer.value,packet.passages):readAnswer(answer.value,web.sources.length)
    if(result.status==='insufficient')return noAnswer('insufficient')
    if(result.status==='unverified')return reference(result.check)
    let verification='off'
    if(packet&&'claims' in result&&c.env.WEB_VERIFY_CLAIMS==='1'){
      const passages=new Map(packet.passages.map(p=>[p.id,p.text]))
      const rows=result.claims.map(claim=>({claim:claim.text,evidence:claim.evidenceIds.map(id=>passages.get(id)!)}))
      const checked=await trace.run('web_verify',1800,()=>c.env.AI.run(VERIFIER,verificationInput(rows)),750,reserve)
      if(checked.status!=='ok')return reference('verify_'+checked.status)
      const scores=scoresFor(checked.value,rows.length)
      if(!scores)return reference('verify_invalid')
      if(scores.some(p=>p<SUPPORT_THRESHOLD))return reference('verify_unsupported')
      verification='passed'
    }
    const rendered='claims' in result?renderEvidenceAnswer(result.claims,web.sources,packet!.passages):{
      answer:result.answer,sources:web.sources,
      sourceIds:citationNumbers(result.answer),
    }
    const ids=new Set(rendered.sourceIds.map(i=>web.usedChunkIds[i-1]))
    const cited=selection.filter(x=>ids.has(x.chunk_id))
    const write=await trace.run('web_save',1300,()=>saveWebEvidence(c.env.DB,cited),300)
    return output({answer:rendered.answer,grounded:true,reason:'web_grounded',sources:rendered.sources,
      web:{state:'answered',contract:contract?'evidence':'legacy',verification,reused:cited.filter(x=>x.cached).length,saved:write.status==='ok'?write.value:0,
        saveStatus:write.status}},200,'web_grounded')
  }
  if(!sources.length){
    if(degraded)return unavailable('retrieval_unavailable','Một phần tìm kiếm tạm thời bị gián đoạn. Chưa thể kết luận kho không có tài liệu.')
    return missing('no_relevant')
  }

  if(fastCurated){
    const packet=evidencePacket(question,sources.map(({title,heading,source},i)=>({id:i+1,title,heading,source,body:bodies[i]})))
    const reply=await trace.run('generation',18000,()=>c.env.AI.run(c.env.LLM_MODEL,{
      messages:[{role:'system',content:EVIDENCE_SYSTEM},{role:'user',content:packet.prompt}],
      temperature:0,max_tokens:1100,chat_template_kwargs:{enable_thinking:false},response_format:evidenceResponseFormat,
    }),3500)
    const reference=(check:string)=>output({
      answer:'Mình tìm được đoạn tài liệu liên quan, nhưng chưa đối chiếu được câu trả lời. Bạn có thể đọc nguồn bên dưới.',
      grounded:false,reason:'reference_only',check,sources:sources.slice(0,1),
    },200,'curated_fast_reference')
    if(reply.status!=='ok')return reference(reply.status)
    const result=validateEvidenceAnswer(reply.value,packet.passages)
    if(result.status==='insufficient')return missing('insufficient')
    if(result.status==='unverified')return reference(result.check)
    const passages=new Map(packet.passages.map(p=>[p.id,p.text]))
    const rows=result.claims.map(claim=>({claim:claim.text,evidence:claim.evidenceIds.map(id=>passages.get(id)!)}))
    const checked=await trace.run('curated_verify',1800,()=>c.env.AI.run(VERIFIER,verificationInput(rows)),750)
    if(checked.status!=='ok')return reference('verify_'+checked.status)
    const scores=scoresFor(checked.value,rows.length)
    if(!scores||scores.some(p=>p<SUPPORT_THRESHOLD))return reference(scores?'verify_unsupported':'verify_invalid')
    const rendered=renderEvidenceAnswer(result.claims,sources,packet.passages)
    return output({answer:rendered.answer,grounded:true,sources:rendered.sources,verification:'passed'},200,'curated_fast_grounded')
  }

  const inference=await trace.run('generation',profile?46000:38000,signal=>generate(context,context.length>650?1200:768,false,signal),3500)
  if(inference.status!=='ok')return unavailable(
    inference.status==='timeout'||inference.status==='budget'?'generation_timeout':'generation_unavailable',
    profile?'Model bên ngoài chưa trả lời. Kiểm tra cấu hình hoặc thử lại.':'Model trả lời tạm thời không phản hồi. Bạn thử lại sau nhé.',
    profile?502:503,
  )
  const verified=readAnswer(inference.value,sources.length)
  if(verified.status==='insufficient')return missing('insufficient')
  if(verified.status==='unverified'){
    const first=pool.findIndex(x=>x.chunk_id===chunks[0]?.chunk_id)
    const strong=first>=0&&rerank?.some(x=>x.id===first&&x.score>=0.85)
    return output({
      answer:strong?'Model chưa hoàn tất câu trả lời. Bạn có thể đọc đoạn tài liệu gần nhất bên dưới.':'Chưa xác minh được câu trả lời từ tài liệu hiện tại.',
      grounded:false,reason:strong?'reference_only':'unverified',check:verified.check,sources:strong?sources.slice(0,1):[],
    },200,(strong?'reference_only':'unverified')+'_'+verified.check)
  }
  return output({answer:verified.answer,grounded:true,sources},200,'grounded')

})

app.onError((err, c) => {
  console.error('Dylxn request failed', c.req.path, err.name)
  return c.json({ detail: 'Demo gặp lỗi khi xử lý yêu cầu. Bạn thử lại sau nhé.' }, 500)
})

export default app
