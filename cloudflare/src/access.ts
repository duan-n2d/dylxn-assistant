import type { MiddlewareHandler } from 'hono'
import { importJWK, jwtVerify, type JWK } from 'jose'

export interface AccessEnv {
  DB: D1Database
  OWNER_ACCESS?: string
  OWNER_PIN?: string
  LOCAL_DEVELOPMENT?: string
}

type Owner = {
  origin: string
  issuer: string
  audience: string
  subject: string
  email: string
  jwk: JWK
}
const cookie = '__Host-dylxn'
const sessionAge = 1800
const digits = (s: unknown): s is string => typeof s === 'string' && /^[0-9]{4}$/.test(s)

function configuration(env: AccessEnv, origin: string): Owner | null {
  if (!env.DB || !env.OWNER_ACCESS || !digits(env.OWNER_PIN)) return null
  const local = env.LOCAL_DEVELOPMENT === '1' && /^https:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin)
  if (!origin.startsWith('https://') || (!local && env.OWNER_PIN === '1991')) return null
  const owner: Owner = JSON.parse(env.OWNER_ACCESS)
  if (owner.origin !== origin || ![owner.issuer, owner.audience, owner.subject, owner.email, owner.jwk?.kid]
    .every(x => typeof x === 'string' && x.trim().length > 0 && x.trim() === x)) return null
  if (!/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(owner.issuer) ||
      owner.jwk.kty !== 'RSA' || owner.jwk.d || !owner.jwk.n || !owner.jwk.e) return null
  return owner
}

// Use only a pinned public key. No trust in email headers, token-supplied keys or URLs.
async function verifyOwner(owner: Owner, token: string): Promise<number | null> {
  if (!token || token.length > 16384) return null
  const key = await importJWK(owner.jwk, 'RS256')
  const {payload, protectedHeader} = await jwtVerify(token, key, {
    algorithms: ['RS256'], issuer: owner.issuer, audience: owner.audience, subject: owner.subject,
    requiredClaims: ['iat', 'exp', 'email'], maxTokenAge: '24h',
  })
  if (protectedHeader.kid !== owner.jwk.kid || payload.email !== owner.email ||
      payload.type !== 'app' || !Number.isSafeInteger(payload.exp)) return null
  return payload.exp!
}

function sessionCookie(value: string, ttl: number) {
  return cookie+'='+value+'; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age='+ttl
}

async function digest(value: string, owner: Owner, pin: string) {
  const input = JSON.stringify([value, owner.origin, owner.issuer, owner.audience, owner.subject, owner.email, pin])
  const hash = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(input))
  return btoa(String.fromCharCode(...new Uint8Array(hash)))
}

function samePin(a: string, b: string) {
  let diff = 0
  for (let i = 0; i < 4; ++i) diff |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return diff === 0
}

// Registered after the public shell and health check, before all private handlers.
export const requireAccess: MiddlewareHandler<{Bindings: AccessEnv}> = async (c, next) => {
  const origin = new URL(c.req.url).origin
  const supplied = c.req.header('Origin')
  const post = c.req.method === 'POST'
  const forbidden = () => c.json({detail:'Cần xác thực chủ tài khoản.'}, 403)
  const unavailable = () => c.json({detail:'Đăng nhập chưa sẵn sàng.'}, 503)
  const denied = () => c.json({detail:'Cần nhập mã PIN hợp lệ.'}, 401)
  if ((post || supplied !== undefined) && supplied !== origin) return forbidden()
  if (c.req.header('Sec-Fetch-Site') === 'cross-site') return forbidden()
  if (post && !/^application\/json(?:\s*;|$)/i.test(c.req.header('Content-Type') ?? '')) return forbidden()

  try {
    const owner = configuration(c.env, origin)
    if (!owner) return unavailable()
    const exp = await verifyOwner(owner, c.req.header('Cf-Access-Jwt-Assertion') ?? '').catch(() => null)
    if (!exp) return forbidden()
    const pin = c.env.OWNER_PIN!
    const db = c.env.DB
    if (post && c.req.path === '/session') {
      // Reserve before parsing/comparing. One atomic write per attempt, shared by every isolate.
      // Five attempts total, including successes, then one quiet hour. No reset on logout.
      const reservation = await db.prepare(`
        UPDATE owner_access
        SET attempts = CASE WHEN last_attempt <= unixepoch()-3600 THEN 1 ELSE attempts+1 END,
            last_attempt = unixepoch()
        WHERE singleton=1 AND (attempts<5 OR last_attempt <= unixepoch()-3600)
      `).run()
      if (!reservation.success) return unavailable()
      if (reservation.meta.changes !== 1) return c.json({detail:'Đã hết lượt. Hãy thử lại sau một giờ.'}, 429)
      const body = await c.req.json<{pin?: unknown}>().catch(() => null)
      if (!digits(body?.pin) || !samePin(body.pin, pin)) return denied()
      const value = crypto.randomUUID()
      const ttl = Math.min(sessionAge, exp - Math.floor(Date.now()/1000))
      if (ttl <= 0) return forbidden()
      const saved = await db.prepare(`
        UPDATE owner_access SET session_digest=?, expires_at=min(?,unixepoch()+?)
        WHERE singleton=1
      `).bind(await digest(value, owner, pin), exp, ttl).run()
      if (!saved.success || saved.meta.changes !== 1) return unavailable()
      c.header('Set-Cookie', sessionCookie(value, ttl))
      return c.json({ok:true})
    }
    const value = c.req.header('Cookie')?.split(';').map(x => x.trim())
      .find(x => x.startsWith(cookie+'='))?.slice(cookie.length+1)
    if (!value || !/^[a-f0-9-]{36}$/.test(value)) return denied()
    const hash = await digest(value, owner, pin)
    if (post && c.req.path === '/logout') {
      const removed = await db.prepare(`
        UPDATE owner_access SET session_digest=NULL, expires_at=NULL
        WHERE singleton=1 AND session_digest=?
      `).bind(hash).run()
      if (!removed.success) return unavailable()
      c.header('Set-Cookie', sessionCookie('', 0))
      return c.json({ok:true})
    }
    const session = await db.prepare(`
      SELECT 1 FROM owner_access WHERE singleton=1 AND session_digest=? AND expires_at>unixepoch()
    `).bind(hash).first()
    if (!session) return denied()
  } catch {
    return unavailable()
  }
  await next()
}
