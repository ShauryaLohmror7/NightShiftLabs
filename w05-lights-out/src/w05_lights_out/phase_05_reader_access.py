from shared.steps.reader import extend_carrier
from shared.steps.robot.routing import EMPTY
from unitelabs.sdk import phase

from .workcell import Bench


@phase(name="05: Open empty reader for loading")
async def phase_open_reader(bench: Bench) -> Bench:
    if "READER" not in bench.resources[EMPTY]:
        msg = "The reader must be empty before loading"
        raise ValueError(msg)
    await extend_carrier(bench.service_ids["reader"])
    bench.observe("extend-for-load", "reader", {"reader.carrier": "extended"})
    return bench
