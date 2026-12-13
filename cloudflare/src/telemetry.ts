/** Per-request diagnostics: fixed stage names, durations and status only. */
type Stage = 'snapshot'|'faq'|'semantic'|'keyword'|'graph'|'rerank'|'generation'|'curated_verify'|'web'|'web_rank'|'web_answer'|'web_verify'|'web_save'|'api_fallback'
type Failure = 'error'|'timeout'|'budget'
export type Attempt<T> = {status:'ok';value:T}|{status:Failure}
type Phase = {ms:number;status:'ok'|Failure;providerStatus?:number}

export class AskTrace {
  readonly id=crypto.randomUUID()
  private readonly start=performance.now()
  readonly stages:Partial<Record<Stage,Phase>>={}
  private readonly budgetMs:number
  constructor(budgetMs=42000) {this.budgetMs=budgetMs}

  remainingMs() { return Math.max(0,Math.floor(this.budgetMs-(performance.now()-this.start))) }

  recordFallbackHttpError(status:number) {
    const phase=this.stages.api_fallback
    if(phase&&Number.isInteger(status)&&status>=400&&status<=599){
      phase.status='error'
      phase.providerStatus=status
    }
  }

  async run<T>(name:Stage,ms:number,fn:(signal:AbortSignal)=>Promise<T>, minUsefulMs=1, reserveMs=0):Promise<Attempt<T>> {
    const remaining=Math.max(0,this.remainingMs()-reserveMs)
    if(remaining<minUsefulMs){
      this.stages[name]={ms:0,status:'budget'}
      return {status:'budget'}
    }
    const cap=Math.min(ms,remaining)
    const reason=cap<ms?'budget':'timeout'
    const start=performance.now()
    const controller=new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const operation=Promise.resolve().then(()=>fn(controller.signal)).then(
      (value):Attempt<T>=>({status:'ok',value}),
      ():Attempt<T>=>({status:'error'}),
    )
    const timeout=new Promise<Attempt<T>>(resolve=>{
      timer=setTimeout(()=>{resolve({status:reason});controller.abort()},cap)
    })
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
