from typing import Annotated

from prefect.input import RunInput
from pydantic import StringConstraints
from shared.steps.bioshake import release_clamp
from shared.steps.robot import home_robot
from shared.steps.vspin import home_rotor, initialize_loader
from shared.utils.operator_input import ask_operator
from unitelabs.sdk import phase

from .workcell import Bench


class Setup(RunInput):
    barcode: Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


@phase(name="01: Confirm setup and home devices")
async def phase_setup(run_id: str) -> Bench:
    prompt = (
        "Verify P1 is on IN_1 and its balanced counterweight CW is on IN_2. "
        "Check OUT_1, OUT_2, the idle shaker, reader carrier, Access2 stage and both VSpin buckets are empty. "
        "Verify the arm is at SAFE_IN_1 with an empty gripper. Enter P1's barcode when the workcell is clear."
    )
    setup = await ask_operator(prompt, Setup, description=prompt)
    bench = Bench.from_setup(run_id, setup.barcode)
    confirmed = bench.record(
        "operator.setup.confirmed",
        "verify-inputs",
        {
            "barcode": setup.barcode,
            "placements": bench.locations,
            "resources": bench.resources,
        },
        plate="P1",
    )
    homed = await home_robot(bench.service_ids["robot"], bench.snapshot(confirmed["timestamp"]))
    bench.observe("home-arm", "robot", homed)
    await release_clamp(bench.service_ids["bioshake"])
    bench.observe("open-shaker", "bioshake", {"bioshake.clamp": "released"})
    await initialize_loader(bench.service_ids["vspin"])
    bench.observe("initialize-loader", "vspin", {"vspin.initialized": True, "vspin.loader": "idle"})
    await home_rotor(bench.service_ids["vspin"])
    bench.observe("home-rotor", "vspin", {"vspin.standstill": True, "vspin.homed": True})
    return bench
