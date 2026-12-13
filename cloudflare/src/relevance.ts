import type { Retrieved } from './rag'

export type RelevanceScore = {id:number;score:number}
export const RERANK_LIMIT=8
// Conservative demo defaults, measured on the Vietnamese retrieval fixture.
// BGE reranker returns relevance scores; they are not probabilities of correctness.
export function selectRelevant(candidates: Retrieved[], rerank?: RelevanceScore[], limit=5): Retrieved[] {
  const mapped=new Map<number,number>()
  for(const hit of rerank ?? []) {
    if(Number.isInteger(hit.id)&&hit.id>=0&&hit.id<candidates.length&&Number.isFinite(hit.score)&&hit.score>=0&&hit.score<=1) mapped.set(hit.id,hit.score)
  }
  const graded=candidates.map((chunk,i)=>({chunk,score:mapped.get(i)??0})).sort((a,b)=>b.score-a.score)
  const strong=graded.filter(x=>x.score>=0.2)
  if(strong.length) return strong.slice(0,limit).map(x=>x.chunk)

  // A modest reranker result needs both keyword and vector support.
  const keywordFloor=Math.max(0.15,...candidates.map(c=>(c.keyword??0)*0.45))
  const supported=graded.find(x=>x.score>=0.025&&(x.chunk.keyword??0)>=keywordFloor&&(x.chunk.semantic??0)>=0.42)
  if(supported) return [supported.chunk]

  // Retain a clear vector leader for paraphrases with no useful token overlap.
  // Do not pass the rest to the generator merely because nearest-neighbor returned them.
  const semantic=candidates.filter(c=>c.semantic!==null).sort((a,b)=>b.semantic!-a.semantic!)
  const first=semantic[0], second=semantic[1]
  if(first && first.semantic!>=0.46 && (!second || first.semantic!-second.semantic!>=0.07)) return [first]
  return []
}
