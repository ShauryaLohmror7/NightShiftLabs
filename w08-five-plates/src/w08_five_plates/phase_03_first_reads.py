from prefect import flow

from .acquisition import first_read
from .cell import Cell
from .centrifuges import during_settle, load_position, quick_spin


@flow(retries=0, name="03: Read the first pair and settle the next pair")
async def phase_first_reads(cell: Cell) -> Cell:
    await first_read(cell, "P1", 1)
    await load_position(cell, "P3", 1)
    await first_read(cell, "P2", 2)
    await load_position(cell, "P4", 2)
    async with during_settle(cell, ("P3", "P4")):
        await quick_spin(cell, ("P1", "P2"))
    return cell
