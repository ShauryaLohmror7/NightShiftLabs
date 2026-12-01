# B09 workcell handoff to B01, B10 and B15

The /lab reference renders the six instrument and stand groups in the organizer's rail-facing order. Both views share nine nests and one rail. Only the bench Y and carriage coordinates in the register come from the physical layout. Shapes and drawing coordinates are illustrative.

## Binding the B10 observations

Viewer in web/app/lab/viewer.tsx accepts a static diagram and an optional observation with the original v1 source and an array of DrawingMarker. Both the SVG overlay and R3F canvas use the same markers. Each marker carries id, kind ("plate" or "robot") and a readonly [x, y, z] drawing position. A robot marker locates the observed station without inventing a joint pose.

B10's handoff is B10-workcell-selectors.md. Pass stationAnchor from web/app/lab/geometry.ts as the resolver to B10's samplePosition. It accepts a location string and returns null for an unrecognized station, an internal device position or a missing bench anchor. For a known nest, project(point) maps the 3D anchor into the 1080 × 330 fallback drawing.

The B10 module was present in its separate worker tree and absent from the B09 dispatch commit. B01 can bind /lab?run=… to the B10 selectors after integrating both workers. The run binding supplies observation to Viewer, labels connection state and playback provenance, and renders textual evidence including unplaced markers. Only pass sampled points for currently observed positions. Keep the stream subscription outside the canvas. The standalone route displays the station reference and states when positions are unavailable.

## Verification

Run the following from web/. These checks passed on nightshift/B09 based on d7f5332.

- `node --import tsx --test app/lab/geometry.test.tsx` passed 4 geometry and SVG checks against DEVICES.md.
- `node --import tsx --test src/client/*.test.ts` passed 20 client tests. The npm test wrapper could not open tsx's local IPC pipe in the worker.
- `npm exec --offline -- eslint app/lab` and `npm run typecheck` passed.
- `NEXT_TELEMETRY_DISABLED=1 npm run build` passed. `NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 node --test app/lab/render.test.mjs` passed both production-route request checks.
- Full `npm run lint` exited 1 in the base studio page at line 11. The PostCSS and Tailwind configs each emitted an existing warning.
- The worker rendered and inspected the 2D reference image locally. The browser suite could not launch Chromium due to macOS Mach-port permissions. The production server could not bind loopback in this sandbox. Interactive behavior and FPS require verification.

On a browser-capable machine, start the production build with `npm run start -- --port 3109` and run `node --test app/lab/viewer.browser.mjs` from a second shell. It exercises mobile reduced motion, unavailable WebGL, idle rendering, orbit frame intervals and context loss. The test uses an explicit p95 budget of 33.3 ms plus 1 ms timing tolerance at 1920 × 1080. Record the observed intervals on the target machine.

The changed paths are web/app/lab, this handoff and .brain/status/B09.json. The linked Git index and refs are outside the worker's writable roots. B01 owns commit and integration after review.
