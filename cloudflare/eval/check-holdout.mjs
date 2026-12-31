import {readFileSync} from 'node:fs'
import {resolve} from 'node:path'
import {fileURLToPath} from 'node:url'
import {answerCases} from './check-answer-quality.mjs'

const casesUrl=new URL('./holdout-cases-vi.json',import.meta.url)
export const holdoutCases=JSON.parse(readFileSync(casesUrl,'utf8'))
const normalize=s=>s.normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/đ/g,'d')
  .replace(/[*`]/g,'').replace(/\s+/gu,' ').trim()
const sourceIds=text=>[...text.matchAll(/\[(?:Source|Nguồn)\s+([^\]\r\n]*)\]/giu)].map(x=>/^[1-9][0-9]*$/.test(x[1].trim())?Number(x[1]):NaN)
const units=text=>text.replace(/([.!?])((?:[ \t]*\[(?:Source|Nguồn)\s+[^\]]*\])+)/giu,'$2$1')
  .split(/[.!?]+(?=\s|$)|\n+/u)
const refusalText=/^(?:tai lieu (?:hien tai|hien co) )?(?:khong du thong tin|chua co thong tin)(?: de tra loi)?[.!]?$/u

export function validateHoldout(cases=holdoutCases){
  const ids=new Set(answerCases.map(x=>x.id))
  const questions=new Set(answerCases.map(x=>normalize(x.question)))
  if(!Array.isArray(cases)||cases.length!==8)throw Error('Expected eight held-out cases')
  for(const spec of cases){
    if(typeof spec.id!=='string'||ids.has(spec.id)||typeof spec.question!=='string'||questions.has(normalize(spec.question)))throw Error('Duplicate or training case: '+spec.id)
    ids.add(spec.id);questions.add(normalize(spec.question))
    if(!['answer','refusal'].includes(spec.outcome))throw Error('Invalid outcome for '+spec.id)
    if(spec.outcome==='answer'&&(!Array.isArray(spec.facts)||!spec.facts.length||spec.facts.some(f=>
      !Array.isArray(f.terms)||!f.terms.length||f.terms.some(t=>typeof t!=='string'||!t.trim())||
      typeof f.path!=='string'||typeof f.titlePrefix!=='string')))throw Error('Missing source or facts: '+spec.id)
  }
}

export function gradeHoldout(capture,{release}={}){
  if(!/^kb-[a-f0-9]{16}$/.test(release??''))throw Error('A verified release ID is required')
  if(!Array.isArray(capture?.cases))throw Error('Capture must contain cases')
  const results=new Map()
  const known=new Set(holdoutCases.map(x=>x.id))
  for(const row of capture.cases){
    if(!known.has(row?.id)||results.has(row.id))throw Error('Unknown or duplicate capture ID: '+row?.id)
    results.set(row.id,row)
  }
  const rows=holdoutCases.map(spec=>{
    const row=results.get(spec.id),body=row?.body,failures=[]
    if(!row)return {id:spec.id,failures:['not run']}
    if(row.status!==200)failures.push('HTTP '+row.status)
    if(body?.knowledgeRelease!==release)failures.push('release mismatch')
    if(typeof body?.answer!=='string'||!Array.isArray(body.sources))return {id:spec.id,failures:[...failures,'invalid body']}
    const ids=sourceIds(body.answer)
    if(/\[(?:Source|Nguồn)\b(?![^\]\r\n]*\])/iu.test(body.answer)||ids.some(id=>!Number.isSafeInteger(id)||id<1||id>body.sources.length))failures.push('invalid citation')
    if(spec.outcome==='refusal'){
      if(body.retrieval==='degraded'||(body.web&&!['no_match','insufficient'].includes(body.web.state)))failures.push('incomplete retrieval cannot establish a refusal')
      if(body.grounded!==false||!['no_relevant','insufficient'].includes(body.reason)||!refusalText.test(normalize(body.answer))||body.sources.length||ids.length)failures.push('expected an honest refusal, not an outage or a source-backed answer')
    }else{
      if(body.grounded!==true||!ids.length)failures.push('expected a sourced answer')
      if(spec.reason&&body.reason!==spec.reason)failures.push('expected route '+spec.reason)
      if(spec.verified&&body.verification!=='passed')failures.push('semantic gate did not pass')
      for(const f of spec.facts){
        if(!units(body.answer).some(unit=>f.terms.some(term=>normalize(unit).includes(normalize(term)))&&sourceIds(unit).some(id=>{
          const source=body.sources[id-1]
          return source?.source===f.path&&typeof source.title==='string'&&normalize(source.title).startsWith(normalize(f.titlePrefix))
        })))failures.push('missing supported fact or exact source: '+f.terms[0])
      }
    }
    return {id:spec.id,failures}
  })
  return {pass:rows.filter(x=>!x.failures.length).length,total:rows.length,rows}
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  try {
    validateHoldout()
    const [path,release,...extra]=process.argv.slice(2)
    if(!path){console.log('Holdout definitions validated (eight cases, not live).')}
    else{
      if(extra.length)throw Error('Usage: node eval/check-holdout.mjs capture.json kb-...')
      const result=gradeHoldout(JSON.parse(readFileSync(path,'utf8')),{release})
      for(const row of result.rows)console.log(row.failures.length?'FAIL':'PASS',row.id,row.failures.join('; '))
      console.log(result.pass+'/'+result.total+' held-out cases (provided capture; inspect provenance separately)')
      if(result.pass!==result.total)process.exitCode=1
    }
  }catch(error){console.error(error.message);process.exitCode=1}
}
