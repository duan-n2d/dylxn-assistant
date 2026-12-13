export type AnswerResult =
  | { status: 'supported'; answer: string }
  | { status: 'insufficient' }
  | { status: 'unverified'; check: 'no_content'|'truncated'|'format'|'citation' }

export const citationNumbers=(answer:string)=>Array.from(answer.matchAll(/\[Source (\d+)\]/g),m=>Number(m[1]))

export function readAnswer(result: unknown, sourceCount: number): AnswerResult {
  const out=result as {
    response?: unknown
    finish_reason?: string
    choices?: {finish_reason?:string;message?: {content?:unknown}}[]
  } | null
  const choice=out?.choices?.[0]
  const content=typeof out?.response==='string' ? out.response : choice?.message?.content
  if(['length','max_tokens'].includes(choice?.finish_reason??out?.finish_reason??'')) return {status:'unverified',check:'truncated'}
  if(typeof content!=='string'||!content.trim()) return {status:'unverified',check:'no_content'}
  const [line,...other]=content.trim().split(/\r?\n/)
  if(line?.trim()==='INSUFFICIENT') return {status:'insufficient'}
  const answer=other.join('\n').trim().replace(/\[(?:Nguồn|Source)\s*\[?(\d+)\]?\]/giu,'[Source $1]')
    .replace(/\[Source\s+(\d+(?:\s*,\s*(?:Source\s+)?\d+)+)\]/gi,(_,group:string)=>
    group.split(',').map(x=>'[Source '+x.replace(/Source/i,'').trim()+']').join(' '))
  if(line?.trim()!=='SUPPORTED'||!answer) return {status:'unverified',check:'format'}
  const numbers=citationNumbers(answer)
  if(/\[(?:Source|Nguồn)\b/iu.test(answer.replace(/\[Source \d+\]/g,'')) || !numbers.length || numbers.some(i=>i<1||i>sourceCount)) return {status:'unverified',check:'citation'}
  return {status:'supported',answer}
}

/** Attach the same verified source to each sentence of a verbatim excerpt. */
export function citeVerbatim(text:string,source:number):string {
  const sentences=new Intl.Segmenter('vi',{granularity:'sentence'}).segment(text)
  return Array.from(sentences,({segment})=>segment.replace(/(\s*)$/u,` [Source ${source}]$1`)).join('')
}
