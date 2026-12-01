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

## Optional authenticated controller host

The inspection app defaults to loopback FastAPI. It strips cookies, authorization headers and browser-supplied identity headers from both ordinary API requests and EventSource connections.

On the designated A15 host, the existing HTTPS ingress can serve the Next frontend and the controller's existing sign-in and session-renewal endpoints on **one browser origin**. Supply these server environment settings to Next before starting it.

| Setting | Value |
|---|---|
| `NIGHTSHIFT_API_ORIGIN` | Fixed loopback origin of the session-verifying ASGI application, for example `http://127.0.0.1:8100`. |
| `NIGHTSHIFT_CONTROLLER_WEB_ORIGIN` | Exact public HTTPS origin of that ingress, including any nondefault port. |
| `NIGHTSHIFT_CONTROLLER_SESSION_COOKIE` | Name of the existing controller session cookie, for example `__Host-nightshift_session`. |

Configure the ingress to preserve the canonical public Host, Origin and Sec-Fetch-Site on requests to Next, send the host's login/renewal routes to its authentication application, and disable buffering for `/api/runs/*/events`. Keep Next and ASGI bound to loopback. Assign the signed or opaque session cookie on the public host with HttpOnly, Secure, SameSite and a Path covering `/api`. A `__Host-` cookie uses Path=/ and no Domain attribute. The host's authentication routes own cookie issuance and renewal.

The proxy forwards only the named cookie, the API's request headers, and SSE resume cursors to the fixed loopback origin. It checks the public Host and browser origin, requires an exact Origin on writes, and maps the accepted Origin to the loopback API origin. The ASGI session middleware validates session expiry and operator authorization and supplies the trusted request state to the A15 host adapter. Platform credentials stay on that host. See [the backend controller binding](../nightshift/api/README.md).

## Workcell motion

Open [the Level 7 workcell](http://127.0.0.1:3100/lab?level=7&capture=5f456f1c-a68b-4b1b-8200-8b6e7f185e9d) and choose **Replay transfer**. The orange overlay reconstructs the documented waypoint order between the SDK start, reported plate placement and SDK completion. Access to a Hettich rotor position uses its door nest only when the matching assigned centrifuge reports that position exposed. Opening **PF400 teach points** shows the actual programmed coordinates and capture time of the inventory. The model's station shapes and intermediate motion are schematic.

**Replay measured joints** appears when A15 has published observations of the six native axes for that particular controller reservation and platform run. Each sample has an observer receipt time. The measured rail display expires after three seconds without an updated reading. The designated controller host can serve its current observations directly. The optional GitHub feed on the inspection laptop is delayed by publication and polling. It can replay the samples at their original observer times.

[UniteLabs PF400 connector guide](https://docs.unitelabs.io/devices/brooks-preciseflex-400/) · [Assigned workcell geometry](../DEVICES.md#the-workcell)
