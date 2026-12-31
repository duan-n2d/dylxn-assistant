// Local compilation only. No upload, targeting, migration or provisioning step.
import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const home = mkdtempSync(join(tmpdir(), 'dylxn-build-'))
try {
  const env = {
    PATH: process.env.PATH, SystemRoot: process.env.SystemRoot,
    HOME: home, USERPROFILE: home, XDG_CONFIG_HOME: home, APPDATA: home, LOCALAPPDATA: home,
    TMP: home, TEMP: home, TMPDIR: home, CI: 'true', WRANGLER_SEND_METRICS: 'false',
    CLOUDFLARE_LOAD_DEV_VARS_FROM_DOT_ENV: 'false',
  }
  const result = spawnSync(process.execPath, [
    'node_modules/wrangler/bin/wrangler.js', 'deploy', '--dry-run',
    '--config', 'wrangler.demo.example.json', '--outdir', join(home, 'bundle'),
  ], {env, stdio:'inherit'})
  if (result.error) throw result.error
  process.exitCode = result.status ?? 1
} finally {
  rmSync(home, {recursive:true, force:true})
}
