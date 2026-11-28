import { Hono } from 'hono'
import { buildContext, buildMatchQuery, fuse, SYSTEM_PROMPT, userPrompt, type Candidate } from './rag'
import { PAGE } from './page'

interface Env {
  AI: { run(model: string, input: unknown): Promise<unknown> }
  VECTORIZE: VectorizeIndex
  DB: D1Database
  APP_TOKEN?: string
  EMBEDDING_MODEL: string
  LLM_MODEL: string
  RETRIEVAL_LIMIT: string
  CONTEXT_MAX_CHARS: string
}

type Row = Omit<Candidate, 'score'>

const app = new Hono<{ Bindings: Env }>()

function safeEqual(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a)
  const y = new TextEncoder().encode(b)
  let diff = x.length ^ y.length
  for (let i = 0; i < Math.max(x.length, y.length); i++) diff |= (x[i] ?? 0) ^ (y[i] ?? 0)
  return diff === 0
}

app.get('/', (c) => c.html(PAGE))
app.get('/health', (c) => c.json({ status: 'ok' }))

app.use('/ask', async (c, next) => {
  const token = c.env.APP_TOKEN
  if (token && !safeEqual(c.req.header('Authorization') ?? '', `Bearer ${token}`)) {
    return c.json({ detail: 'Invalid or missing token' }, 401)
  }
  await next()
})

async function semanticCandidates(env: Env, question: string, limit: number): Promise<Candidate[]> {
  const emb = (await env.AI.run(env.EMBEDDING_MODEL, { text: [question] })) as { data?: number[][] }
  const vector = emb.data?.[0]
  if (!vector) throw new Error('Embedding model returned no vector')
  // returnMetadata "all" caps topK at 20.
  const res = await env.VECTORIZE.query(vector, { topK: Math.min(limit, 20), returnMetadata: 'all' })
  const scores = new Map<string, number>()
  for (const m of res.matches) {
    const id = (m.metadata as { chunk_id?: string } | undefined)?.chunk_id
    if (id) scores.set(id, m.score)
  }
  if (!scores.size) return []
  const ids = [...scores.keys()]
  const rows = await env.DB.prepare(
    `SELECT chunk_id, source, title, heading, content FROM chunks_fts WHERE chunk_id IN (${ids.map(() => '?').join(',')})`,
  )
    .bind(...ids)
    .all<Row>()
  return rows.results
    .map((r) => ({ ...r, heading: r.heading || null, score: scores.get(r.chunk_id) ?? 0 }))
    .sort((a, b) => b.score - a.score)
}

async function keywordCandidates(env: Env, question: string, limit: number): Promise<Candidate[]> {
  const match = buildMatchQuery(question)
  if (!match) return []
  const rows = await env.DB.prepare(
    `SELECT chunk_id, source, title, heading, content, bm25(chunks_fts) AS score
     FROM chunks_fts WHERE chunks_fts MATCH ?1 ORDER BY bm25(chunks_fts) LIMIT ?2`,
  )
    .bind(match, limit)
    .all<Row & { score: number }>()
  // bm25() is negative (more negative = better); flip it so higher is better.
  return rows.results.map((r) => ({ ...r, heading: r.heading || null, score: -r.score }))
}

app.post('/ask', async (c) => {
  const body = await c.req.json<{ question?: unknown }>().catch(() => ({ question: undefined }))
  const question = typeof body.question === 'string' ? body.question.trim() : ''
  if (!question || question.length > 2000) return c.json({ detail: 'question is required (max 2000 chars)' }, 422)

  const limit = Number(c.env.RETRIEVAL_LIMIT) || 5
  const candidates = limit * 4
  const [semantic, keyword] = await Promise.all([
    semanticCandidates(c.env, question, candidates),
    keywordCandidates(c.env, question, candidates),
  ])
  const chunks = fuse(semantic, keyword, limit)
  const context = buildContext(chunks, Number(c.env.CONTEXT_MAX_CHARS) || 12000)

  const out = (await c.env.AI.run(c.env.LLM_MODEL, {
    messages: [
      { role: 'system', content: SYSTEM_PROMPT },
      { role: 'user', content: userPrompt(question, context) },
    ],
    max_tokens: 512,
  })) as { response?: unknown; choices?: { message?: { content?: string } }[] }
  const answer =
    typeof out?.response === 'string'
      ? out.response
      : out?.response != null
        ? JSON.stringify(out.response)
        : (out?.choices?.[0]?.message?.content ?? '')

  return c.json({
    answer,
    sources: chunks.map((s) => ({ title: s.title, heading: s.heading, source: s.source, score: s.score })),
  })
})

app.onError((err, c) => {
  console.error(err)
  return c.json({ detail: 'Internal error' }, 500)
})

export default app
