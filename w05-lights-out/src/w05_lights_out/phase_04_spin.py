from shared.steps.robot.routing import require
from shared.steps.vspin import spin_plates
from unitelabs.sdk import phase

from .workcell import BUCKET_1, BUCKET_2, Bench


@phase(name="04: Spin balanced plates")
async def phase_spin(bench: Bench) -> Bench:
    occupancy = {place: plate for plate, place in bench.locations.items()}
    require(occupancy, BUCKET_1, "P1")
    require(occupancy, BUCKET_2, "CW")
    require(bench.resources, "vspin.homed", True)
    require(bench.resources, "vspin.standstill", True)
    pair = [occupancy[BUCKET_1], occupancy[BUCKET_2]]
    timing = await spin_plates(
        bench.service_ids["vspin"],
        bucket_1=pair[0],
        bucket_2=pair[1],
        balanced=pair in bench.resources["balanced_pairs"],
        speed_rpm=1500,
        duration_s=60,
        acceleration=1.0,
        deceleration=1.0,
    )
    bench.record(
        "device.spin.completed",
        "spin-balanced-pair",
        {
            **timing,
            "bucket_1": pair[0],
            "bucket_2": pair[1],
            "acceleration": 1.0,
            "deceleration": 1.0,
        },
        role="vspin",
        plate="P1",
        at=timing["ended_at"],
    )
    return bench
