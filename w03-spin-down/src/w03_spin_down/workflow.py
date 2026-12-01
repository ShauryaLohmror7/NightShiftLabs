import json

from shared.devices import DEVICE_SETS, current_device_set
from unitelabs.sdk import get_logger, workflow
from unitelabs.sdk.automate.gate import RunStoppedError

from .phase_01_mix import phase_mix
from .phase_02_balance import phase_balance
from .phase_03_spin import phase_spin
from .phase_04_read import phase_read
from .phase_05_safe_stop import phase_safe_stop


@workflow(name="Spin down")
async def spin_down_flow() -> None:
    suffix = DEVICE_SETS[current_device_set()]
    shaker = f"BioShake 3000-T elm - {suffix}"
    hettich = f"SBS 300 Robotic - {suffix}"
    reader = f"Infinite 200 Pro - {suffix}"
    logger = get_logger()
    logger.info("Starting developed plate spin-down")
    try:
        await phase_mix(shaker)
        barcode, weighings, balanced = await phase_balance(shaker)
        spin, readings, mean = None, {}, None
        if balanced:
            spin = await phase_spin(hettich, barcode)
            readings, mean = await phase_read(reader, barcode)
    except RunStoppedError:
        raise
    except Exception:
        logger.exception("Spin-down interrupted. Operator reconciliation required before further motion.")
        await phase_safe_stop(shaker, hettich, reader)
        raise
    result = {
        "protocol": "L2",
        "plate": barcode,
        "weighings": weighings,
        "spin": spin,
        "wavelength_nm": 492,
        "readings": readings,
        "mean": mean,
    }
    logger.info("RESULT " + json.dumps(result, allow_nan=False))
