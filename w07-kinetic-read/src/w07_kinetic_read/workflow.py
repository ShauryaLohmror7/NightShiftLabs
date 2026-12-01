import asyncio
import json
from datetime import datetime
from tempfile import TemporaryDirectory

from shared.library.science import kinetic_rates
from unitelabs.sdk import get_logger, workflow

from .phase_01_setup import phase_setup
from .phase_02_mix import phase_mix
from .phase_03_prewarm import phase_prewarm
from .phase_04_settle import phase_settle
from .phase_05_read import FIRST_PREP_S, INTERVAL_S, TOLERANCE_S, phase_read
from .phase_06_return import phase_return
from .shake_admission import close_gate


@workflow(name="Kinetic Read")
async def kinetic_read_flow() -> None:
    log = get_logger()
    log.info("Starting the five-read kinetic assay")
    cell = await phase_setup()
    # Let the independent sibling reach its stable checkpoint, including clamp cleanup, on failure.
    with TemporaryDirectory(prefix="kinetic-shake-") as directory:

        async def mix_and_close():
            try:
                return await phase_mix(cell, directory)
            finally:
                # Also wake the sibling on transfer, clamp or native phase setup failure.
                close_gate(directory)

        async with asyncio.timeout(420):
            parallel = await asyncio.gather(
                mix_and_close(), phase_prewarm(cell.devices["hettich"], directory), return_exceptions=True
            )
    for outcome in parallel:
        if isinstance(outcome, BaseException):
            raise outcome
    (cell, mix), warm = parallel
    start, end = (datetime.fromisoformat(mix[key]) for key in ("started_at", "ended_at"))
    heat_start = datetime.fromisoformat(warm["started_at"])
    if not (
        start <= heat_start < min(end, datetime.fromisoformat(warm["reached_at"]))
        and any(start <= datetime.fromisoformat(s["at"]) < end for s in warm["temperatures"])
    ):
        message = "Hettich update and temperature observation did not occur during the timed shake"
        raise RuntimeError(message)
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
