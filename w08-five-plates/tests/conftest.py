"""Offline SDK command doubles with independent occupancy, interlocks and a virtual clock."""

import asyncio
import heapq
import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from shared import devices
from shared.steps import hettich, reader, robot, stx, vspin
from shared.utils.evidence import PREFIX
from unitelabs.sdk.automate.audit import Audit
from unitelabs.sdk.core.error import OutcomeUnknownError
from w08_five_plates import clock, phase_01_setup, protocol, workflow


class VirtualClock:
    def __init__(self):
        self.current = datetime(2026, 12, 1, 7, 30, tzinfo=UTC)
        self.waits = []
        self.alarms = []
        self.order = 0
        self.ticking = False

    def advance(self, seconds):
        self.current += timedelta(seconds=seconds)

    def now(self):
        return self.current

    def tick(self):
        target = self.alarms[0][0]
        self.current = max(self.current, target)
        while self.alarms and self.alarms[0][0] <= self.current:
            _, _, future = heapq.heappop(self.alarms)
            if not future.done():
                future.set_result(None)
        self.ticking = bool(self.alarms)
        if self.ticking:
            asyncio.get_running_loop().call_soon(self.tick)

    async def delay(self, seconds):
        if not seconds:
            return
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        self.order += 1
        heapq.heappush(self.alarms, (self.current + timedelta(seconds=seconds), self.order, future))
        if not self.ticking:
            self.ticking = True
            loop.call_soon(self.tick)
        await future

    async def sleep(self, seconds):
        assert seconds > 0
        self.waits.append(seconds)
        await self.delay(seconds)


class Lab:
    def __init__(self, caplog):
        self.clock = VirtualClock()
        self.caplog = caplog
        self.initial = {**{f"P{i}": f"STX_C1_L{i}" for i in range(1, 6)}, "CW": "IN_1"}
        self.locations = self.initial.copy()
        self.history = []
        self.read_count = {}
        self.spins = []
        self.forms = 0
        self.door_open = self.extended = self.arm_homed = self.vspin_homed = False
        self.position = None
        self.temperature = 4.0
        self.target = None
        self.temps = []
        self.first_command = None
        self.sorted_barcodes = [f"compound-{i}" for i in range(1, 6)]
        self.tokens = {(1, 1), (1, 2), (3, 5)}
        self.transfer = self.handler = False
        self.stx_ready = self.loader_ready = False
        self.config = None
        self.fault = None
        self.read_delay = 0
        self.robot_seconds = 18
        self.last_seq = 0

    def occupied(self, location):
        return next((plate for plate, pos in self.locations.items() if pos == location), None)

    def move(self, source, dest):
        plate = self.occupied(source)
        assert plate is not None and not self.occupied(dest), (source, dest, self.locations)
        self.locations[plate] = dest
        entry = {"plate": plate, "from": source, "to": dest, "at": self.clock.now().isoformat()}
        self.history.append(entry)
        return entry["at"]

    async def form(self, prompt, schema, *, description):
        self.forms += 1
        assert description == prompt and self.forms == 1
        assert set(schema.model_fields) == {f"barcode_{i}" for i in range(1, 6)}
        await self.clock.delay(15)
        return schema(**{f"barcode_{i}": value for i, value in enumerate(self.sorted_barcodes, 1)})

    async def warm(self, *, target):
        if self.first_command is None:
            self.first_command = self.clock.now().isoformat()
        assert target == 37.0
        self.target = target

    async def stream(self):
        parent = self

        class Subscription:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def __aiter__(self):
                for value in (parent.temperature, 25.0, 36.5):
                    await parent.clock.delay(25 if value == 25.0 else 1)
                    if parent.fault == "cold" or (parent.fault == "cooled" and len(parent.temps) > 1):
                        yield 20.0
                    else:
                        parent.temperature = value
                        yield value

        self.temps.append(self.clock.now())
        return Subscription()

    async def init_stx(self):
        await self.clock.delay(0.4)
        self.stx_ready = True

    async def co2(self, *, target):
        assert self.stx_ready and target == 5.0

    async def init_vspin(self, *, skip_autoloader):
        assert skip_autoloader is False
        await self.clock.delay(4)
        self.loader_ready = True

    async def home_vspin(self):
        assert self.loader_ready
        self.vspin_homed = True
        await self.clock.delay(2)

    async def home_arm(self, device):
        assert "PF400" in device and not self.arm_homed
        self.arm_homed = True
        await self.clock.delay(4)

    async def carry(self, device, stations, profile, grip_speed, run_id, seq):
        assert "PF400" in device and self.arm_homed and run_id and seq > self.last_seq
        assert profile == 5 and grip_speed == 50.0
        self.last_seq = seq
        ends = list(stations)
        if "HETTICH" in ends:
            assert self.door_open
            ends[ends.index("HETTICH")] = f"HETTICH_POSITION_{self.position}"
        if "READER" in ends:
            assert self.extended
        await self.clock.delay(self.robot_seconds)
        if self.fault == "robot":
            command = "Carry"
            raise OutcomeUnknownError(command, reason="lost answer")
        at = self.move(*ends)
        await self.clock.delay(2)
        return at

    async def index(self, *, position, fast):
        assert fast and not self.door_open
        self.position = position
        await self.clock.delay(4)

    async def open(self):
        assert self.position in (1, 2) and not self.door_open
        self.door_open = True
        await self.clock.delay(10)

    async def close(self):
        assert self.door_open
        self.door_open = False
        await self.clock.delay(10)

    async def configure(self, **params):
        self.config = params

    async def settle(self):
        assert self.config == dict(
            rcf_mode=True,
            target_rcf=300,
            target_speed=1600,
            radius=104,
            runtime=60,
            ramp=9,
            brake=9,
            brake_cutoff_speed=50,
            time_at_speed=True,
        )
        assert not self.door_open and self.temperature >= 36.5
        await self.spin("HETTICH_POSITION", 205)

    async def spin(self, prefix, duration):
        occupants = tuple(self.occupied(f"{prefix}_{i}") for i in (1, 2))
        assert None not in occupants and occupants[0] != occupants[1]
        start = self.clock.now().isoformat()
        await self.clock.delay(duration)
        self.spins.append((prefix, occupants, start, self.clock.now().isoformat()))

    async def quick(self, *, speed, duration, acceleration, deceleration):
        assert (speed, duration, acceleration, deceleration) == (1000, 20, 1.0, 1.0) and self.vspin_homed
        await self.spin("VSPIN_BUCKET", 31)

    async def load_bucket(self, *, bucket_number):
        assert self.loader_ready
        await self.clock.delay(14)
        self.move("VSPIN_LOADER", f"VSPIN_BUCKET_{bucket_number}")
        if self.fault == "bucket":
            command = "Load bucket"
            raise OutcomeUnknownError(command)

    async def unload_bucket(self, *, bucket_number):
        await self.clock.delay(10)
        self.move(f"VSPIN_BUCKET_{bucket_number}", "VSPIN_LOADER")

    async def extend(self):
        assert not self.extended
        await self.clock.delay(2)
        self.extended = True

    async def retract(self):
        assert self.extended
        await self.clock.delay(2)
        self.extended = False

    async def measure(self, *, wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout, wells):
        plate = self.occupied("READER")
        assert not self.extended and plate in self.initial and plate != "CW"
        assert (wavelength, reference_wavelength, bandwidth, flashes, settle_time, plate_layout) == (
            492,
            0,
            10,
            10,
            0,
            "96",
        )
        assert wells == [f"{r}{c}" for r in "ABCDEFGH" for c in range(1, 13)]
        n = self.read_count.get(plate, 0) + 1
        self.read_count[plate] = n
        i = int(plate[1:])
        await self.clock.delay(7)
        values = [i / 100 + (n - 1) * (i + j / 1000) for j in range(96)]
        return dict(Wavelength=492, Bandwidth=10, WellIds=wells[::-1], Absorbances=values[::-1])

    # The token store has no knowledge of the arm. Exercise the official compensating moves.
    async def present(self, *, cassette, level):
        assert self.stx_ready
        return (cassette, level) in self.tokens

    async def transfer_occupied(self):
        return self.transfer

    async def unload_token(self, *, cassette, level):
        assert not self.transfer and (cassette, level) in self.tokens
        self.tokens.remove((cassette, level))
        self.transfer = True
        await self.clock.delay(0.5)

    async def load_token(self, *, cassette, level):
        assert self.transfer and (cassette, level) not in self.tokens
        self.tokens.add((cassette, level))
        self.transfer = False
        await self.clock.delay(0.5)

    async def pick(self):
        assert self.transfer and not self.handler
        self.transfer, self.handler = False, True

    async def place(self, *, cassette, level):
        assert self.handler and (cassette, level) not in self.tokens
        self.handler = False
        self.tokens.add((cassette, level))

    def events(self, kind):
        records = [
            json.loads(r.getMessage()[len(PREFIX) :]) for r in self.caplog.records if r.getMessage().startswith(PREFIX)
        ]
        return [r for r in records if r["kind"] == kind]

    async def run(self):
        await workflow.five_plates_flow.fn()
        (result,) = [
            json.loads(r.getMessage()[7:]) for r in self.caplog.records if r.getMessage().startswith("RESULT ")
        ]
        return result


@pytest.fixture
def run_fixture(monkeypatch, tmp_path, caplog):
    lab = Lab(caplog)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVICE_SET", "sim-4")
    caplog.set_level(logging.INFO)
    for name in ("flush", "flush_workspace"):
        monkeypatch.setattr(Audit, name, AsyncMock())
    monkeypatch.setattr(phase_01_setup, "ask_operator", lab.form)
    monkeypatch.setattr(clock, "now", lab.clock.now)
    monkeypatch.setattr(clock, "asyncio", SimpleNamespace(sleep=lab.clock.sleep))
    for module in (reader, hettich, vspin):
        monkeypatch.setattr(module._helpers, "datetime", SimpleNamespace(now=lambda tz: lab.clock.now()))

    def checkpointed(phase):
        async def execute(*args):
            cell = await phase.fn(*args)
            # Round-trip checkpoint data between phases, as separate worker invocations may do.
            return type(cell).model_validate_json(cell.model_dump_json())

        return execute

    for name in ("phase_setup", "phase_settle", "phase_first_reads", "phase_quick", "phase_second_reads"):
        monkeypatch.setattr(protocol, name, checkpointed(getattr(protocol, name)))
    for module in (robot, reader, hettich, stx, vspin):
        for name in module.__all__:
            monkeypatch.setattr(module, name, getattr(module, name).fn)
    install_fixture_hardware(monkeypatch, lab)
    return lab


def install_fixture_hardware(monkeypatch, lab):
    monkeypatch.setattr(robot._helpers, "home", lab.home_arm)
    monkeypatch.setattr(robot._helpers, "carry", lab.carry)

    for name, loading in (("load", True), ("unload", False)):
        slot_command = getattr(stx._helpers, name)

        async def physical_slot(device, cassette, level, *, original=slot_command, storing=loading):
            await original(device, cassette, level)
            slot = f"STX_C{cassette}_L{level}"
            if lab.fault == "slot":
                command = "Slot motion"
                raise OutcomeUnknownError(command)
            if storing:
                lab.move("STX_TRANSFER", slot)
            else:
                lab.move(slot, "STX_TRANSFER")

        monkeypatch.setattr(stx._helpers, name, physical_slot)

    ns = SimpleNamespace
    services = {
        "hettich": ns(
            temperature_controller=ns(update=lab.warm, subscribe_current=lab.stream),
            rotor_movement_controller=ns(move_to=lab.index),
            door_controller=ns(open=lab.open, close=lab.close),
            centrifuge_controller=ns(
                get_config=AsyncMock(return_value={"Radius": 104}), update=lab.configure, start=lab.settle
            ),
        ),
        "reader": ns(
            carrier_controller=ns(extend=lab.extend, retract=lab.retract),
            measurement_controller=ns(read_absorbance=lab.measure),
        ),
        "stx": ns(
            initialization_controller=ns(initialize=lab.init_stx),
            carbon_dioxide_controller=ns(update=lab.co2),
            plate_storage_controller=ns(
                check_plate_present=lab.present,
                get_transfer_occupied=lab.transfer_occupied,
                load=lab.load_token,
                unload=lab.unload_token,
                pick_from_transfer=lab.pick,
                place=lab.place,
            ),
        ),
        "vspin": ns(
            device_service=ns(initialize=lab.init_vspin),
            autoloader_controller=ns(load=lab.load_bucket, unload=lab.unload_bucket),
            centrifuge_controller=ns(home=lab.home_vspin, start=lab.quick),
        ),
    }
    models = {
        "hettich": "SBS 300 Robotic",
        "vspin": "Microplate Centrifuge",
        "reader": "Infinite 200 Pro",
        "stx": "STX110-HCBT",
    }
    suffix = devices.DEVICE_SETS[devices.current_device_set()]
    monkeypatch.setitem(devices._cache, "devices", [(f"{model} - {suffix}", [role]) for role, model in models.items()])
    client = MagicMock()
    client.__aenter__.return_value = client

    async def resolve(service):
        if service == "reader":
            await lab.clock.delay(lab.read_delay)
        return services[service]

    client.get_service = resolve
    for module in (vspin, stx, hettich, reader):
        monkeypatch.setattr(module._helpers, "Client", lambda: client)
