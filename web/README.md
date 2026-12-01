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
