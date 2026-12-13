# Dylxn demo release controls

The demo Worker is a separate target; these commands must not be used to deploy
the original Worker or Learning OS. The old Cloudflare workflow is now a manual
**plan only**. Code publishing and knowledge activation are independent.

## Credentials-free QA

From the repository root on Linux (or WSL), after installing the locked
dependencies from `cloudflare/package-lock.json`:

```sh
cd cloudflare
npm ci
bash ops/qa-demo.sh
```

The dry run uses a checked-in configuration with placeholder Cloudflare IDs and
a temporary home directory in a cleared environment. It only bundles code.
Tests and evaluations are passed the absolute bundle path. See the separately
labeled live QA checklist for checks that require a real demo.

## Manually deploy code only

When the workflow definition is on the repository’s default branch, select
`dylxn-demo-hardening` in **Deploy Dylxn demo code (manual)**, enter
`DEPLOY-DEMO-CODE`, and enter the full SHA of the reviewed commit. GitHub only
receives a [manual dispatch for a workflow on the default branch](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onworkflow_dispatch).
Pushing the demo branch runs CI; it does not deploy, ingest, or activate data.

The `cloudflare-dylxn-demo` GitHub environment must exist and must be configured
by an operator. Restrict its deployment branches to the demo branch and set
your desired approval rules before enabling the job. Store
`DYLXN_DEMO_ACCOUNT_ID`, `DYLXN_DEMO_DATABASE_ID`, and a demo-account-scoped
Worker code token as environment secrets, named `DYLXN_DEMO_CODE_API_TOKEN`
for the token. Set the environment variable
`DYLXN_DEMO_ENABLE_CODE_DEPLOY=true` only when that environment is ready.
Do not reuse the original or Learning OS credential. Use a code publishing
token without Vectorize write or D1 write permissions. The job requires exact
target fingerprints and runs QA on the same selected commit before receiving
any deploy secrets.

The Worker must already have its runtime secrets configured and its required
D1 migrations and verified knowledge snapshot in place. Publishing code does
not modify migrations, secrets, snapshots, DNS, or the original Worker. After
deploy, verify the version and run the demo smoke checklist. If the smoke check
fails, roll back the Worker to the last known good version without rolling back
unrelated knowledge data.

## Prepare or activate knowledge separately

Follow the `publish-demo-kb.py` process in the [Cloudflare README](../README.md)
with an explicit, account-scoped operator credential. Keep the generated
`wrangler.demo.json` local and ignored by Git. To reconstruct it from the
template, set the two demo ID environment variables above, then run:

```sh
node ops/demo-config.mjs materialize wrangler.demo.json
node ops/demo-config.mjs verify wrangler.demo.json
```

Never add a real auth token to either Wrangler config. The materializer refuses
to overwrite an existing file. For a legitimate change of demo account, review
and update the pinned fingerprints and target identities rather than weakening
the validation.
