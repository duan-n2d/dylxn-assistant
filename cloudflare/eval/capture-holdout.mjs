import {writeFileSync} from 'node:fs'
import {holdoutCases,validateHoldout,gradeHoldout} from './check-holdout.mjs'

const base='https://assistant.dylxn-app.workers.dev'
const [output,release,...extra]=process.argv.slice(2)
const access=process.env.DYLXN_DEMO_ACCESS_COOKIE
const session=process.env.DYLXN_DEMO_SESSION_COOKIE
if(!output||!/^kb-[a-f0-9]{16}$/.test(release??'')||extra.length||
   !/^[\w-]+\.[\w-]+\.[\w-]+$/.test(access??'')||!/^[a-f0-9-]{36}$/.test(session??'')){
  console.error('Require current owner Access and PIN session cookies. Usage: node eval/capture-holdout.mjs capture.json kb-...')
  process.exit(64)
}
validateHoldout()
const headers={Cookie:'CF_Authorization='+access+'; __Host-dylxn='+session,Origin:base}
const health=await fetch(base+'/health',{headers,redirect:'error',signal:AbortSignal.timeout(8000)})
if(!health.ok)throw Error('Demo health check failed')
const before=await health.json()
if(before.ui!=='owner-pin-v28')throw Error('Unexpected Worker UI version')
const capture={time:new Date().toISOString(),mode:'live-demo',release,appVersion:before.ui,cases:[]}
for(const spec of holdoutCases){
  try{
    const response=await fetch(base+'/ask',{
      method:'POST',redirect:'error',signal:AbortSignal.timeout(50_000),
      headers:{'Content-Type':'application/json',...headers},
      body:JSON.stringify({question:spec.question,modelId:'cloudflare',graph:false}),
    })
    const result=await response.json().catch(()=>null)
    const body=result&&{
      knowledgeRelease:result.knowledgeRelease,answer:result.answer,grounded:result.grounded,reason:result.reason,
      verification:result.web?.verification??result.verification,
      retrieval:result.retrieval,web:result.web?{state:result.web.state}:undefined,
      sources:result.sources?.map(({source,title})=>({source,title})),
    }
    capture.cases.push({id:spec.id,status:response.status,timing:response.headers.get('Server-Timing'),body})
    if(response.status===401||response.status===403)break
  }catch{
    capture.cases.push({id:spec.id,status:0,body:null})
  }
}
const after=await fetch(base+'/health',{headers,redirect:'error',signal:AbortSignal.timeout(8000)}).then(x=>x.ok?x.json():null).catch(()=>null)
capture.versionUnchanged=after?.ui===capture.appVersion
// Exclusive create: do not overwrite earlier evidence. No headers, cookies or token are captured.
writeFileSync(output,JSON.stringify(capture,null,2)+'\n',{flag:'wx',mode:0o600})
const score=gradeHoldout(capture,{release})
for(const row of score.rows)console.log(row.failures.length?'FAIL':'PASS',row.id,row.failures.join('; '))
console.log(score.pass+'/'+score.total+' live holdout cases')
if(score.pass!==score.total||!capture.versionUnchanged)process.exitCode=1
