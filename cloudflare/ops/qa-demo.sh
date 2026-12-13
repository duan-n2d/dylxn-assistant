#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
npm run typecheck
node ops/demo-config.mjs test
out="$(mktemp -d)"
trap 'rm -rf -- "$out"' EXIT
bash ops/worker-dry-run.sh wrangler.demo.example.json "$out"
export DYLXN_TEST_BUNDLE="$out/index.js" PYTHONDONTWRITEBYTECODE=1
node --test tests/*.mjs
python3 -m unittest discover -s tests -p 'test_*.py'
node eval/measure-retrieval.mjs
node eval/check-answer-quality.mjs
node eval/check-holdout.mjs
python3 eval/prepare-demo-graph.py
