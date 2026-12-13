#!/usr/bin/env bash
# One operator entry point. --check never publishes or needs a Cloudflare login.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

case "${1:-}" in
  --check)
    [[ $# -eq 1 ]] || exit 64
    exec bash ops/qa-demo.sh
    ;;
  --publish)
    [[ $# -eq 2 && "$2" == DEPLOY-DEMO-CODE ]] || {
      echo 'Usage: bash ops/deploy-demo.sh --publish DEPLOY-DEMO-CODE' >&2
      exit 64
    }
    bash ops/qa-demo.sh
    node ops/demo-config.mjs verify wrangler.demo.json
    exec env -u CLOUDFLARE_ACCOUNT_ID -u CF_ACCOUNT_ID WRANGLER_SEND_METRICS=false \
      ./node_modules/.bin/wrangler deploy --keep-vars --config wrangler.demo.json
    ;;
  *)
    echo 'Usage: bash ops/deploy-demo.sh --check | --publish DEPLOY-DEMO-CODE' >&2
    exit 64
    ;;
esac
