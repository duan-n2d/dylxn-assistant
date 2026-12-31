/**
 * Deterministic, case-specific answer checks, not a semantic truth detector.
 * No dependencies or network calls. Default: test authored gold fixtures only.
 */
import { readFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const fixtures = JSON.parse(readFileSync(new URL('./answer-cases-vi.json',import.meta.url),'utf8'))
const golden = new URL('./answer-gold-vi.json',import.meta.url)
export const answerCases = fixtures
const refPatterns = {
  graph: {path: /(?:^|\/)knowledge\/Dylxn\/graph-engineer-vi\.md$/, title: /^Graph Engineer là gì\?$/},
  scd: {path: /(?:^|\/)knowledge\/Data Modeling & dbt\/04-slowly-changing-dimensions-scd\.md$/, title: /^Type 2 SCD với dbt snapshot$/},
  etl: {path: /(?:^|\/)knowledge\/Data Modeling & dbt\/06-etl-elt-analytics-engineering\.md$/, title: /^ETL vs ELT — so sánh và khi nào dùng cái nào$/},
  hybrid: {path: /(?:^|\/)knowledge\/AI Engineering - LLM, RAG & Agents\/05-rag-pipeline-chunking-hybrid-rerank\.md$/, title: /^Hybrid Search$/},
  oltp: {path: /^sample-oltp\.md$/, title: /^OLTP và OLAP$/},
  moc: {path: /^sample-moc-17\.md$/, title: /^Kiểm tra dữ liệu thử$/},
}

function normalize(value) {
  return value.normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().replace(/đ/g,'d')
    .replace(/[*`]/g,'').replace(/[ \t]+/g,' ').trim()
}

const marker = /\[(?:Source|Nguồn)\b([^\]]*)\]/giu
function markers(s) {
  return [...s.matchAll(marker)].map(m=>({raw:m[1],number:/^[1-9][0-9]*$/.test(m[1].trim()) ? Number(m[1]) : NaN}))
}
function units(answer) {
  // A citation placed immediately after punctuation can still support that
  // sentence. Keep trailing citation clusters as one unit.
  return answer.replace(/([.!?])((?:[ \t]*\[(?:Source|Nguồn)\s+[^\]]*\])+)/giu,'$2$1')
    .split(/(?:[.!?]+(?=\s|$)|\n+)/u).map(s=>s.trim()).filter(Boolean)
}
function sourceMatches(key,source,ui) {
  const def=refPatterns[key]
  if(!def || !source || typeof source.title!=='string' || !def.title.test(source.title.trim())) return false
  return ui && typeof source.source!=='string' ? true : typeof source.source==='string' && def.path.test(source.source)
}

export function evaluateAnswer(spec,capture,{ui=false,release}={}) {
  const errs=[]
  if(!capture || capture.status!==200) return ['expected HTTP 200, got '+(capture?.status??'missing')]
  const b=capture.body
  if(!b || typeof b!=='object' || typeof b.answer!=='string' || !b.answer.trim() || !Array.isArray(b.sources)) {
    return ['missing or malformed answer/sources']
  }
  if(release && b.knowledgeRelease!==release) errs.push('wrong knowledge release')
  const refs=markers(b.answer)
  if(/(?:\[(?:Source|Nguồn)\b)(?![^\]\r\n]*\])/iu.test(b.answer)) errs.push('unclosed citation marker')
  if(refs.some(r=>!Number.isSafeInteger(r.number)||r.number>b.sources.length)) errs.push('invalid or out-of-range citation')
  if(spec.expect==='refusal') {
    if(b.retrieval==='degraded'||(b.web&&!['no_match','insufficient'].includes(b.web.state)))errs.push('incomplete retrieval cannot establish a refusal')
    if(b.grounded!==false) errs.push('expected grounded=false')
    if(!['no_relevant','insufficient'].includes(b.reason)) errs.push('expected no_relevant or insufficient; a runtime failure is not a refusal')
    const refusal=normalize(b.answer).replace(/[.!?…]+$/u,'').trim()
    const hasNoAnswer=/^(?:(?:tai lieu(?: hien tai| hien co)?|kho (?:tai lieu|tri thuc)) )?(?:khong du thong tin|khong co (?:thong tin|du lieu|tai lieu)|chua co thong tin)(?: (?:trong (?:tai lieu|kho tri thuc)|de tra loi(?: cau hoi(?: nay)?)?)){0,2}$/u
    if(!hasNoAnswer.test(refusal)) errs.push('expected explicit refusal wording without an appended answer')
    if(refs.length || b.sources.length) errs.push('refusal included citations or sources')
    return errs
  }
  if(b.grounded!==true) errs.push('expected grounded=true')
  if(!refs.length) errs.push('missing inline citation')
  const answer=normalize(b.answer.replace(marker,' '))
  for(const pattern of spec.forbidden??[]) {
    if(new RegExp(pattern,'u').test(answer)) errs.push('contradicted a required fact: '+pattern)
  }
  for(const fact of spec.required) {
    const matching=units(b.answer).filter(unit=>fact.patterns.some(pattern=>new RegExp(pattern,'u').test(normalize(unit.replace(marker,' ')))))
    if(!matching.length) {
      errs.push('fact missing or not recognized: '+fact.label)
    } else if(!matching.some(unit=>markers(unit).some(ref=>sourceMatches(fact.source,b.sources[ref.number-1],ui)))) {
      errs.push('fact lacks an inline citation to its expected source: '+fact.label)
    }
  }
  return [...new Set(errs)]
}

export function evaluateAnswerSuite(cases,capture,{allowPartial=false,ui=false,release}={}) {
  if(!capture || !Array.isArray(capture.cases)) throw new Error('Expected an object containing a cases array.')
  const expected=new Map(cases.map(c=>[c.id,c]))
  const actual=new Map()
  for(const row of capture.cases) {
    if(!expected.has(row?.id) || actual.has(row.id)) throw new Error('Unknown or duplicate case ID: '+row?.id)
    actual.set(row.id,row)
  }
  const rows=[]
  const missing=cases.filter(c=>!actual.has(c.id)).map(c=>c.id)
  for(const item of cases) {
    if(actual.has(item.id)) {
      rows.push({id:item.id,failures:evaluateAnswer(item,actual.get(item.id),{ui,release})})
    }
  }
  return {rows,missing,pass:rows.filter(r=>!r.failures.length).length,total:rows.length,ok:rows.length>0&&rows.every(r=>!r.failures.length)&&(allowPartial||!missing.length)}
}

function cli(argv) {
  let path,allowPartial=false,ui=false,release
  for(let i=0;i<argv.length;i++) {
    switch(argv[i]) {
      case '--results': path=argv[++i]; if(!path || path.startsWith('--')) throw new Error('--results requires a JSON path'); break
      case '--allow-partial': allowPartial=true; break
      case '--ui-results': ui=true; break
      case '--release': release=argv[++i]; if(!release || release.startsWith('--')) throw new Error('--release requires an ID'); break
      default: throw new Error('Unknown argument: '+argv[i])
    }
  }
  if(!path&&(allowPartial||ui||release)) throw new Error('Capture options require --results')
  const data=JSON.parse(readFileSync(path??golden,'utf8'))
  const result=evaluateAnswerSuite(fixtures,data,{allowPartial,ui,release})
  const type=path?'provided capture (provenance not inferred)':'synthetic authored fixtures — not live'
  console.log(type+': '+result.pass+'/'+result.total+' checked; '+result.missing.length+' not run')
  for(const row of result.rows) {
    console.log((row.failures.length?'FAIL':'PASS')+' '+row.id)
    for(const f of row.failures) console.log('  '+f)
  }
  if(result.missing.length) console.log('NOT RUN: '+result.missing.join(', '))
  process.exitCode=result.ok?0:1
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try { cli(process.argv.slice(2)) } catch(e) { console.error(e.message); process.exitCode=1 }
}
