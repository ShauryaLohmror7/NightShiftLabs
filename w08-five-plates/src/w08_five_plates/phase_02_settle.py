from prefect import flow

from .cell import Cell
from .centrifuges import load_position, settle_loaded


@flow(retries=0, name="02: Settle a balanced pair")
async def phase_settle(cell: Cell, pair: tuple[str, str]) -> Cell:
    for position, plate in enumerate(pair, 1):
        await load_position(cell, plate, position)
    await cell.warm()
    await settle_loaded(cell, pair)
    return cell
