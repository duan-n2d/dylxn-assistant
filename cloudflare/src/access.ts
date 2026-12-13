const enc = new TextEncoder()
const cookie = '__Host-dylxn'
const maxAge = 7 * 86400
type Purpose='login'|'session'|'pair'
export type AccessClaims={nonce:string;expiresAt:number;sessionUntil:number|null}

function b64(x: Uint8Array) {
  return btoa(String.fromCharCode(...x)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}
function bytes(s: string) {
  return Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), x => x.charCodeAt(0))
}
export async function signAccess(key:string,purpose:Purpose,ttl:number,sessionUntil?:number) {
  const now=Math.floor(Date.now()/1000)
  const expiry=Math.min(now+ttl,sessionUntil??Infinity)
  const claims:[Purpose,number,string,number?]=[purpose,expiry,crypto.randomUUID()]
  if(purpose==='pair'&&sessionUntil!==undefined)claims.push(sessionUntil)
  const msg=b64(enc.encode(JSON.stringify(claims)))
  const k=await crypto.subtle.importKey('raw', enc.encode(key), {name:'HMAC',hash:'SHA-256'}, false, ['sign'])
  const signature=await crypto.subtle.sign('HMAC', k, enc.encode(msg))
  return msg+'.'+b64(new Uint8Array(signature))
}
export async function accessClaims(key:string|undefined,value:string,purpose:Purpose):Promise<AccessClaims|null> {
  if(!key||!/^[A-Za-z0-9_-]{1,240}\.[A-Za-z0-9_-]{43}$/.test(value))return null
  try{
    const [msg,sig]=value.split('.')
    const k=await crypto.subtle.importKey('raw',enc.encode(key),{name:'HMAC',hash:'SHA-256'},false,['verify'])
    if(!await crypto.subtle.verify('HMAC',k,bytes(sig),enc.encode(msg)))return null
    const [type,expiresAt,nonce,sessionUntil]=JSON.parse(new TextDecoder().decode(bytes(msg)))
    if(type!==purpose||!Number.isSafeInteger(expiresAt)||expiresAt<=Math.floor(Date.now()/1000)||typeof nonce!=='string')return null
    if(purpose==='pair'&&(!Number.isSafeInteger(sessionUntil)||sessionUntil<expiresAt))return null
    return {nonce,expiresAt,sessionUntil:purpose==='pair'?sessionUntil:null}
  }catch{return null}
}
export async function accessNonce(key:string|undefined,value:string,purpose:Purpose) {
  return (await accessClaims(key,value,purpose))?.nonce??null
}
export function fromCookie(header: string) {
  return header.split(';').map(x => x.trim()).find(x => x.startsWith(cookie+'='))?.slice(cookie.length+1) ?? ''
}
export const sessionAge = maxAge
export function sessionCookie(value: string, ttl = maxAge) {
  return cookie+'='+value+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age='+ttl
}
