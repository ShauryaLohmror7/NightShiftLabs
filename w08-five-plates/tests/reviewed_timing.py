"""Apply the reviewed v5 operation and route durations to in-process fixture hardware."""

from collections import deque
from contextvars import ContextVar
from pathlib import Path

from shared.steps import hettich, reader, robot, stx, vspin


TIMINGS = Path(__file__).with_name("reviewed_v5_timings.json")


def install_v5_durations(lab, monkeypatch, reference):
    operations = {op: deque(durations) for op, durations in reference["operations_s"].items()}
    routes = {route: deque(durations) for route, durations in reference["robot_routes_s"].items()}
    # Charge the measured command duration at its first fixture wait. All physical guards,
    # placements, measurements and receipts still execute. Each concurrent task owns its timer.
    remaining = ContextVar("command_duration", default=None)
    delay = lab.clock.delay

    async def measured_delay(seconds):
        budget = remaining.get()
        if budget is None:
            await delay(seconds)
        elif seconds:
            duration, budget[0] = budget[0], 0
            await delay(duration)

    monkeypatch.setattr(lab.clock, "delay", measured_delay)

    def wrap(module, name, operation):
        command = getattr(module, name)

        async def measured(*args, **kwargs):
            if module is robot and name == "transfer_plate":
                ticket = args[1]
                route = "/".join([ticket["plate_id"], ticket["payload"]["from"], ticket["payload"]["to"]])
                duration = routes[route].popleft()
            else:
                duration = operations[operation].popleft()
            token = remaining.set([duration])
            try:
                result = await command(*args, **kwargs)
                await delay(remaining.get()[0])
                return result
            finally:
                remaining.reset(token)

        monkeypatch.setattr(module, name, measured)

    for mod, steps in [
        (
            hettich,
            {
                "prewarm": "prewarm and observe temperature",
                "open_position": "expose rotor position",
                "close_door": "close rotor door",
                "spin_plates": "configure and spin to standstill",
            },
        ),
        (
            reader,
            {
                "extend_carrier": "extend carrier",
                "retract_carrier": "retract carrier",
                "read_absorbance_timed": "read absorbance",
            },
        ),
        (robot, {"home_robot": "home PF400", "transfer_plate": "transfer plate"}),
        (
            stx,
            {
                "initialize_incubator": "initialize incubator",
                "set_co2": "set CO2",
                "load_slot": "load incubator slot",
                "unload_slot": "unload incubator slot",
            },
        ),
        (
            vspin,
            {
                "initialize_loader": "initialize centrifuge and Access2",
                "home_rotor": "home rotor",
                "load_bucket": "load bucket from Access2 stage",
                "unload_bucket": "unload bucket onto Access2 stage",
                "spin_plates": "spin balanced buckets",
            },
        ),
    ]:
        for name, operation in steps.items():
            wrap(mod, name, operation)
    return operations, routes
