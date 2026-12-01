# B10 workcell handoff to B09, A08 and B01

Import the selectors from `web/src/workcell/index.ts`. B09 owns `web/app/lab`, its schematic anchors and the render loop. The same selectors serve both the canvas and the accessible fallback.

## Live and replay bindings

Initialize once per selected run with `createWorkcell(runId, source, options)`, taking the original source from the run receipt. B01's stream callbacks can feed the view directly.

```ts
const unsubscribe = api.events(
  runId,
  0,
  event => setState(state => applyWorkcellEvent(state, event)),
  status => setState(state => applyWorkcellTransport(state, status)),
)
```

Dispose the subscription and reset the reducer when switching runs. Pass the current epoch time to `selectWorkcell(state, { nowMs })` on observations and clock ticks so positions can expire during silence. The default observation age limit is 45 seconds. Set `options.staleAfterMs` when a different observation interval is agreed. A fresh socket or heartbeat alone cannot restore stale markers.

For a recording validated by B01's `readRecording`, call `replayWorkcell(recording, runId, source, throughSequence, playheadEpochMs, options)`. This supports partial recordings and backward seeks. The returned `replay` flag identifies playback while `source` retains the recording's original provenance.

## Positions and animation

Each frame carries `connection`, `snapshot`, `robot`, and `plates` with opaque plate IDs. A marker's `location` holds the current observed location or null. Use `status` for pending, unknown, stale and observed labels. `lastObserved` holds the historical location with event ID, evidence IDs, sequence and observation time. Resolve the exact station or internal position name in B09 geometry. Preserve unfamiliar location names in the text view.

For each animation frame call `samplePosition(marker, resolve, nowMs, { reducedMotion })`. B09's `resolve(location)` returns a schematic `[x, y, z]` or null. Use the same epoch clock as the selector. The 300 ms easing is a display duration. The observed location and evidence update at arrival. Missing anchors, invalid evidence and interrupted observation streams generate no invented route. Predictions for a separate plan display come from `selectPredictedEffects(plan)` and retain the plan version and action ID.

## Producer and integration dependencies

- B03's `observed_state_event` emits `lab_state.observed` with a full v1 LabState, matching source and timestamp, and evidence IDs. B10 uses `plate_locations` directly. A null or omitted location clears the current marker.
- Local fixtures use `resource_states["robot.location"]`. A08 should identify the resource key containing an observed robot station. Pass that key as `options.robotLocationKey` for platform input. Until configured, the platform robot stays unknown while observed plate positions can still render.
- B01 can review and commit the five files in B10's status. The worker's linked Git index and refs are outside its writable roots. Include `src/workcell/*.test.ts` in the web test gate when integrating. The base's npm test script collects client tests only.
- B06 owns the full-web lint failure at `web/app/studio/page.tsx:11` on this base. Both anonymous default-export warnings are in B05's configuration files. B10's scoped lint passes.
