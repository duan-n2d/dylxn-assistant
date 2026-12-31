import assert from 'node:assert/strict'
import {mkdtempSync,mkdirSync,copyFileSync,writeFileSync,readFileSync,existsSync,rmSync} from 'node:fs'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {fileURLToPath} from 'node:url'
import {spawnSync} from 'node:child_process'
import test from 'node:test'

test('publish driver cannot invoke any publisher after failed QA or failed pin verification',()=>{
  const dir=mkdtempSync(join(tmpdir(),'dylxn-deploy-gate-'))
  try {
    const ops=join(dir,'ops'), bins=join(dir,'node_modules/.bin'), mock=join(dir,'mock'), log=join(dir,'calls')
    for(const path of [ops,bins,mock])mkdirSync(path,{recursive:true})
    copyFileSync(new URL('../ops/deploy-demo.sh',import.meta.url),join(ops,'deploy-demo.sh'))
    writeFileSync(join(ops,'qa-demo.sh'),'echo qa >> "$CALL_LOG"\nexit "$QA_CODE"\n')
    writeFileSync(join(mock,'node'),'#!/bin/sh\necho pin >> "$CALL_LOG"\nexit "$PIN_CODE"\n',{mode:0o755})
    writeFileSync(join(bins,'wrangler'),'#!/bin/sh\nprintf "deploy %s\\n" "$*" >> "$CALL_LOG"\n',{mode:0o755})
    const run=(args,qa=0,pin=0)=>{
      rmSync(log,{force:true})
      const r=spawnSync('bash',[join(ops,'deploy-demo.sh'),...args],{
        env:{...process.env,PATH:mock+':'+process.env.PATH,CALL_LOG:log,QA_CODE:String(qa),PIN_CODE:String(pin)},encoding:'utf8',
      })
      return {status:r.status,calls:existsSync(log)?readFileSync(log,'utf8').trim().split('\n'):[]}
    }
    assert.deepEqual(run(['--publish','DEPLOY-DEMO-CODE'],3),{status:3,calls:['qa']})
    assert.deepEqual(run(['--publish','DEPLOY-DEMO-CODE'],0,7),{status:7,calls:['qa','pin']})
    assert.deepEqual(run(['--publish','WRONG']),{status:64,calls:[]})
    assert.deepEqual(run(['--check']),{status:0,calls:['qa']})
    assert.deepEqual(run(['--check','--publish']),{status:64,calls:[]})
    assert.deepEqual(run(['--publish','DEPLOY-DEMO-CODE']),{status:0,calls:['qa','pin','deploy deploy --keep-vars --config wrangler.demo.json']})
  } finally {rmSync(dir,{recursive:true,force:true})}
})

test('held-out grading rejects missing cases, changed release, unsupported citation and invalid verification',async()=>{
  const {holdoutCases,gradeHoldout,validateHoldout}=await import('../eval/check-holdout.mjs')
  const release='kb-00000000000000ab'
  validateHoldout()
  const full={cases:holdoutCases.map(spec=>{
    const body={knowledgeRelease:release,grounded:spec.outcome==='answer'}
    if(spec.outcome==='refusal')Object.assign(body,{reason:'no_relevant',answer:'Tài liệu hiện tại không đủ thông tin để trả lời.',sources:[]})
    else Object.assign(body,{reason:spec.reason,verification:'passed',
      answer:spec.facts.map((f,i)=>f.terms[0]+' [Nguồn '+(i+1)+'].').join(' '),
      sources:spec.facts.map(f=>({source:f.path,title:f.titlePrefix})),
    })
    return {id:spec.id,status:200,body}
  })}
  assert.equal(gradeHoldout(full,{release}).pass,8)
  assert.equal(gradeHoldout({cases:full.cases.slice(0,-1)},{release}).pass,7)
  assert.equal(gradeHoldout(full,{release:'kb-00000000000000cd'}).pass,0)
  assert.throws(()=>gradeHoldout({...full,cases:[...full.cases,full.cases[0]]},{release}),/duplicate/)
  const incomplete=structuredClone(full)
  const refusal=incomplete.cases.find(row=>!row.body.grounded)
  refusal.body.web={state:'unavailable'}
  assert.equal(gradeHoldout(incomplete,{release}).pass,7)
  const bad=structuredClone(full)
  bad.cases[0].body.answer=bad.cases[0].body.answer.replace('[Nguồn 1]','[Nguồn 1e0]')
  bad.cases[1].body.sources[0].source='related-secondary.md'
  bad.cases[2].body.verification='off'
  bad.cases[4].status=503;bad.cases[4].body.reason='knowledge_unavailable'
  assert.equal(gradeHoldout(bad,{release}).pass,4)
})

test('capture harness uses both cookies, rejects redirects and omits credentials from reports',()=>{
  const dir=mkdtempSync(join(tmpdir(),'dylxn-synthetic-'))
  try{
    const output=join(dir,'capture.json')
    const env={...process.env,DYLXN_DEMO_ACCESS_COOKIE:'sample.fake.jwt',DYLXN_DEMO_SESSION_COOKIE:'a'.repeat(36)}
    const mock=`
      globalThis.fetch=async(url,opts)=>{
        if(opts.redirect!=='error'||opts.headers.Origin!==new URL(url).origin||
           opts.headers.Cookie!=='CF_Authorization=sample.fake.jwt; __Host-dylxn='+'a'.repeat(36))throw Error('Unexpected headers')
        return url.endsWith('/health')?Response.json({ui:'owner-pin-v28'}):Response.json({},{status:403})
      }
    `
    const r=spawnSync(process.execPath,['--import','data:text/javascript;base64,'+Buffer.from(mock).toString('base64'),
      fileURLToPath(new URL('../eval/capture-holdout.mjs',import.meta.url)),output,'kb-00000000000000ab'],
      {env,encoding:'utf8'})
    assert.equal(r.status,1)
    const file=readFileSync(output,'utf8')
    assert.doesNotMatch(file+r.stdout+r.stderr,/sample\.fake\.jwt|a{36}/)
    assert.equal(JSON.parse(file).cases[0].status,403)
  }finally{rmSync(dir,{recursive:true,force:true})}
})
