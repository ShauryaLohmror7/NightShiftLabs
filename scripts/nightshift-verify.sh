#!/bin/sh
# Use the event lock for Python, SDK, JSON Schema and pytest in every worktree.
set -eu
cd "$(git rev-parse --show-toplevel)"
mode=${1:-foundation}
case "$mode" in
  foundation|workflows|integration|submission) ;;
  *) echo "usage: $0 [foundation|workflows|integration|submission]" >&2; exit 2 ;;
esac
if [ "$mode" = workflows ] || [ "$mode" = submission ]; then
  for package in w[0-9][0-9]-*/; do
    if [ -d "${package}tests" ]; then
      uv run --directory "$package" --frozen --extra test python -m pytest -c ../pytest.ini -q tests
    fi
  done
  if [ "$mode" = workflows ]; then exit 0; fi
fi
uv run --frozen --project w01-hello-world --extra test python -m pytest -q tests nightshift w01-hello-world/tests
if [ "$mode" != foundation ]; then
  (cd web && npm run lint && npm run typecheck && npm run build)
fi
if [ "$mode" = submission ]; then
  uv run scripts/check.py
fi
