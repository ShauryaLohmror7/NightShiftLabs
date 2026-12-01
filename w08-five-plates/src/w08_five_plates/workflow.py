"""Entrypoint imported by the deployment validator before the workflow dependencies are loaded."""

from prefect import flow


@flow(name="Workflow: Five plates", retries=0)
async def five_plates_flow() -> None:
    from w08_five_plates.protocol import run_five_plates

    # Execute the SDK wrapper inside this flow to preserve its stop gate and runtime context.
    await run_five_plates.fn()
