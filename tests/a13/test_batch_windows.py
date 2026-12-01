"""Resource scheduling fixtures using the published relative windows and paired rotors."""

from decimal import Decimal

from .test_scheduler import SPIN, act, plan, state, times, win
from nightshift.scheduling import makespans, schedule


def test_five_plate_paired_spins_and_per_plate_deadlines():
    # The plan fixes the laboratory operations. The scheduler chooses their timing.
    batches = [("P1", "P2"), ("P3", "P4"), ("P5", "CW")]
    slots = {f"P{i}": f"STX_C1_L{i}" for i in range(1, 6)} | {"CW": "IN_1"}
    actions, estimates = [], {}
    free_hettich = free_vspin = free_reader = None

    def add(key, *resources, duration, after=(), **kwargs):
        actions.append(act(key, resources, after=tuple(p for p in after if p), **kwargs))
        estimates[key] = duration
        return key

    def move(plate, origin, dest, mover, after, window=None):
        key = f"{len(actions)}-{plate}"
        return add(key, mover, duration=4, after=after, window=window, move=(plate, origin, dest))

    for b, pair in enumerate(batches):
        prev = free_hettich
        for pos, plate in enumerate(pair, 1):
            source = slots[plate]
            if plate != "CW":
                prev = move(plate, source, "STX_TRANSFER", "stx", [prev])
                source = "STX_TRANSFER"
            prev = move(plate, source, f"HETTICH_POSITION_{pos}", "robot", [prev])
        settle = add(f"settle{b}", "hettich", duration=150, after=[prev], op=SPIN)
        prev = settle
        for pos, plate in enumerate(pair, 1):
            if plate == "CW":
                prev = move(plate, f"HETTICH_POSITION_{pos}", "IN_1", "robot", [prev])
                continue
            prev = move(plate, f"HETTICH_POSITION_{pos}", "READER", "robot", [prev, free_reader])
            read = add(f"{plate}-r1", "reader", duration=8, after=[prev], window=win(settle, 0, 300, "end"))
            free_reader = move(plate, "READER", "STX_TRANSFER", "robot", [read])
            prev = move(plate, "STX_TRANSFER", slots[plate], "stx", [free_reader])
        free_hettich = prev
        for pos, plate in enumerate(pair, 1):
            source = slots[plate]
            if plate != "CW":
                prev = move(
                    plate, source, "STX_TRANSFER", "stx", [prev, free_vspin], window=win(f"{plate}-r1", 420, 610)
                )
                source = "STX_TRANSFER"
            prev = move(plate, source, "VSPIN_LOADER", "robot", [prev, free_vspin])
            prev = move(plate, "VSPIN_LOADER", f"VSPIN_BUCKET_{pos}", "vspin", [prev])
        prev = add(f"quick{b}", "vspin", duration=35, after=[prev], op=SPIN, params={"duration": 20})
        for pos, plate in enumerate(pair, 1):
            prev = move(plate, f"VSPIN_BUCKET_{pos}", "VSPIN_LOADER", "vspin", [prev])
            if plate == "CW":
                prev = move(plate, "VSPIN_LOADER", "IN_1", "robot", [prev])
                continue
            prev = move(plate, "VSPIN_LOADER", "READER", "robot", [prev, free_reader])
            read = add(f"{plate}-r2", "reader", duration=8, after=[prev], window=win(f"{plate}-r1", 540, 660))
            free_reader = move(plate, "READER", "STX_TRANSFER", "robot", [read])
            prev = move(plate, "STX_TRANSFER", slots[plate], "stx", [free_reader])
        free_vspin = prev

    p = plan(*actions)
    s = state(
        estimates,
        plates=slots,
        pairs=[list(pair) for pair in batches],
        **{"hettich.config": {"runtime": 60}},
        empty=[
            "HETTICH_POSITION_1",
            "HETTICH_POSITION_2",
            "VSPIN_BUCKET_1",
            "VSPIN_BUCKET_2",
            "STX_TRANSFER",
            "VSPIN_LOADER",
            "READER",
        ],
    )
    result = schedule(p, s)
    index = times(p, result)
    times(p, result, baseline=True)
    assert makespans(result)["predicted_makespan_s"] < makespans(result)["predicted_sequential_makespan_s"]
    for i in range(1, 6):
        assert 540 <= index[f"P{i}-r2"].start_s - index[f"P{i}-r1"].start_s <= 660
    # Verify both placements at every spin and restoration to all original slots.
    placed = slots.copy()
    by_id = {a.action_id: a for a in actions}
    for row in result.intervals:
        a = by_id[row.action_id]
        if a.operation == SPIN:
            b = int(row.action_id[-1])
            prefix = "HETTICH_POSITION_" if a.resources == ("hettich",) else "VSPIN_BUCKET_"
            assert [placed[plate] for plate in batches[b]] == [prefix + "1", prefix + "2"]
        if m := a.expected_effects.get("plate_move"):
            assert placed[m["plate"]] == m["from"] and m["to"] not in placed.values()
            placed[m["plate"]] = m["to"]
        assert Decimal(str(row.end_s)) - Decimal(str(row.start_s)) == estimates[row.action_id]
    assert placed == slots
