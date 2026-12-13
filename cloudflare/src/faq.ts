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
