import json

from prefect.runtime import flow_run
from unitelabs.sdk import get_logger, workflow

from .phase_01_setup import phase_setup
from .phase_02_transfer import phase_transfer
from .phase_03_mix import phase_mix
from .phase_04_spin import phase_spin
from .phase_05_reader_access import phase_open_reader
from .phase_06_read import phase_read
from .phase_07_finish import phase_finish
from .workcell import BUCKET_1, BUCKET_2, LOADER


@workflow(name="Lights Out")
async def lights_out_flow() -> None:
    get_logger().info("Starting robotic mix, spin and absorbance read")
    run_id = flow_run.id
    if not run_id:
        msg = "The workcell requires an active workflow run"
        raise RuntimeError(msg)
    bench = await phase_setup(str(run_id))
    bench = await phase_transfer(bench, "P1", "IN_1", "BIOSHAKE")
    bench = await phase_mix(bench)
    bench = await phase_transfer(bench, "P1", "BIOSHAKE", LOADER)
    bench = await phase_transfer(bench, "P1", LOADER, BUCKET_1)
    bench = await phase_transfer(bench, "CW", "IN_2", LOADER)
    bench = await phase_transfer(bench, "CW", LOADER, BUCKET_2)
    bench = await phase_spin(bench)
    bench = await phase_transfer(bench, "CW", BUCKET_2, LOADER)
    bench = await phase_transfer(bench, "CW", LOADER, "OUT_2")
    bench = await phase_transfer(bench, "P1", BUCKET_1, LOADER)
    bench = await phase_open_reader(bench)
    bench = await phase_transfer(bench, "P1", LOADER, "READER")
    bench, readings = await phase_read(bench)
    bench = await phase_transfer(bench, "P1", "READER", "OUT_1")
    result = await phase_finish(bench, readings)
    get_logger().info("P1 is on OUT_1 and CW is on OUT_2. The operator may now collect them.")
    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))
