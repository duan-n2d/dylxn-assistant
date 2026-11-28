export interface Candidate {
  chunk_id: string
  source: string
  title: string
  heading: string | null
  content: string
  score: number
}

export interface Retrieved extends Candidate {
  semantic: number | null
  keyword: number | null
}

// Standard RRF constant (Cormack et al., 2009); same as the Python retriever.
export const RRF_K = 60

/** FTS5 MATCH expression: quoted terms OR-ed (mirrors build_match_query in keyword_store.py). */
export function buildMatchQuery(query: string): string | null {
  const terms = (query.match(/[\p{L}\p{N}]+/gu) ?? []).map((t) => t.toLowerCase()).filter((t) => t.length > 1)
  const unique = [...new Set(terms)]
  return unique.length ? unique.map((t) => `"${t}"`).join(' OR ') : null
}

/** Fuse two ranked lists by rank: score = 1/(k+rank_sem) + 1/(k+rank_kw). */
export function fuse(semantic: Candidate[], keyword: Candidate[], limit: number): Retrieved[] {
  const fused = new Map<string, Retrieved & { rrf: number }>()
  const add = (items: Candidate[], kind: 'semantic' | 'keyword') => {
    items.forEach((item, i) => {
      const entry = fused.get(item.chunk_id) ?? { ...item, semantic: null, keyword: null, rrf: 0 }
      entry.rrf += 1 / (RRF_K + i + 1)
      entry[kind] = item.score
      fused.set(item.chunk_id, entry)
    })
  }
  add(semantic, 'semantic')
  add(keyword, 'keyword')
  return [...fused.values()]
    .sort((a, b) => b.rrf - a.rrf)
    .slice(0, limit)
    .map(({ rrf, ...rest }) => ({ ...rest, score: rrf }))
}

export function buildContext(chunks: Retrieved[], maxChars: number): string {
  const sections: string[] = []
  let remaining = maxChars
  chunks.forEach((c, i) => {
    if (remaining <= 0) return
    const section = `[Source ${i + 1}]\nTitle: ${c.title}\nSection: ${c.heading || 'Root'}\nSource: ${c.source}\n\n${c.content}\n`
    sections.push(section.slice(0, remaining))
    remaining -= section.length
  })
  return sections.join('\n\n')
}

export const SYSTEM_PROMPT = `You are a Data Engineering Assistant.

Your job is to answer questions using the provided knowledge context.

Rules:
1. Use the provided context as the primary source of truth.
2. Do not invent facts that are not supported by the context.
3. If the context is insufficient, clearly say that the knowledge base does not contain enough information.
4. Give practical explanations suitable for a Data Engineer.
5. When making a claim based on a source, include its citation number such as [Source 1].
6. Keep answers clear and structured.
`

export function userPrompt(question: string, context: string): string {
  return `Knowledge context:

${context}

---

Question:

${question}

---

Answer the question using the knowledge context above.
Include [Source N] citations for claims supported by the context.
`
}
