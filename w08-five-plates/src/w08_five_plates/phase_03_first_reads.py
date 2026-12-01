from prefect import flow

from .acquisition import acquire_and_store
from .cell import STAGE, Cell


@flow(retries=0, name="03: First reads and incubator return")
async def phase_first_reads(cell: Cell, pair: tuple[str, str]) -> Cell:
    for position, plate in enumerate(pair, 1):
        await cell.door(position)
        if plate == "CW":
            await cell.move(plate, STAGE)
            await cell.door(None)
            await cell.move(plate, f"VSPIN_BUCKET_{position}", "vspin")
        else:
            await cell.carrier(True)
            await cell.move(plate, "READER")
            await cell.door(None)
            await acquire_and_store(cell, plate, "read_1", cell.plates[plate]["settle_spin"]["ended_at"], 0, 300)
    return cell
