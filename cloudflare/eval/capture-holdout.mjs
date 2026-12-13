import {writeFileSync} from 'node:fs'
import {holdoutCases,validateHoldout,gradeHoldout} from './check-holdout.mjs'

const base='https://dylxn-assistant-demo-1212.dylxn-app.workers.dev'
const [output,release,...extra]=process.argv.slice(2)
const token=process.env.DYLXN_DEMO_APP_TOKEN
if(!output||!/^kb-[a-f0-9]{16}$/.test(release??'')||extra.length||!token){
  console.error('Usage: DYLXN_DEMO_APP_TOKEN=<operator-provided key> node eval/capture-holdout.mjs capture.json kb-...')
  process.exit(64)
}
validateHoldout()
const health=await fetch(base+'/health',{redirect:'error',signal:AbortSignal.timeout(8000)})
if(!health.ok)throw Error('Demo health check failed')
const before=await health.json()
const capture={time:new Date().toISOString(),mode:'live-demo',release,appVersion:before.ui,cases:[]}
for(const spec of holdoutCases){
  try{
    const response=await fetch(base+'/ask',{
      method:'POST',redirect:'error',signal:AbortSignal.timeout(50_000),
      headers:{'Content-Type':'application/json',Authorization:'Bearer '+token},
      body:JSON.stringify({question:spec.question,modelId:'cloudflare',graph:false}),
    })
    const result=await response.json().catch(()=>null)
    const body=result&&{
      knowledgeRelease:result.knowledgeRelease,answer:result.answer,grounded:result.grounded,reason:result.reason,
      verification:result.web?.verification??result.verification,
      sources:result.sources?.map(({source,title})=>({source,title})),
    }
    capture.cases.push({id:spec.id,status:response.status,timing:response.headers.get('Server-Timing'),body})
    if(response.status===401||response.status===403)break
  }catch{
    capture.cases.push({id:spec.id,status:0,body:null})
  }
}
const after=await fetch(base+'/health',{redirect:'error',signal:AbortSignal.timeout(8000)}).then(x=>x.ok?x.json():null).catch(()=>null)
capture.versionUnchanged=after?.ui===capture.appVersion
// Exclusive create: do not overwrite earlier evidence. No headers, cookies or token are captured.
writeFileSync(output,JSON.stringify(capture,null,2)+'\n',{flag:'wx',mode:0o600})
const score=gradeHoldout(capture,{release})
for(const row of score.rows)console.log(row.failures.length?'FAIL':'PASS',row.id,row.failures.join('; '))
console.log(score.pass+'/'+score.total+' live holdout cases')
if(score.pass!==score.total||!capture.versionUnchanged)process.exitCode=1
