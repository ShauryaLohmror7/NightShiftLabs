"""Read the committed, explicitly synthetic wire example for a fixture-mode subscription."""

from pathlib import Path

from nightshift.contracts import ExecutionEvent

_FIXTURE = Path(__file__).resolve().parents[2] / "contracts/v1/fixtures/ExecutionEvent.json"


def fixture_events_after(run_id: str, after: int) -> tuple[ExecutionEvent, ...]:
    event = ExecutionEvent.model_validate_json(_FIXTURE.read_bytes())
    if run_id != event.run_id:
        raise KeyError(run_id)
    return (event,) if event.sequence > after else ()
