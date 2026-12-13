/** Local-only driver for an actual Workers AI binding. Do not deploy. */
import fixtures from './verify-claim-fixtures.json'
import {VERIFIER,verificationInput,scoresFor,SUPPORT_THRESHOLD} from '../src/claim-verifier'

export default {
  async fetch(req:Request,env:{AI:{run:(model:string,input:unknown)=>Promise<unknown>}}) {
    const url=new URL(req.url)
    if(url.hostname!=='localhost'&&url.hostname!=='127.0.0.1'||req.method!=='POST')return new Response(null,{status:404})
    const split=url.searchParams.get('split')
    const group=Number(url.searchParams.get('group')??0)
    if((split!=='calibration'&&split!=='holdout')||!Number.isInteger(group)||group<0||group>1)return new Response(null,{status:400})
    const rows=fixtures.filter(x=>x.split===split).slice(group*4,group*4+4)
    const start=performance.now()
    try {
      const raw=await env.AI.run(VERIFIER,verificationInput(rows.map(({claim,evidence})=>({claim,evidence}))))
      const scores=scoresFor(raw,rows.length)
      return Response.json({ms:Math.round(performance.now()-start),group,split,threshold:SUPPORT_THRESHOLD,
        rows:rows.map(({id,supported},i)=>({id,supported,score:scores?.[i]??null}))})
    }catch(error){
      return Response.json({status:'error',type:error instanceof Error?error.name:'Unknown'}, {status:502})
    }
  },
}
