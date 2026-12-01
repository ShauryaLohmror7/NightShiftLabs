import asyncio
import json

from shared.library.science import kinetic_rates
from unitelabs.sdk import get_logger, workflow

from .phase_01_setup import phase_setup
from .phase_02_mix import phase_mix
from .phase_03_prewarm import phase_prewarm
from .phase_04_settle import phase_settle
from .phase_05_read import FIRST_PREP_S, INTERVAL_S, TOLERANCE_S, phase_read
from .phase_06_return import phase_return


@workflow(name="Kinetic Read")
async def kinetic_read_flow() -> None:
    log = get_logger()
    log.info("Starting the five-read kinetic assay")
    cell = await phase_setup()
    # Let the independent sibling reach its stable checkpoint, including clamp cleanup, on failure.
    parallel = await asyncio.gather(phase_mix(cell), phase_prewarm(cell.devices["hettich"]), return_exceptions=True)
    for outcome in parallel:
        if isinstance(outcome, BaseException):
            raise outcome
    (cell, mix), warm = parallel
    cell, settle = await phase_settle(cell, warm)
    reads = []
    first_at = None
    allowances = {"prep_s": float(FIRST_PREP_S), "dispatch_s": 0.0}
    for number in range(1, 6):
        cell, record, allowances, on_time = await phase_read(cell, number, first_at, allowances)
        if not on_time:
            await phase_return(cell)
            message = f"Read {number} missed its kinetic window. Both plates returned to output."
            raise RuntimeError(message)
        reads.append(record)
        first_at = reads[0]["at"]
    cell = await phase_return(cell)
    windows = [(i * INTERVAL_S - TOLERANCE_S, i * INTERVAL_S + TOLERANCE_S) for i in range(1, 5)]
    rates = kinetic_rates(reads, expected_count=5, start_windows_s=windows)
    result = {
        "protocol": "L6",
        "plate": cell.barcode,
        "prewarm": warm,
        "mix": mix,
        "settle_spin": settle,
        "reads": reads,
        **rates,
        "history": cell.history,
    }
    log.info("RESULT " + json.dumps(result, allow_nan=False))
