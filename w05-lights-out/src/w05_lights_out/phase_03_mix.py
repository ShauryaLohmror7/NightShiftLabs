from shared.steps.bioshake import release_clamp, secure_clamp, shake_plate
from shared.steps.robot.routing import require
from unitelabs.sdk import phase

from .workcell import Bench


@phase(name="03: Mix sample plate")
async def phase_mix(bench: Bench) -> Bench:
    require(bench.locations, "P1", "BIOSHAKE")
    shaker = bench.service_ids["bioshake"]
    await secure_clamp(shaker)
    try:
        bench.observe("secure-sample", "bioshake", {"bioshake.clamp": "secured"})
        timing = await shake_plate(shaker, speed_rpm=500, duration_s=60, acceleration_s=5)
        bench.record(
            "device.shake.completed",
            "mix-sample",
            {**timing, "duration_s": 60, "acceleration_s": 5},
            role="bioshake",
            plate="P1",
            at=timing["ended_at"],
        )
    finally:
        await release_clamp(shaker)
        bench.observe("release-sample", "bioshake", {"bioshake.clamp": "released"})
    return bench
