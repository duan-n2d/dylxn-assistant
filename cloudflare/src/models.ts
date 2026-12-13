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
