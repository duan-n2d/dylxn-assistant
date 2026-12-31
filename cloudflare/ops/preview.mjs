import { execFileSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { isDeepStrictEqual } from 'node:util'
import { unstable_readConfig } from 'wrangler'
import installed from '../node_modules/wrangler/package.json' with { type: 'json' }
import lock from '../package-lock.json' with { type: 'json' }

const [mode, ...extra] = process.argv.slice(2)
if (extra.length || !['--check', '--upload'].includes(mode)) throw Error('Expected --check or --upload only')
if (mode === '--upload' && (!process.env.WORKERS_CI_BRANCH || process.env.WORKERS_CI_BRANCH === 'main')) {
  throw Error('Preview uploads require a non-main Workers Builds branch')
}
if (installed.version !== lock.packages['node_modules/wrangler'].version) {
  throw Error('Wrangler must match package-lock.json. Run npm ci in cloudflare/')
}

// Wrangler preview has no dry run. Use the same allowlisted config for both
// commands, with no top-level storage, secrets, assets or build hooks.
const { name, main, compatibility_date, compatibility_flags, previews } =
  unstable_readConfig({ config: 'wrangler.jsonc' }, { useRedirectIfAvailable: false })
if (name !== 'dylxn-assistant' || main !== resolve('src/index.ts') ||
    !isDeepStrictEqual(previews, { vars: {}, observability: { enabled: false } })) {
  throw Error('Expected the Dylxn entry point and a binding-free previews block')
}
const dir = mkdtempSync(join(tmpdir(), 'dylxn-preview-'))
try {
  const config = join(dir, 'wrangler.json')
  const emptyEnv = join(dir, 'empty.env')
  writeFileSync(emptyEnv, '')
  writeFileSync(config, JSON.stringify({ name, main, compatibility_date, compatibility_flags, previews, ...previews }))
  const wrangler = (...args) => execFileSync(process.execPath, [
    'node_modules/wrangler/bin/wrangler.js', ...args, '--config', config, '--env-file', emptyEnv,
  ], { stdio: 'inherit' })

  if (mode === '--check') {
    wrangler('deploy', '--dry-run', '--outdir', join(dir, 'bundle'))
    const { checkPreview } = await import('../tests/preview/deny.mjs')
    await checkPreview(join(dir, 'bundle', 'index.js'), compatibility_date, compatibility_flags)
  } else {
    // Updates can inherit a previous Preview's secrets even with --ignore-base-config.
    wrangler('preview', '--ignore-base-config', '--name', 'check-' + randomUUID())
  }
} finally {
  rmSync(dir, { recursive: true, force: true })
}
