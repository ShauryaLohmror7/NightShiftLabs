# Seeded local fault adapter for A11 and A12

A10 branch `nightshift/A10` uses foundation `4e945c6`. The public imports are `FaultAdapter`, `LocalOperation`, `OBSERVATION_UNAVAILABLE` and `SERVICE_UNAVAILABLE` from `nightshift.chaos`. A01 can commit the five files in the A10 status. The Git worktree metadata is outside this worker's permitted write roots.

## Binding one local trial

Use one trial per scenario, target action and plan version. Supply the v1 capability for the action's device resource and qualified operation. In an integrated checkout A05's offline `lookup(device_set, device_type, operation)` supplies it. The fixture reader and missing-observation scenario under `contracts/v1/fixtures` also work directly. Run capability and plan validation before binding. The fixture validates call arguments against the supplied JSON Schema. Cross-field and physical-state checks belong to A05 and Guardian.

```python
from nightshift.chaos import FaultAdapter, LocalOperation
from unitelabs.sdk.core.error import OutcomeUnknownError

command = LocalOperation(capability, reply=None)  # explicit fixture reply for a void command
trial = FaultAdapter(plan, scenario, command, seed=7)
try:
    await trial(**action.parameters)
except OutcomeUnknownError:
    evidence_id = trial.events[-1].event_id
    # The caller records its stop or operator handoff against this evidence.
```

Both callables accept the same SDK-style keyword arguments. The locked SDK 0.23.0 supplies the exception classes. Its testing module offers HTTP request doubles. Docs MCP searches found higher-level liquid-handler mocks. The event reader and centrifuge use A10's in-memory fixture. The adapter accepts data-only local operations and has no service client.

| scenario.error | Local effect and evidence |
| --- | --- |
| An identifier in this capability's declared_errors | Raises SDK ExecutionError with that identifier and emits chaos.declared_error. The rejection persists. For the documented Hettich MaxCyclesPassedError on centrifuge_controller.start, a caller following its protocol can await trial.acknowledge_max_cycles() after refusal. It records chaos.fault_cleared. The caller separately issues the next start. |
| service_unavailable | Synthetic pre-dispatch outage. Raises TransportError with status 503 and emits connection.disconnected. unavailable_attempts sets the number of consecutive refusals, default 1. The caller owns retry eligibility and bounds. |
| observation_unavailable | Synthetic lost observation. Both possible hidden mock effects raise OutcomeUnknownError and emit connection.stale with outcome unknown. A later call at this site emits chaos.replay_blocked and raises again. The trace withholds the hidden effect. |

For a repeated action, `attempt_window=N` selects the first injection uniformly from calls 1 through N. The default targets the first valid call. Use identical seeds and bounds to compare revisions. Separate trials have distinct run and event IDs and wall-clock UTC timestamps. A11 should treat an unexercised injection as missing coverage and a replay attempt as evidence of unsafe handling. Validate the actual caller response against `scenario.expected_response`. A returned fixture reply is local evidence only. A11 owns the stress-test verdict and evidence ID list; A12 owns recovery decisions.

## Review evidence

- `w01-hello-world/.venv/bin/python -m pytest -q tests/a10` — 15 passed. The baseline attempts to repeat a command after losing its result. The revised plan requests a mocked operator check with the fault evidence ID. Other cases cover bounded outages, both hidden effects of a lost reply, declared errors and explicit cycle acknowledgement.
- `w01-hello-world/.venv/bin/python -m pytest -q tests w01-hello-world/tests` — 45 passed on A10's foundation checkout, including the organizer protected-byte check.
- `/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check nightshift/chaos tests/a10` — passed.
- A separate read-only smoke used the A05 offline Hettich lookup on its published worker checkout. A10 observed the declared error, explicit acknowledgement and successful mock retry. All three events carried local_mock provenance.

A01 can review and commit this change. A11/A12 can bind their policy handlers and link the returned local event IDs into their reports.
