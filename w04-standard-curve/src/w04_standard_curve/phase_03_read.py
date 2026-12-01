import json
from asyncio import sleep
from time import monotonic

from shared.library.science import WELLS
from shared.steps.reader import read_absorbance_timed
from unitelabs.sdk import get_logger, phase


@phase(name="03: Acquire paired absorbance reads")
async def phase_read(reader: str, barcode: str) -> dict:
    logger = get_logger()
    reads = {}
    for label in ("A", "B"):
        if label == "B":
            started = monotonic()
            await sleep(120)
            logger.info("CURVE_WAIT " + json.dumps({"elapsed_s": monotonic() - started, "plate": barcode}))
        measurement = await read_absorbance_timed(reader, list(WELLS))
        reads[label] = measurement["readings"]
        logger.info("CURVE_READ " + json.dumps(
            {"read": label, "plate": barcode, "wavelength_nm": 492, **measurement}, allow_nan=False,
        ))
    return reads
