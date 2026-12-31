import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// These are identity checks, not credentials. A valid but different account,
// database, template or resource fails closed. Avoid tracking the raw IDs.
const accountFingerprint = '7ffef6742df5434917f2e95172fda020860fe2bb29b5d836c8019f976184cabd'
const databaseFingerprint = 'a04a001720e0dc05fc6d7c67b1ef34c87bf89050a9b41e66958a404df6403709'
const digest = (value) => createHash('sha256').update(value).digest('hex')
const envError = (label) => new Error(`Refusing demo deployment: invalid or unpinned ${label}.`)

export function validateTarget(account, database) {
  if (typeof account !== 'string' || !/^[a-f0-9]{32}$/.test(account) || digest(account) !== accountFingerprint) {
    throw envError('account ID')
  }
  if (typeof database !== 'string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(database) ||
      digest(database) !== databaseFingerprint) {
    throw envError('D1 database ID')
  }
}

export function validateResources(config) {
  if (config.name !== 'assistant' ||
      config.d1_databases?.length !== 1 ||
      config.d1_databases[0].binding !== 'DB' ||
      config.d1_databases[0].database_name !== 'dylxn_demo_1212' ||
      config.vectorize?.length !== 1 ||
      config.vectorize[0].binding !== 'VECTORIZE' ||
      config.vectorize[0].index_name !== 'dylxn-knowledge-demo-1212' ||
      config.ai?.binding !== 'AI' ||
      config.main !== 'src/index.ts' ||
      config.vars?.KNOWLEDGE_RELEASES !== '1' ||
      config.workers_dev !== true || config.preview_urls !== false ||
      config.route != null || config.routes != null || config.env != null ||
      JSON.stringify(config.secrets?.required) !== JSON.stringify(['OWNER_ACCESS', 'OWNER_PIN']) ||
      ['OWNER_PIN', 'OWNER_ACCESS', 'LOCAL_DEVELOPMENT'].some(k => k in config.vars) ||
      config.triggers != null) {
    throw envError('Worker, D1, Vectorize or bindings')
  }
}

function render({ DYLXN_DEMO_ACCOUNT_ID, DYLXN_DEMO_DATABASE_ID }) {
  validateTarget(DYLXN_DEMO_ACCOUNT_ID, DYLXN_DEMO_DATABASE_ID)
  const template = JSON.parse(readFileSync(new URL('../wrangler.demo.example.json', import.meta.url), 'utf8'))
  validateResources(template)
  template.account_id = DYLXN_DEMO_ACCOUNT_ID
  template.d1_databases[0].database_id = DYLXN_DEMO_DATABASE_ID
  return template
}

function selfTest() {
  const template = JSON.parse(readFileSync(new URL('../wrangler.demo.example.json', import.meta.url), 'utf8'))
  validateResources(template)
  assert.throws(() => validateTarget(template.account_id, template.d1_databases[0].database_id), /unpinned account/)
  for (const changed of [
    {...template, name: 'dylxn-assistant'},
    {...template, name: 'dylxn-assistant-demo-1212'},
    {...template, d1_databases: [...template.d1_databases, {binding: 'EXTRA'}]},
    {...template, vectorize: [{binding: 'VECTORIZE', index_name: 'dylxn-knowledge'}]},
    {...template, vars: {...template.vars, KNOWLEDGE_RELEASES: '0'}},
    {...template, secrets: {}},
    {...template, vars: {...template.vars, LOCAL_DEVELOPMENT:'1'}},
    {...template, env: {production: {}}},
    {...template, routes: ['example.invalid/*']},
  ]) {
    assert.throws(() => validateResources(changed), /unpinned Worker/)
  }
  console.log('Demo config preflight checks passed.')
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [action, path = 'wrangler.demo.json'] = process.argv.slice(2)
  try {
    if (action === 'materialize') {
      // Exclusive create, never overwrite a recognized local config.
      writeFileSync(path, JSON.stringify(render(process.env), null, 2) + '\n', {flag: 'wx', mode: 0o600})
      console.log('Demo config generated (credentials not written).')
    } else if (action === 'verify') {
      const config = JSON.parse(readFileSync(path, 'utf8'))
      validateResources(config)
      validateTarget(config.account_id, config.d1_databases[0].database_id)
      console.log('Pinned demo target verified.')
    } else if (action === 'test') {
      selfTest()
    } else {
      throw new Error('Usage: node ops/demo-config.mjs {materialize|verify|test} [wrangler.demo.json]')
    }
  } catch (error) {
    console.error(error.message)
    process.exitCode = 1
  }
}
