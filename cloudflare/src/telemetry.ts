/** Per-request diagnostics: fixed stage names, durations and status only. */
type Stage = 'snapshot'|'faq'|'semantic'|'keyword'|'graph'|'rerank'|'generation'|'web'|'web_rank'|'web_answer'|'web_save'
type Failure = 'error'|'timeout'
export type Attempt<T> = {status:'ok';value:T}|{status:Failure}
type Phase = {ms:number;status:'ok'|Failure}

export class AskTrace {
  readonly id=crypto.randomUUID()
  private readonly start=performance.now()
  readonly stages:Partial<Record<Stage,Phase>>={}

  async run<T>(name:Stage,ms:number,fn:()=>Promise<T>):Promise<Attempt<T>> {
    const start=performance.now()
    let timer: ReturnType<typeof setTimeout> | undefined
    const operation=Promise.resolve().then(fn).then(
      (value):Attempt<T>=>({status:'ok',value}),
      ():Attempt<T>=>({status:'error'}),
    )
    const timeout=new Promise<Attempt<T>>(resolve=>{timer=setTimeout(()=>resolve({status:'timeout'}),ms)})
    const result=await Promise.race([operation,timeout])
    if(timer!==undefined)clearTimeout(timer)
    this.stages[name]={ms:Math.round(performance.now()-start),status:result.status}
    return result
  }

  finish(outcome:string,status:number,release:string|null,provider:string,sourceCount:number, emit=true) {
    const ms=Math.round(performance.now()-this.start)
    const timings=Object.entries(this.stages).map(([stage,d])=>stage+';dur='+d.ms)
    if(emit)console.info(JSON.stringify({event:'dylxn_ask',id:this.id,outcome,status,release,provider,sourceCount,ms,stages:this.stages}))
    return [...timings,'total;dur='+ms].join(', ')
  }
}
