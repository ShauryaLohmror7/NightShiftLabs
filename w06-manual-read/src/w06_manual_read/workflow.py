import json

from shared.devices import DEVICE_SETS, current_device_set
from unitelabs.sdk import get_logger, workflow

from .phase_01_request import phase_request
from .phase_02_read import phase_read
from .phase_03_cleanup import phase_cleanup


@workflow(name="Manual Read")
async def manual_read_flow() -> None:
    logger = get_logger()
    logger.info("Starting manual plate read")
    result = await phase_request()
    if "stopped" not in result:
        reader = f"Infinite 200 Pro - {DEVICE_SETS[current_device_set()]}"
        result = await phase_read(reader, result)
        result = await phase_cleanup(reader, result)
    logger.info("RESULT " + json.dumps(result, allow_nan=False))
