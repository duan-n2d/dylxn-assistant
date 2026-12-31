import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { Miniflare } from 'miniflare'

export async function checkPreview(bundle, compatibilityDate, compatibilityFlags) {
  let outbound = 0
  const mf = new Miniflare({
    host: '127.0.0.1', cf: false, telemetry: { enabled: false }, enableDevRegistry: false,
    workers: [{
      config: {
        name: 'preview-test', compatibilityDate, compatibilityFlags, env: {},
        manifest: {
          mainModule: 'index.js',
          modules: { 'index.js': { type: 'esm', contents: readFileSync(bundle, 'utf8') } },
        },
      },
      dev: {
        cacheAPI: false,
        outboundService: { type: 'fetcher', handler() {
          outbound++
          return new Response(null, { status: 502 })
        } },
      },
    }],
  })
  try {
    const origin = 'https://preview.example.invalid'
    const shell = await mf.dispatchFetch(origin + '/')
    assert.equal(shell.status, 200)
    assert.equal(shell.headers.get('set-cookie'), null)
    // Random CSP nonces can contain any four digits.
    assert.doesNotMatch((await shell.text()).replaceAll(/ nonce="[^"]+"/g, ''), /1991/)
    const health = await mf.dispatchFetch(origin + '/health')
    assert.equal(health.status, 200)
    assert.equal(health.headers.get('set-cookie'), null)
    assert.equal((await health.json()).status, 'ok')
    const spoofed = {
      'Cf-Access-Jwt-Assertion': 'synthetic.invalid.assertion',
      Authorization: 'Bearer synthetic', Cookie: '__Host-dylxn=' + 'a'.repeat(36),
    }
    for (const [path, body] of [
      ['/session', { pin: '1991' }], ['/models'], ['/ask', { question: 'test' }], ['/logout', {}],
    ]) {
      for (const credentials of [{}, spoofed]) {
        const response = await mf.dispatchFetch(origin + path, {
          headers: { Origin: origin, 'Content-Type': 'application/json', ...credentials },
          method: body ? 'POST' : 'GET', body: JSON.stringify(body), redirect: 'manual',
        })
        assert.equal(response.status, 503, path)
        assert.equal(response.headers.get('set-cookie'), null, path)
        assert.deepEqual(Object.keys(await response.json()), ['detail'], path)
      }
    }
    assert.equal(outbound, 0)
    console.log('Preview workerd check passed: public shell and health, protected routes 503, no cookies or outbound fetches')
  } finally {
    await mf.dispose()
  }
}
