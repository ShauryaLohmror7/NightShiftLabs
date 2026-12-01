#!/bin/sh
# Local QA and pitch evidence. Ports are also used by the build-time Next rewrites.
set -eu
cd "$(dirname "$0")/.."
root=$PWD
export NEXT_TELEMETRY_DISABLED=1
export NIGHTSHIFT_API_ORIGIN=http://127.0.0.1:8215

case "${1:-}" in
  setup)
    uv sync --frozen --extra test --directory w01-hello-world
    npm --prefix web ci --no-audit --no-fund
    (cd web && ./node_modules/.bin/playwright install chromium)
    ;;
  build)
    npm --prefix web run build
    ;;
  api)
    if [ "${B15_FIXTURES_ONLY:-0}" = 1 ]; then
      exec w01-hello-world/.venv/bin/python -m uvicorn nightshift.api.foundation:app --host 127.0.0.1 --port 8215 --no-access-log
    fi
    exec w01-hello-world/.venv/bin/python -m web.e2e.mock_api
    ;;
  web)
    exec web/node_modules/.bin/next start web --hostname 127.0.0.1 --port 3215
    ;;
  smoke|mock)
    if [ "$1" = smoke ]; then export B15_FIXTURES_ONLY=1; else export B15_FIXTURES_ONLY=0; fi
    cd web
    exec ./node_modules/.bin/playwright test
    ;;
  export-mock)
    [ "$#" = 2 ] || { echo 'export-mock needs a new output directory' >&2; exit 2; }
    exec node --import "$root/web/node_modules/tsx/dist/loader.mjs" web/e2e/export.ts local_mock contracts/v1/fixtures/ExecutionEvent.json "$2"
    ;;
  pitch-capture)
    shift
    exec w01-hello-world/.venv/bin/python -m web.e2e.pitch_capture "$@"
    ;;
  export-platform)
    [ "$#" = 4 ] || { echo 'export-platform needs EVENTS.jsonl NEW_DIRECTORY SDK_RUN_ID' >&2; exit 2; }
    exec node --import "$root/web/node_modules/tsx/dist/loader.mjs" web/e2e/export.ts platform "$2" "$3" "$4"
    ;;
  *)
    echo 'Usage: scripts/nightshift-delivery.sh setup|build|smoke|mock|api|web|pitch-capture LEVEL RUN_ID NEW_HTML|export-mock NEW_DIRECTORY|export-platform EVENTS NEW_DIRECTORY SDK_RUN_ID' >&2
    exit 2
    ;;
esac
