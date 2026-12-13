#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
if [[ "$#" != 2 ]]; then
  echo 'Usage: bash ops/worker-dry-run.sh CONFIG ABSOLUTE_OUTDIR' >&2
  exit 2
fi
config=$1
outdir=$2
if [[ "$outdir" != /* ]]; then
  echo 'Dry-run output directory must be absolute.' >&2
  exit 2
fi
home="$(mktemp -d)"
trap 'rm -rf -- "$home"' EXIT
# CI and local validation cannot pick up a browser OAuth cache, API token or
# account-id override. Wrangler bundles locally without writing to Cloudflare.
env -i PATH="$PATH" HOME="$home" XDG_CONFIG_HOME="$home/.config" CI=true WRANGLER_SEND_METRICS=false \
  ./node_modules/.bin/wrangler deploy --dry-run --config "$config" --outdir "$outdir"
