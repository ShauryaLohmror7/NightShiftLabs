from unittest.mock import AsyncMock

import pytest

from shared.steps import stx


class Storage:
    """Model the unsensed arm and token occupancy used by the organizer's sync_for()."""

    def __init__(self):
        self.ready = False
        self.occupied = {(3, 5)}
        self.transfer = self.handler = False

    async def initialize(self):
        self.ready = True

    async def get_transfer_occupied(self):
        if not self.ready:
            message = "Initialize first"
            raise RuntimeError(message)
        return self.transfer

    async def check_plate_present(self, *, cassette, level):
        return (cassette, level) in self.occupied

    async def unload(self, *, cassette, level):
        assert self.ready and not self.transfer and (cassette, level) in self.occupied
        self.occupied.remove((cassette, level))
        self.transfer = True

    async def load(self, *, cassette, level):
        assert self.ready and self.transfer and (cassette, level) not in self.occupied
        self.transfer = False
        self.occupied.add((cassette, level))

    async def pick_from_transfer(self):
        assert self.transfer and not self.handler
        self.transfer, self.handler = False, True

    async def place(self, *, cassette, level):
        assert self.handler and (cassette, level) not in self.occupied
        self.occupied.add((cassette, level))
        self.handler = False


async def test_stx_real_token_synchronization_and_initialization(bench, caplog):
    service, device = bench.service(stx), bench.id(stx)
    storage = Storage()
    service.initialization_controller = service.plate_storage_controller = storage
    service.carbon_dioxide_controller = AsyncMock()
    with pytest.raises(RuntimeError, match="Initialize first"):
        await stx.unload_slot.fn(device, 2, 6)
    await stx.initialize_incubator.fn(device)
    await stx.set_co2.fn(device, 5.0)
    service.carbon_dioxide_controller.update.assert_awaited_once_with(target=5.0)
    # Choose an initially empty slot with a token elsewhere. Exercise the official correction.
    await stx.unload_slot.fn(device, 2, 6)
    assert storage.transfer and not storage.occupied
    # Arm picked up the previous plate. The simulator still holds its token.
    await stx.unload_slot.fn(device, 2, 7)
    assert storage.transfer and not storage.occupied
    await stx.load_slot.fn(device, 2, 7)
    assert storage.occupied == {(2, 7)} and not storage.transfer
    # Arm put a plate down. The simulator still thinks the transfer station is empty.
    await stx.load_slot.fn(device, 2, 8)
    assert storage.occupied == {(2, 8)} and not storage.transfer
    assert "STX simulation state corrected" in caplog.text
