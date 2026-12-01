"""Run production phase/step bodies against local SiLA endpoints. No tenant or credentials."""

import importlib
import json
import os
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from prefect.testing.utilities import prefect_test_harness
from shared import devices
from shared.library.science import WELLS
from shared.steps.bioshake import _helpers as shaker
from shared.steps.reader import _helpers as reader
from shared.steps.robot import _helpers as arm
from shared.steps.robot.routing import KINDS, STATIONS
from shared.steps.vspin import _helpers as vspin
from unitelabs.sdk import Context, RuntimeContext
from unitelabs.sdk.automate.audit import Audit
from w05_lights_out import phase_01_setup, workcell, workflow


ROUTES = [
    ("P1", "IN_1", "BIOSHAKE"),
    ("P1", "BIOSHAKE", "VSPIN_LOADER"),
    ("P1", "VSPIN_LOADER", "VSPIN_BUCKET_1"),
    ("CW", "IN_2", "VSPIN_LOADER"),
    ("CW", "VSPIN_LOADER", "VSPIN_BUCKET_2"),
    ("CW", "VSPIN_BUCKET_2", "VSPIN_LOADER"),
    ("CW", "VSPIN_LOADER", "OUT_2"),
    ("P1", "VSPIN_BUCKET_1", "VSPIN_LOADER"),
    ("P1", "VSPIN_LOADER", "READER"),
    ("P1", "READER", "OUT_1"),
]


@pytest.fixture
def rig(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PREFECT_SERVER_ANALYTICS_ENABLED", "false")
    monkeypatch.setenv("DEVICE_SET", "sim-7")
    names = {role: workcell.device(role) for role in workcell.DEVICES}
    monkeypatch.setitem(devices._cache, "devices", [(name, [role]) for role, name in names.items()])
    client = MagicMock()
    services = {role: SimpleNamespace() for role in names}
    calls = []

    for role, methods in {
        "robot": (
            "movement_controller.home",
            "gripper_controller.grab",
            "gripper_controller.release",
            "joint_movement_controller.move_to_with_rail",
        ),
        "bioshake": ("clamp_controller.secure", "shaker_controller.start_for_time", "clamp_controller.release"),
        "vspin": (
            "device_service.initialize",
            "centrifuge_controller.home",
            "centrifuge_controller.start",
            "autoloader_controller.load",
            "autoloader_controller.unload",
        ),
        "reader": ("carrier_controller.extend", "carrier_controller.retract", "measurement_controller.read_absorbance"),
    }.items():
        for method in methods:
            feature, op = method.split(".")
            group = getattr(services[role], feature, None) or SimpleNamespace()
            setattr(services[role], feature, group)

            def endpoint(_role=role, _method=method, **params):
                calls.append((_role, _method, params))
                if _method == "measurement_controller.read_absorbance":
                    return {
                        "Wavelength": 492,
                        "Bandwidth": 10,
                        "WellIds": list(reversed(WELLS)),
                        "Absorbances": [observed[w] for w in reversed(WELLS)],
                    }
                return None

            setattr(group, op, AsyncMock(side_effect=endpoint))

    observed = dict.fromkeys(WELLS, 0.125)
    observed["D10"] = 1.625
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect=services.__getitem__)
    client.list_devices = AsyncMock(
        return_value=[SimpleNamespace(name=names["robot"], server_uuids=["robot"], id="pf")]
    )
    points, axes = [], {}
    for station in ["IN_1", "IN_2", "BIOSHAKE", "VSPIN_LOADER", "READER", "OUT_1", "OUT_2"]:
        for kind in KINDS:
            n = len(points)
            axes[n] = (station, kind)
            points.append(
                SimpleNamespace(
                    name=f"{kind}_{STATIONS[station].format(suffix='SIM 7')}",
                    kind=kind,
                    device_id="pf",
                    joints={"column": n, "shoulder": 0, "elbow": 0, "wrist": 0, "rail": 0},
                )
            )
    client.list_teach_points = AsyncMock(return_value=points)
    for module in (arm, reader, vspin, shaker):
        monkeypatch.setattr(module, "Client", lambda: client)
    monkeypatch.setattr(arm, "_LAST_DISPATCH", {})
    scan = AsyncMock(return_value=phase_01_setup.Setup(barcode="LOCAL-Q7"))
    monkeypatch.setattr(phase_01_setup, "ask_operator", scan)
    logger = MagicMock()
    for module in (workflow, workcell):
        monkeypatch.setattr(module, "get_logger", lambda: logger)
    monkeypatch.setattr(Audit, "flush_workspace", AsyncMock())
    monkeypatch.setattr(Audit, "flush", AsyncMock())
    engine = os.environ.get("LIGHTS_OUT_TEST_ENGINE") == "prefect"
    run = workflow.lights_out_flow
    if not engine:
        monkeypatch.setattr(workflow, "flow_run", SimpleNamespace(id="fixture-run"))
        for name in sorted(k for k in vars(workflow) if k.startswith("phase_")):
            flow = getattr(workflow, name)
            module = importlib.import_module(flow.fn.__module__)
            for key, obj in list(vars(module).items()):
                if hasattr(obj, "fn") and getattr(getattr(obj.fn, "__wrapped__", None), "__module__", "").startswith(
                    "shared.steps."
                ):
                    monkeypatch.setattr(module, key, obj.fn)
            monkeypatch.setattr(workflow, name, flow.fn)
        run = run.fn

    def messages(prefix):
        return [
            json.loads(c.args[0][len(prefix) :]) for c in logger.info.call_args_list if c.args[0].startswith(prefix)
        ]

    with prefect_test_harness() if engine else Context.provide(RuntimeContext()):
        yield SimpleNamespace(
            run=run,
            observed=observed,
            calls=calls,
            svc=services,
            axes=axes,
            scan=scan,
            events=lambda: messages("NIGHTSHIFT_EVENT "),
            results=lambda: messages("RESULT "),
        )


async def test_level4_endpoint(rig):
    await rig.run()
    rig.scan.assert_awaited_once()
    prompt, form = rig.scan.await_args.args
    assert all(value in prompt for value in ("P1", "CW", "IN_1", "IN_2", "balanced"))
    assert set(form.model_fields) >= {"barcode"}
    (result,) = rig.results()
    events = rig.events()
    assert len({e["event_id"] for e in events}) == len(events)
    assert all(e.get("device_id") or e.get("plate_id") for e in events)
    assert all(datetime.fromisoformat(e["timestamp"]).utcoffset() == timedelta(0) for e in events)
    assert all("sequence" not in e for e in events)
    assert [e["timestamp"] for e in events] == sorted(e["timestamp"] for e in events)
    completed = [e for e in events if e["kind"] == "workcell.transfer.completed"]
    assert [(e["plate_id"], e["payload"]["from"], e["payload"]["to"]) for e in completed] == ROUTES
    starts = {e["event_id"]: e for e in events if e["kind"] == "workcell.transfer.started"}
    for e in completed:
        start = starts[e["payload"]["start_event_id"]]
        assert start["action_id"] == e["action_id"]
        assert start["timestamp"] <= e["payload"]["receipt"]["at"] <= e["timestamp"]
    assert result == {
        "protocol": "L4",
        "plate": "LOCAL-Q7",
        "history": [e["payload"]["receipt"] for e in completed],
        "readings": rig.observed,
        "mean": 0.140625,
    }
    (read_event,) = [e for e in events if e["kind"] == "device.read.completed"]
    assert read_event["payload"]["readings"] == rig.observed

    assert [(m, args) for role, m, args in rig.calls if role == "vspin"] == [
        ("device_service.initialize", {"skip_autoloader": False}),
        ("centrifuge_controller.home", {}),
        ("autoloader_controller.load", {"bucket_number": 1}),
        ("autoloader_controller.load", {"bucket_number": 2}),
        ("centrifuge_controller.start", {"speed": 1500, "duration": 60, "acceleration": 1.0, "deceleration": 1.0}),
        ("autoloader_controller.unload", {"bucket_number": 2}),
        ("autoloader_controller.unload", {"bucket_number": 1}),
    ]
    assert [(m, args) for role, m, args in rig.calls if role == "bioshake"] == [
        ("clamp_controller.release", {}),
        ("clamp_controller.secure", {}),
        ("shaker_controller.start_for_time", {"speed": 500, "duration": 60, "acceleration": 5}),
        ("clamp_controller.release", {}),
    ]
    assert [m for role, m, _ in rig.calls if role == "reader"] == [
        "carrier_controller.extend",
        "carrier_controller.retract",
        "measurement_controller.read_absorbance",
        "carrier_controller.extend",
        "carrier_controller.retract",
    ]
    rig.svc["reader"].measurement_controller.read_absorbance.assert_awaited_once_with(
        wavelength=492,
        reference_wavelength=0,
        bandwidth=10,
        flashes=10,
        settle_time=0,
        plate_layout="96",
        wells=list(WELLS),
    )
    rig.svc["robot"].movement_controller.home.assert_awaited_once()
    traversed = [
        rig.axes[args["column"]] for role, m, args in rig.calls if m == "joint_movement_controller.move_to_with_rail"
    ]
    path = (*KINDS, *reversed(KINDS[:-1]))
    assert traversed == [
        (station, kind)
        for _, origin, dest in ROUTES
        if not {origin, dest} & {"VSPIN_BUCKET_1", "VSPIN_BUCKET_2"}
        for station in (origin, dest)
        for kind in path
    ]


@pytest.mark.parametrize("failure, prior", [("arm-retreat", 0), ("loader", 2), ("unload", 5)])
async def test_unknown_transfer_stops_without_completion_or_result(rig, failure, prior):
    if failure == "arm-retreat":
        command = rig.svc["robot"].joint_movement_controller.move_to_with_rail
        original = command.side_effect

        def fail_final_retreat(**params):
            if command.await_count == 14:
                msg = "SAFE retreat unconfirmed"
                raise TimeoutError(msg)
            return original(**params)

        command.side_effect = fail_final_retreat
    else:
        loader = rig.svc["vspin"].autoloader_controller
        (loader.load if failure == "loader" else loader.unload).side_effect = TimeoutError("Unknown loader outcome")
    with pytest.raises(TimeoutError):
        await rig.run()
    events = rig.events()
    assert len([e for e in events if e["kind"] == "workcell.transfer.completed"]) == prior
    assert events[-1]["kind"] == "workcell.transfer.uncertain"
    assert events[-1]["payload"]["start_event_id"] == events[-2]["event_id"]
    assert not rig.results()


async def test_failed_shake_releases_clamp_and_stops(rig):
    rig.svc["bioshake"].shaker_controller.start_for_time.side_effect = TimeoutError("Shake failed")
    with pytest.raises(TimeoutError):
        await rig.run()
    assert rig.svc["bioshake"].clamp_controller.release.await_count == 2
    rig.svc["vspin"].centrifuge_controller.start.assert_not_awaited()
    assert not rig.results()


async def test_invalid_read_has_no_result_or_read_completion(rig):
    rig.svc["reader"].measurement_controller.read_absorbance.side_effect = None
    rig.svc["reader"].measurement_controller.read_absorbance.return_value = {"Wavelength": 492, "Bandwidth": 10}
    with pytest.raises(ValueError, match="incomplete well"):
        await rig.run()
    assert not rig.results()
    assert not any(e["kind"] == "device.read.completed" for e in rig.events())


@pytest.mark.parametrize("defect", ["wrong-bucket", "unconfirmed-balance"])
async def test_spin_requires_current_bucket_identities_and_balance(rig, defect):
    bench = workcell.Bench.from_setup("local-spin", "LOCAL-Q7")
    bench.locations = {"P1": workcell.BUCKET_1, "CW": workcell.BUCKET_2}
    bench.resources.update({"vspin.homed": True, "vspin.standstill": True})
    if defect == "wrong-bucket":
        bench.locations["CW"] = workcell.LOADER
    else:
        bench.resources["balanced_pairs"] = []
    with pytest.raises(ValueError):
        await workflow.phase_spin(bench)
    rig.svc["vspin"].centrifuge_controller.start.assert_not_awaited()
    assert not rig.events()


def test_package_declares_level_four_entrypoints():
    from importlib.metadata import distribution
    from pathlib import Path
    import tomllib

    pkg = distribution("w05-lights-out")
    (cli,) = [e for e in pkg.entry_points if e.group == "console_scripts" and e.name == "workflow"]
    assert cli.load().__module__ == "w05_lights_out.__main__"
    project = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    assert project["tool"]["unitelabs"]["workflow"]["display_name"] == "Level 4"
    assert project["tool"]["unitelabs"]["workflow"]["entrypoint"] == "workflow.py:lights_out_flow"


async def test_mismatched_robot_receipt_is_uncertain_and_cannot_be_reused(rig, monkeypatch):
    bench = workcell.Bench.from_setup("local-receipt", "LOCAL-Q7")
    bench.resources.update({"robot.homed": True, "bioshake.clamp": "released"})
    transfer = importlib.import_module("w05_lights_out.phase_02_transfer")

    async def wrong_plate(*args, **kwargs):
        return {"plate": "CW", "from": "IN_1", "to": "BIOSHAKE", "at": workcell.utc_now()}

    command = AsyncMock(side_effect=wrong_plate)
    monkeypatch.setattr(transfer, "transfer_plate", command)
    with pytest.raises(ValueError, match="receipt"):
        await transfer.phase_transfer.fn(bench, "P1", "IN_1", "BIOSHAKE")
    assert bench.locations["P1"] is None and not bench.history
    assert [e["kind"] for e in rig.events()] == ["workcell.transfer.started", "workcell.transfer.uncertain"]
    with pytest.raises(ValueError, match="connection"):
        await transfer.phase_transfer.fn(bench, "P1", "IN_1", "BIOSHAKE")
    command.assert_awaited_once()
