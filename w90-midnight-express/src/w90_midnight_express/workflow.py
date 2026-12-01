import json
from time import monotonic

from unitelabs.sdk import get_logger, workflow

from .phase_01_setup import phase_setup
from .phase_02_mix import phase_mix
from .phase_03_read import phase_read
from .phase_04_sort import phase_attention, phase_sort


@workflow(name="Midnight Express")
async def midnight_express_flow() -> None:
    started = monotonic()
    log = get_logger()
    log.info("Starting Midnight Express autonomous reference-plate quality control")
    cell = await phase_setup()
    try:
        cell = await phase_mix(cell)
        cell, decision = await phase_read(cell)
        if decision["status"] != "classified":
            raise ValueError(f"Sorting withheld. {decision['reason']}")
        cell = await phase_sort(cell, decision)
    except Exception as error:
        reason = str(error) if isinstance(error, ValueError) and str(error).startswith("Sorting withheld.") else (
            f"Operation failed ({type(error).__name__}). An acknowledged complete sort is unavailable."
        )
        await phase_attention(reason)
        raise
    result = {
        "protocol": "Midnight Express", "plate": cell.barcode, "readings": decision["readings"],
        "mean_od": decision["mean_od"], "classification": decision["classification"], "final_station": cell.location,
        "history": cell.history, "elapsed_seconds": monotonic() - started,
    }
    log.info("RESULT " + json.dumps(result, allow_nan=False))
