from shared.library.science import WELLS, validated_readings
from shared.steps.reader import extend_carrier, read_absorbance_timed, retract_carrier
from shared.steps.robot.routing import require
from unitelabs.sdk import phase

from .workcell import Bench


@phase(name="06: Read sample at 492 nm")
async def phase_read(bench: Bench) -> tuple[Bench, dict[str, float]]:
    require(bench.locations, "P1", "READER")
    require(bench.resources, "reader.carrier", "extended")
    reader = bench.service_ids["reader"]
    await retract_carrier(reader)
    bench.observe("retract-for-read", "reader", {"reader.carrier": "retracted"})
    measurement = await read_absorbance_timed(reader, list(WELLS))
    readings = validated_readings(measurement["readings"])
    bench.record(
        "device.read.completed",
        "read-sample",
        {
            "started_at": measurement["at"],
            "wavelength_nm": 492,
            "readings": readings,
        },
        role="reader",
        plate="P1",
    )
    await extend_carrier(reader)
    bench.observe("extend-for-unload", "reader", {"reader.carrier": "extended"})
    return bench, readings
