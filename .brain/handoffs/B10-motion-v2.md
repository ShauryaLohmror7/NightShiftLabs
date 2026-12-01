# B10 Mission Control binding for B09 and B01

Import the existing createWorkcell, applyWorkcellEvent, applyWorkcellTransport, selectWorkcell, replayWorkcell and samplePosition functions from web/src/workcell. Their call signatures stay compatible with B10-workcell-selectors.md. Both frame selectors also return the following fields.

| Field | Binding |
| --- | --- |
| resources | Array of {key, value, status, evidence} for documented instrument fields. A missing row means unknown. Only status "observed" has a current value. |
| gripper | Same field shape for robot.gripper. Display its observed value literally. |
| activities | Concurrent fresh transfer reservations, each with startEventId, plateId, actionId, mover, from, to and atMs. Use an in-progress label. A reservation supplies no movement or gripper telemetry. |
| transfers | Cumulative changes between confirmed same-plate locations, each with plateId, from and to. Both endpoints have location, eventId, sequence, atMs and evidenceIds. Key arrows by plateId and to.eventId. Select or time-filter historical entries before drawing. |
| robot, plates | Existing observed markers. A08 robot.pose SAFE_<station> resolves to the station identifier for B09 stationAnchor. HOME can be shown as text without a coordinate. |

Use describeWorkcellEvent(event) for a timeline label. It returns a string describing the kind of evidence. A15 operator_barcode and reader_measurement are historical observations. A barcode, prompt, submitted response or measurement alone supplies no plate coordinates or ongoing operation. Render an empty activity list as no current evidence. Use the existing source and replay fields for provenance and the view clock for age and animation.

## Replay and freshness

B09's indexed playback can call selectWorkcell(stateAt(index), {nowMs: playheadMs, replay: true}). The live selector defaults replay to false. The plate's lastObserved.atMs is the confirmed placement time if A08 has a receipt. samples use the time when the viewer first had that evidence. Draw interpolation only while playing or viewing a fresh live observation.

A08 emits a complete nested payload.state on every projector event. A transfer reservation copies old readings into that projection. B10 applies only fields newly observed by that event. A partial recording beginning with a reservation can show its intended endpoints in the activity list. Its arrow needs a prior observed position for the same plate. A disconnect, uncertain transfer, missing position or expired observation breaks the visual transition. resources can include false as a measured value. Test status before displaying values. Concurrent flags such as bioshake.idle and hettich.standstill describe those properties literally. A command in progress, an assumed jaw width and an ongoing read require their own evidence.

The published A08 implementation and synthetic fixture are available at commit e247ec98b08a591206886d145dff8637124e3fca in nightshift/workcell/state.py and tests/a08/fixtures/uncertain-transfer.json. B10 verified the real fixture with its supplied initial inventory, followed by its reservation and uncertain outcome. A15's published nightshift/controller/queue.py maps operator_barcode and reader_measurement. A01 reports in coordination issue 1 that the offline export envelope is under review. B09/B14 own capture decoding. B10 consumes canonical events after decoding. B01 should rerun the selectors on the accepted exporter fixture when available.

## Structured instrument events from A01

A01 published the emitter at 654aeeb. The frame now also exposes operations, an array of fresh {deviceId, operation, actionId, startEventId, atMs} records for instrument.operation.started calls. Completed and interrupted calls leave this list. Label these as SDK operations in progress. This supports concurrent devices. A direct workcell.resources.observed event uses payload.resources. A plate.location.observed receipt confirms payload.to for its plate_id. plate.location.uncertain removes that plate's current marker. A start, a log message and a measurement supply no new plate location.


## Integration gate

At c863659 the A15 exporter writes a redacted timeline with gaps for excluded rows. Its observed_at field records collection time. A15 is preparing the canonical replay envelope. At that revision the controller log collector does not yet include A01's NIGHTSHIFT_EVENT records. B01/A15 must preserve their kind, timestamp, identity and public payload when publishing canonical events for B09. Passing a timeline through as an ordered list of ExecutionEvent would lose these distinctions. No accepted capture-to-view test has run.

Branch nightshift/B10 is based on 6df28cb. The five paths and exact verification commands are listed in .brain/status/B10.json. The linked Git index is outside the writable roots. B01 owns commit and integration of the scoped diff.

For the B01 observed-events follow-up, operationsByDevice is a Map keyed by the exact emitter device_id, with an array of fresh operations per device. selectInstrumentOperation(event) returns null for an unrelated event, otherwise the eventId, kind, deviceId, operation, actionId, atMs and measured durationSeconds if supplied. placementReceipts preserves the reported plateId, from, to, mover, deviceId, actionId and event evidence from plate.location.observed, even when playback starts at the receipt. The receipt timestamps the destination only. The transfers array needs two observed positions to animate a displacement. A receipt alone leaves the gripper and source time unknown.
