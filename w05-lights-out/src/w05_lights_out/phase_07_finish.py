from shared.library.science import plate_mean
from shared.steps.reader import retract_carrier
from shared.steps.robot.routing import EMPTY
from unitelabs.sdk import phase

from .workcell import Bench


@phase(name="07: Close empty reader and release outputs")
async def phase_finish(bench: Bench, readings: dict[str, float]) -> dict:
    if bench.locations != {"P1": "OUT_1", "CW": "OUT_2"} or "READER" not in bench.resources[EMPTY]:
        msg = "Both output placements and an empty reader must be confirmed before handover"
        raise ValueError(msg)
    await retract_carrier(bench.service_ids["reader"])
    bench.observe("close-empty-reader", "reader", {"reader.carrier": "retracted"})
    return {
        "protocol": "L4",
        "plate": bench.barcode,
        "history": bench.history,
        "readings": readings,
        "mean": plate_mean(readings),
    }
