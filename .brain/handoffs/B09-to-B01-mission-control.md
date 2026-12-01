# B09 Mission Control handoff

The scoped diff is ready on `nightshift/B09` at base `6df28cb`. B09 changed `web/app/lab/`, its own status JSON and this handoff. The linked Git index and refs live outside the worker’s writable roots. B01 owns commit and integration.

## Entry points

- `/lab` opens a client-only R3F view on supported clients. The server delivers the six labelled station groups and nine-nest register. Reduced motion, initialization failure and context loss restore the SVG. Select a station in the drawing or with the keyboard-accessible selector.
- `/lab?experiment=<id>&level=N` identifies the selected experiment when it has no run. The local SDK rehearsal opens explicitly from the bare reference view. Its original 11-event trace belongs to B01/B14 at `web/public/replays/local-sdk-transfer.json`. Include that dependency when integrating.
- `/lab?run=<id>` reads the run receipt and B01 SSE stream. `/lab?capture=<platform-id>&level=N` loads B14’s same-origin capture API. Playback supports JSON/JSONL event files, recorded speed, play/pause and seeking. It preserves sparse sequence numbers, original timestamps and original source. Redaction gaps break observation continuity. A native controller timeline can play with absent run/version metadata and unavailable pose.
- B10’s extended selectors supply the observed carriage, gripper, placements, concurrent reservations and SDK operations. The reducer stays in `web/src/workcell`. Joint shapes are schematic and the register’s bench and rail coordinates come from DEVICES.md. Unknown positions have no geometric marker. Endpoint arrows require two confirmed positions.

## Local verification

Run these commands from `web/`.

| Command | Outcome |
| --- | --- |
| `npm run lint` | Passed |
| `npm run typecheck` | Passed |
| `node --import tsx --test app/lab/geometry.test.tsx app/lab/monitor.test.mjs app/lab/recording.test.ts src/client/*.test.ts src/workcell/*.test.ts` | 48 passed on the dispatch base |
| `NEXT_TELEMETRY_DISABLED=1 npm run build` | Passed |
| `NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 node --test app/lab/render.test.mjs` | 5 production route checks passed |
| `./node_modules/.bin/tsc --noEmit` and `node --import tsx --test app/lab/geometry.test.tsx app/lab/monitor.test.mjs app/lab/recording.test.ts src/workcell/*.test.ts` | Typecheck and 37 tests passed in an isolated copy with B10’s extended selectors and the B01/B14 recording |

The integrated replay test scrubs the recorded offline SDK trace to its final event and verifies the reader placement, reader carriage station for the PF400, and empty gripper. The SVG was rasterized and visually inspected. These are local results. No device or platform run was started.

## Pending browser verification

On a browser-capable machine, start the production build with `npm run start -- --port 3109` and run `node --test app/lab/viewer.browser.mjs` from a second shell. The worker's loopback bind returned EPERM and Chromium's macOS Mach-port registration was denied before all four browser tests. Projector FPS and interactive WebGL recovery remain unmeasured. B01 or B15 should record the actual orbit p95 interval and idle rendering result. B01 should also exercise the capture link with the first sanitized platform export.

B01 ran the integrated Chromium tests on the production build. All four passed, including projector orbit p95 17.3 ms over 75 frame intervals, reduced-motion mobile, WebGL failure and keyboard replay scrubbing. The committed local SDK recording captures 11 original events from the offline A08 robot-step test. The test transport waits 0.18 seconds before each in-memory command acknowledgement. Source remains local_mock.
