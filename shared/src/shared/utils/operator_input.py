"""Operator steps for workflows that pause for a person. Call them only in a phase, never in a step.

- `operator_confirm(message)`: the operator does an action and confirms it (one yes/no field, `confirmed`).
- `ask_operator(message, Form)`: the operator does an action and enters data in a form that you define.

Both log the message with the prefix `OPERATOR ACTION REQUIRED:` and pause the run. Resume a paused run with
`uv run scripts/run.py resume <run-id> [--data '{"field": value}']`, or in the platform UI.

Example (in a phase):

    from prefect.input import RunInput
    from shared.utils.operator_input import ask_operator

    class PlateLoaded(RunInput):
        barcode: str  # the field name that the protocol gives under "Operator inputs"

    answer = await ask_operator(
        "Put the plate on the BioShake, A1 at the back left. Enter its barcode.",
        PlateLoaded,
        description="Put the plate on the **BioShake**, well A1 at the back left. Then enter its barcode.",
    )
    plate = answer.barcode
"""

from prefect import pause_flow_run
from prefect.input import RunInput
from unitelabs.sdk import get_logger, operator_confirm
from unitelabs.sdk.automate.hitl import OperatorConfirmation

PREFIX = "OPERATOR ACTION REQUIRED:"


async def ask_operator[T: RunInput](
    message: str, form: type[T], timeout: int = 3600, description: str | None = None, **prefill: object
) -> T:
    """Log `message` for the operator, pause the run, and return the form that the operator filled in.

    `timeout` is in seconds. The run fails if nobody answers in that time.
    `description` (Markdown) is shown with the form in the platform. `prefill` gives default values for fields.
    Both use `RunInput.with_initial_data()`, which drops the `Field(...)` titles of the fields it pre-fills.
    """

    logger = get_logger()
    logger.info(f"{PREFIX} {message}")
    if description is not None or prefill:
        form = form.with_initial_data(description=description, **prefill)
    answer = await pause_flow_run(wait_for_input=form, timeout=timeout)
    logger.info(f"Operator answered: {message[:80]}")
    return answer


__all__ = ["PREFIX", "OperatorConfirmation", "ask_operator", "operator_confirm"]
