import json

from shared.devices import DEVICE_SETS, current_device_set
from unitelabs.sdk import get_logger, workflow

from .phase_01_mix import phase_mix
from .phase_02_read import phase_read
from .phase_03_return import phase_return


@workflow(name="Wash Check")
async def wash_check_flow() -> None:
    suffix = DEVICE_SETS[current_device_set()]
    reader = f"Infinite 200 Pro - {suffix}"
    get_logger().info("Starting washed plate check")
    await phase_mix(f"BioShake 3000-T elm - {suffix}")
    barcode, readings = await phase_read(reader)
    result = await phase_return(reader, barcode, readings)
    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))
