from shared.library.science import kinetic_rates
from prefect import flow

from .acquisition import acquire_and_store
from .cell import STAGE, Cell


@flow(retries=0, name="05: Second reads, rates and final slot returns")
async def phase_second_reads(cell: Cell, pair: tuple[str, str]) -> Cell:
    if "CW" in pair:
        await cell.move("CW", STAGE, "vspin")
        await cell.move("CW", "IN_1")
    for plate in pair:
        if plate != "CW":
            await cell.move(plate, STAGE, "vspin")
            await cell.carrier(True)
            await cell.move(plate, "READER")
            row = cell.plates[plate]
            # Leave one second for differences between UTC and elapsed time near the 9-minute boundary.
            await acquire_and_store(cell, plate, "read_2", row["read_1"]["at"], 540, 660, target_s=541)
            row.update(kinetic_rates([row["read_1"], row["read_2"]], expected_count=2, start_windows_s=[(540, 660)]))
    return cell
