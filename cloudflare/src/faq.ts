import type { Candidate } from './rag'
export function normalizeStudyQuestion(text:string) {
  return text.normalize('NFKC').toLocaleLowerCase('vi')
    .replace(/[^\p{L}\p{M}\p{N}]+/gu,' ').trim()
}
export function verifiedDefinition(question:string,row:Candidate) {
  // Catalog entries are original, explicitly maintained definitions. A related
  // question is not treated as an exact FAQ, and imported chapter headings
  // are never eligible for direct answering.
  if(!row.source.startsWith('knowledge/Dylxn/')||normalizeStudyQuestion(question)!==normalizeStudyQuestion(row.title))return null
  const lead=row.content.trim().split(/\n\s*\n/)[0]?.trim()
  return lead && lead.length>=45 && lead.length<=400 ? lead : null
}

/** Generic, high-precision anchor for exact definition questions on a pinned release. */
export function primaryDefinition(question:string,row:Candidate) {
  if(!row.source.startsWith('knowledge/')||row.heading)return null
  const q=normalizeStudyQuestion(question)
  const match=q.match(/^(.{3,75}?)(?: trong (.{2,40}?))? là gì$/u)
  if(!match)return null
  const [,term,scope]=match
  if(term.split(' ').length>7||normalizeStudyQuestion(row.title)!==term)return null
  // Filename/title is scope evidence; a side mention deep in the body is not.
  const metadata=new Set(normalizeStudyQuestion(row.source+' '+row.title).split(' '))
  if(scope&&!scope.split(' ').every(token=>metadata.has(token)))return null
  const lead=row.content.trim().split(/\r?\n\s*\r?\n/)[0]
  if(lead.length<45||lead.length>420||/[\r\n]|(?:\[\s*(?:Source|Nguồn)\b)|[<>]/iu.test(lead))return null
  const definition=lead.match(/^\*\*([^*]+)\*\*\s+(?:là|kết hợp|viết tắt|chỉ)\s+/iu)
  if(!definition||normalizeStudyQuestion(definition[1])!==term)return null
  // Strip emphasis and code-span markers, not substantive words.
  return lead.replace(/\*\*([^*]+)\*\*/g,'$1').replace(/`([^`]+)`/g,'$1')
}
