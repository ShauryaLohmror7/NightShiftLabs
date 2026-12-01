import json
from asyncio import CancelledError

from shared.devices import DEVICE_SETS, current_device_set
from unitelabs.sdk import get_logger, workflow

from .phase_01_mix import phase_mix
from .phase_02_load import phase_load
from .phase_03_read import phase_read
from .phase_04_return import phase_return
from .phase_05_analyze import phase_analyze


@workflow(name="Standard Curve")
async def standard_curve_flow() -> None:
    suffix = DEVICE_SETS[current_device_set()]
    shaker = f"BioShake 3000-T elm - {suffix}"
    reader = f"Infinite 200 Pro - {suffix}"
    get_logger().info("Starting standard curve acquisition")
    await phase_mix(shaker)
    barcode = await phase_load(shaker, reader)
    try:
        reads = await phase_read(reader, barcode)
    except (Exception, CancelledError):
        await phase_return(reader, barcode, check_idle=True)
        raise
    await phase_return(reader, barcode)
    result = await phase_analyze(barcode, reads)
    get_logger().info("RESULT " + json.dumps(result, allow_nan=False))
