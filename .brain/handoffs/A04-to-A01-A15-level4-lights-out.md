# Level 4 Lights Out

Ready for A01 review on `nightshift/A04`, based on `95e0855`. Changes are confined to `w05-lights-out/` and this handoff. The package has its own verified `uv.lock`, display name `Level 4`, console script `workflow`, and SDK entrypoint `workflow.py:lights_out_flow`.

The setup phase asks for the protocol's single `barcode` field. Submitting the form confirms that P1 and its balanced CW occupy the specified input nests, the destinations are empty, and the arm and shaker are clear. The run resolves the assigned connector service IDs and homes the PF400 and VSpin. P1 uses bucket 1 and CW uses bucket 2. A07 controls the clamp, Access2 loader, rotor and carrier. A08 validates each route, checks both taught paths on the assigned arm and returns a placement receipt after retreat. The chosen arm profile is 5, grip speed is 50%, shaker acceleration is 5 s, and VSpin acceleration and deceleration are 1.0.

The workflow records six PF400 transfers and four Access2 moves. It releases the shaker clamp on a failed shake, checks both bucket occupants and confirmed balance before spin, and keeps the reader retracted during the read. A failed transfer stops the run and marks its plate location unknown. After parking P1 at OUT_1 and CW at OUT_2, it retracts the empty carrier. The final RESULT uses the entered barcode, ten acknowledged transfers, 96 returned measurements indexed by the reader's well IDs and their unrounded mean. The operator can collect both plates after handover.

## A15 capture

Parse each `NIGHTSHIFT_EVENT ` suffix as JSON. Each raw record contains a stable `event_id`, `kind`, `action_id`, UTC `timestamp`, `payload`, and an assigned connector service ID or plate ID. A15 supplies the global sequence. Preserve or map raw event IDs when linking `payload.start_event_id` to a reservation.

- `operator.setup.confirmed` contains the confirmed placements, balance pair, barcode and initial clearances.
- `workcell.resources.observed` carries returned device state transitions. The shake, spin and read completion records carry the observed command timing or read payload.
- `workcell.transfer.started` identifies the reservation. `workcell.transfer.completed` carries `plate`, `from`, `to`, `mover`, `start_event_id` and `receipt` inside the payload. Receipt `at` is the PF400 placement time or the observed Access2 command return. The event timestamp is recorded after the whole route returns and its receipt is checked.
- `workcell.transfer.uncertain` carries the same reservation link and the observed exception type. It produces no history entry. After an uncertain placement, reconcile the physical state before starting another run.

## Verification from the A04 root

| Command | Outcome |
| --- | --- |
| `UV_CACHE_DIR=/private/tmp/nightshift-a04-uv uv lock --offline --check --directory w05-lights-out` | Lock current, 143 packages resolved |
| `UV_CACHE_DIR=/private/tmp/nightshift-a04-uv uv sync --offline --frozen --extra test --directory w05-lights-out` | Installed the workflow and its dependencies from the local cache |
| `UV_CACHE_DIR=/private/tmp/nightshift-a04-uv uv run --offline --frozen --extra test --directory w05-lights-out python -m pytest -c ../pytest.ini -q --color=no tests` | 10 passed |
| `w05-lights-out/.venv/bin/python -m pytest -q --color=no w05-lights-out/tests tests/a07 tests/a08 tests/foundation/test_event_rules.py` | 185 passed |
| `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache w05-lights-out/src w05-lights-out/tests` | Passed |
| `git diff --exit-code event-v1 -- scripts/deploy.py shared/src/shared/devices.py AGENTS.md` | Exit 0 |

The organizer's local `check_protected()` and `check_workflows()` also passed. The endpoint suite exercises the installed SDK workflow, phase and step wrappers with offline operator and device endpoints. Tests check all six taught paths, clamp and carrier sequencing, bucket order, exact spin and read parameters, and the result against varied readings returned in reversed well order. Fault cases cover lost retreat/load/unload acknowledgments, a mismatched receipt, wrong bucket identity, unconfirmed balance, failed shake and incomplete measurements.

This worker cannot bind a local listening socket. The Prefect server-backed run remains unverified. A01 can exercise it with local endpoints on a loopback-enabled host using `LIGHTS_OUT_TEST_ENGINE=prefect w05-lights-out/.venv/bin/python -m pytest -q w05-lights-out/tests -k test_level4_endpoint`. A01 owns the scoped commit and workspace registration. Platform execution and evidence capture belong to A15.
