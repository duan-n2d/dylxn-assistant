import type { Retrieved } from './rag'
import { normalizeStudyQuestion } from './faq.ts'

export type GraphEdge={edge_id:string;from_aliases:string;to_aliases:string;chunk_id:string}
type GraphChunk=Omit<Retrieved,'semantic'|'keyword'|'score'>
export type GraphResult={state:'no_verified_overlay'|'no_route'|'no_new_source'|'expanded';candidates:Retrieved[]}

export function isRelationshipQuestion(question:string) {
  const q=' '+normalizeStudyQuestion(question)+' '
  return [' liên quan ',' quan hệ ',' khác nhau ',' so sánh ',' kết hợp ',' kết nối ',' ánh xạ ',
    ' giữa ',' nối ',' join ',' phụ thuộc ',' gắn với ',' liên kết ',' và ',
    ' and ',' relationship ',' compare ',' relates to ',' versus '].some(x=>q.includes(x))
}

function matches(text:string, encoded:string) {
  try {
    const aliases:unknown=JSON.parse(encoded)
    return Array.isArray(aliases)?Math.max(0,...aliases.flatMap(a=>
      typeof a==='string'&&a.length>=3&&text.includes(' '+a+' ')?[a.length]:[])):0
  } catch { return 0 }
}

/** Follow only one existing edge with two anchors in the question. */
export function relatedChunkIds(question:string, edges:GraphEdge[], existing:ReadonlySet<string>, limit=2) {
  if(!isRelationshipQuestion(question))return {anchored:0,ids:[]}
  const q=' '+normalizeStudyQuestion(question)+' '
  const candidates=new Map<string,number>()
  let anchored=0
  for(const e of edges){
    const a=matches(q,e.from_aliases),b=matches(q,e.to_aliases)
    if(!a||!b)continue
    anchored++
    if(!existing.has(e.chunk_id))candidates.set(e.chunk_id,Math.max(candidates.get(e.chunk_id)??0,a+b))
  }
  const ids=[...candidates].sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0])).slice(0,limit).map(([id])=>id)
  return {anchored,ids}
}

export async function expandGraph(db:D1Database,release:string,question:string,existing:ReadonlySet<string>):Promise<GraphResult> {
  const result=await db.prepare(`
    SELECT e.edge_id,e.from_aliases,e.to_aliases,e.chunk_id
    FROM knowledge_graph_active a
    JOIN knowledge_graph_revisions r ON r.release_id=a.release_id AND r.revision=a.revision AND r.ready=1
    JOIN knowledge_graph_edges e ON e.release_id=r.release_id AND e.revision=r.revision
    JOIN knowledge_membership m ON m.release_id=e.release_id AND m.chunk_id=e.chunk_id
    WHERE a.release_id=? ORDER BY e.edge_id LIMIT 64
  `).bind(release).all<GraphEdge>()
  if(!result.results.length)return {state:'no_verified_overlay',candidates:[]}
  const selected=relatedChunkIds(question,result.results,existing)
  if(!selected.anchored)return {state:'no_route',candidates:[]}
  if(!selected.ids.length)return {state:'no_new_source',candidates:[]}
  const query=await db.prepare(`
    SELECT chunk_id,source,title,heading,content FROM chunks_fts
    WHERE chunk_id IN (${selected.ids.map(()=>'?').join(',')})
      AND chunk_id IN (SELECT chunk_id FROM knowledge_membership WHERE release_id=?)
  `).bind(...selected.ids,release).all<GraphChunk>()
  const byId=new Map(query.results.map(c=>[c.chunk_id,c]))
  const candidates=selected.ids.flatMap(id=>{
    const c=byId.get(id)
    return c?[{...c,score:0,semantic:null,keyword:null}]:[]
  })
  return {state:candidates.length?'expanded':'no_new_source',candidates}
}
