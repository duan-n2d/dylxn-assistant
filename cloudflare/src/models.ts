const routes = {
  openrouter: 'https://openrouter.ai/api/v1/chat/completions',
  gemini: 'https://generativelanguage.googleapis.com/v1beta/openai/chat/completions',
} as const
type Provider = keyof typeof routes
export type Profile = {id:string; name:string; provider:Provider; model:string; key:string}
type Message = { role: 'user' | 'system'; content: string }
const supported = (x: unknown): x is Provider => x === 'openrouter' || x === 'gemini'
const validModel = (x: unknown): x is string => typeof x==='string' && /^[a-zA-Z0-9_.:/-]{1,160}$/.test(x)
const validKey = (x: unknown): x is string => typeof x==='string' && /^[\x21-\x7E]{8,512}$/.test(x)

export function savedProfiles(raw: string | undefined): Profile[] {
  try {
    const list = JSON.parse(raw ?? '[]')
    if (!Array.isArray(list)) return []
    const seen = new Set<string>()
    return list.slice(0,20).flatMap((x: Partial<Profile> | null) => {
      if (!x || typeof x.id!=='string' || !/^[a-z0-9_-]{1,32}$/.test(x.id) || x.id==='cloudflare' || seen.has(x.id) ||
        typeof x.name!=='string' || !x.name.trim() || x.name.length>60 ||
        !supported(x.provider) || !validModel(x.model) || !validKey(x.key)) return []
      seen.add(x.id)
      return [{id:x.id,name:x.name.trim(),provider:x.provider,model:x.model,key:x.key}]
    })
  } catch { return [] }
}
export function temporaryProfile(raw: unknown): Profile | null {
  if (!raw || typeof raw !== 'object') return null
  const {provider, model, key}=raw as Partial<Profile>
  return supported(provider) && validModel(model) && validKey(key) ?
    {id:'temporary',name:'Model theo phiên',provider,model,key} : null
}
export async function callExternal(profile: Profile, messages: Message[], maxTokens=512, signal?:AbortSignal) {
  const res = await fetch(routes[profile.provider], {
    method:'POST',redirect:'error',signal:signal??AbortSignal.timeout(45000),
    headers:{'Content-Type':'application/json',Authorization:'Bearer '+profile.key},
    body:JSON.stringify({model:profile.model,messages,max_tokens:maxTokens,stream:false}),
  })
  if (!res.ok) throw new Error('Provider HTTP '+res.status)
  return res.json()
}

const FALLBACK_PROMPT='Answer in the language of the question. For learning plans, give concrete phases, exercises, a project and how to verify progress. Be clear about assumptions and uncertainty. Do not invent citations or claim to have used the Dylxn knowledge base. When a web search tool is available and useful, look for primary sources before answering.'
export async function callFallback(profile:Profile,question:string,signal:AbortSignal) {
  const response=await fetch(routes[profile.provider],{
    method:'POST',redirect:'error',signal,
    headers:{'Content-Type':'application/json',Authorization:'Bearer '+profile.key},
    body:JSON.stringify({model:profile.model,stream:false,max_tokens:1400,
      messages:[{role:'system',content:FALLBACK_PROMPT},{role:'user',content:question}],
      // Explicit bounded search; no client-side tool execution or link fetching.
      ...(profile.provider==='openrouter'?{max_tool_calls:1,tools:[{type:'openrouter:web_search',parameters:{engine:'exa',max_results:3,max_uses:1}}]}:{}),
    }),
  }).catch(()=>null)
  if(!response)return {state:'transport' as const}
  if(!response.ok)return {state:'provider_http' as const,httpStatus:response.status}
  const payload=await response.json().catch(()=>null) as {error?:{code?:unknown};choices?:Array<{finish_reason?:string;message?:{content?:unknown;annotations?:unknown}}> }|null
  const code=payload?.error?.code
  if(typeof code==='number'&&Number.isInteger(code)&&code>=400&&code<=599)return {state:'provider_http' as const,httpStatus:code}
  const choice=payload?.choices?.[0], raw=choice?.message?.content
  if(choice?.finish_reason!=='stop'||typeof raw!=='string'||!raw.trim()||raw.length>16000)
    return {state:choice?.finish_reason==='length'?'truncated' as const:'invalid' as const}
  // Only API annotations are candidate references. Model text never creates source records.
  const refs: Array<{title:string;source:string;heading:null;excerpt:string;origin:'provider'}>=[]
  const seen=new Set<string>()
  const annotations=choice?.message?.annotations
  if(profile.provider==='openrouter'&&Array.isArray(annotations))for(const item of annotations.slice(0,32)){
    if(item?.type!=='url_citation')continue
    const {url,title}=item.url_citation??item
    if(typeof url!=='string'||url.length>2048)continue
    try{
      const u=new URL(url)
      if(u.protocol!=='https:'||u.username||u.password||u.port||!u.hostname.includes('.')||seen.has(u.href))continue
      seen.add(u.href)
      refs.push({title:typeof title==='string'&&title.trim()?title.trim().slice(0,160):u.hostname,
        source:u.href,heading:null,excerpt:'Nguồn do nhà cung cấp trả về, chưa được Dylxn kiểm chứng.',origin:'provider'})
      if(refs.length>=5)break
    }catch{continue}
  }
  return {state:'answered' as const,answer:raw.trim(),sources:refs}
}
