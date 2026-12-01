# NIGHTSHIFT local workspace

Use Node 22.13 or later and the organizer’s locked Python environment. From the repository root, start the loopback API in one terminal.

```sh
uv run --frozen --project w01-hello-world --extra test python -m uvicorn nightshift.api.app:app --host 127.0.0.1 --port 8100 --reload --reload-dir nightshift
```

Start the frontend in another terminal.

```sh
cd web
npm ci
npm run dev -- --port 3100
```

Open http://127.0.0.1:3100 in a browser. The API reference is at http://127.0.0.1:8100/api/docs. The browser sends same-origin requests to /api. The default backend listens on 127.0.0.1:8100 and stores its local database under the ignored instance directory. NIGHTSHIFT_API_ORIGIN can select another loopback HTTP origin. The browser needs no event credentials.

The evidence desk reads the eleven published contract specimens from the backend. It also opens redacted JSON arrays or JSONL recordings in the browser, checks each event against A01’s schema, and preserves sequence and original source. Experiment creation and run views use the v1 HTTP API. A missing runtime service produces a visible error. A15 owns platform access.

Verify the published contract and the build from the repository root.

```sh
python3 web/scripts/generate_contracts.py --check
scripts/nightshift-verify.sh integration
uv run --frozen --project w01-hello-world --extra test python -m pytest -q nightshift/api/tests nightshift/storage/tests nightshift/events/tests
npm --prefix web test
```

## Published controller evidence

From the repository root, start the optional read-only feed in a third terminal to keep the benchmark, smoke receipts, and recorded platform runs current during development.

```sh
uv run --frozen --project w01-hello-world --extra test python scripts/nightshift-evidence-feed.py --interval 45
```

The feed uses the existing GitHub CLI login for this repository. It follows `origin/codex/a01-foundation`, validates team-pipette / sim-1 records and publishes an atomic snapshot under the ignored `instance/published-evidence/` directory. Per-level development status, reviewed plans, operator-input receipts, independent verification, source manifests and directly referenced JSON evidence objects travel with the platform recordings. The app keeps serving the last accepted snapshot through a network failure. Without a snapshot it serves the evidence present in the checkout.

Check [feed status](http://127.0.0.1:8100/api/platform/feed) for the last poll, source commit, and record count. Use `--once` for one refresh. The backend and frontend start independently of the feed.
