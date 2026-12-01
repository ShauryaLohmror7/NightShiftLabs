from prefect import flow

from .acquisition import second_read
from .cell import STAGE, Cell
from .centrifuges import quick_spin


@flow(retries=0, name="05: Complete the final sample and restore the counterweight")
async def phase_second_reads(cell: Cell) -> Cell:
    await quick_spin(cell, ("P5", "CW"))
    await cell.move("CW", STAGE, "vspin")
    await cell.move("CW", "IN_1")
    await second_read(cell, "P5")
    return cell
