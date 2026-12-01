#!/bin/sh
# Use the event lock for Python, SDK, JSON Schema and pytest in every worktree.
set -eu
cd "$(git rev-parse --show-toplevel)"
mode=${1:-foundation}
case "$mode" in
  foundation|integration|submission) ;;
  *) echo "usage: $0 [foundation|integration|submission]" >&2; exit 2 ;;
esac
uv run --frozen --project w01-hello-world --extra test python -m pytest --import-mode=importlib -q tests w01-hello-world/tests
if [ "$mode" != foundation ]; then
  (cd web && npm run lint && npm run typecheck && npm run build)
fi
if [ "$mode" = submission ]; then
  uv run scripts/check.py
fi
