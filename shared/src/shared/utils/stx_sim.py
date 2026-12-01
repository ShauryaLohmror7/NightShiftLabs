"""
Keep the simulated Liconic STX in step with the plates that the robot arm moves.

The simulated STX knows its transfer station only through its own commands: `unload` puts a plate there and
`load` takes it away. It does not sense the arm placing a plate on the transfer station or picking one up. It
also starts with plates in only 3 slots (C1_L1, C1_L2, C3_L5), and `unload` of a slot it thinks is empty fails.

Call `sync_for()` in your helper right before each `unload` or `load` of the simulated STX. It moves the
simulation's plate tokens (between spare slots and the transfer station) so that the next command finds the
state it needs. Your workflow still tracks the real plates; the tokens carry no identity. On a real STX, do not
call it.

    from shared.utils.stx_sim import sync_for

    async def unload_slot(incubator, cassette, level, logger):
        await sync_for(incubator, "unload", (cassette, level), logger)
        await incubator.plate_storage_controller.unload(cassette=cassette, level=level)
"""

# Slots that hold tokens first, then the protocol slots, then the rest.
_TOKEN_SOURCES = (
    [(3, 5), (1, 2), (1, 1)]
    + [(1, k) for k in range(3, 23)]
    + [(c, k) for c in (2, 3, 4, 5) for k in range(1, 23) if (c, k) != (3, 5)]
)
# Spare slots for parked tokens: cassette 5 from the top, then cassette 4. The levels use cassette 1.
_SPARE_SLOTS = [(5, k) for k in range(22, 0, -1)] + [(4, k) for k in range(22, 0, -1)]


async def _present(psc, slot) -> bool:
    return await psc.check_plate_present(cassette=slot[0], level=slot[1]) is True


async def _slot_with_token(psc, exclude):
    for slot in _TOKEN_SOURCES:
        if slot != exclude and await _present(psc, slot):
            return slot
    msg = "STX simulation: no plate token left in any slot"
    raise RuntimeError(msg)


async def _empty_spare(psc, exclude):
    for slot in _SPARE_SLOTS:
        if slot != exclude and not await _present(psc, slot):
            return slot
    msg = "STX simulation: no empty spare slot"
    raise RuntimeError(msg)


async def sync_for(incubator, op: str, slot: tuple[int, int], logger=None) -> list[str]:
    """Prepare the simulated STX for `op` ("unload" or "load") on `slot` (cassette, level).

    unload needs a token in the slot and an empty transfer station. load needs a token on the transfer station
    and an empty slot. Returns the corrections it made, and logs them as a warning.
    """

    if op not in ("unload", "load"):
        msg = f"op must be 'unload' or 'load', not {op!r}"
        raise ValueError(msg)
    psc = incubator.plate_storage_controller
    fixed = []
    if op == "unload":
        if await psc.get_transfer_occupied():
            spare = await _empty_spare(psc, slot)
            await psc.pick_from_transfer()
            await psc.place(cassette=spare[0], level=spare[1])
            fixed.append(f"transfer station token parked in C{spare[0]}_L{spare[1]}")
        if not await _present(psc, slot):
            src = await _slot_with_token(psc, slot)
            await psc.unload(cassette=src[0], level=src[1])
            await psc.load(cassette=slot[0], level=slot[1])
            fixed.append(f"token moved from C{src[0]}_L{src[1]} to C{slot[0]}_L{slot[1]}")
    else:
        if await _present(psc, slot):
            spare = await _empty_spare(psc, slot)
            await psc.unload(cassette=slot[0], level=slot[1])
            await psc.load(cassette=spare[0], level=spare[1])
            fixed.append(f"token moved from C{slot[0]}_L{slot[1]} to C{spare[0]}_L{spare[1]}")
        if not await psc.get_transfer_occupied():
            src = await _slot_with_token(psc, slot)
            await psc.unload(cassette=src[0], level=src[1])
            fixed.append(f"token from C{src[0]}_L{src[1]} to the transfer station")
    if fixed and logger is not None:
        logger.warning("STX simulation state corrected: " + "; ".join(fixed))
    return fixed
