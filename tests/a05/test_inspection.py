from unittest.mock import AsyncMock, Mock

import pytest
import shared.devices
import unitelabs.sdk
from unitelabs.sdk.core.service.service_factory import service_factory

from nightshift.capabilities import read_signatures


@pytest.fixture
def controller(monkeypatch):
    # All device records and responses are synthetic. Exercise the real event
    # gate and SDK factories while replacing their transport dependencies.
    monkeypatch.setenv("DEVICE_SET", "sim-10")
    monkeypatch.setattr(
        shared.devices,
        "platform_devices",
        lambda: [
            ("BioShake 3000-T elm - Sim 1", ["foreign-service"]),
            ("BioShake 3000-T elm - Sim 10", ["fixture-service"]),
        ],
    )
    client = Mock(base_url="mock://a05", client_id="local", profile=None)
    client.close = AsyncMock()
    ctor = Mock(return_value=client)
    monkeypatch.setattr(unitelabs.sdk, "Client", ctor)
    return client, ctor


@pytest.mark.asyncio
async def test_sdk_lazy_metadata_does_not_dispatch_commands(controller):
    client, ctor = controller
    element = {
        "identifier": "Speed",
        "displayName": "Speed",
        "description": "rpm",
        "dataType": {"name": "Constrained", "dataType": {"name": "Integer"}},
    }
    client.get = AsyncMock(
        return_value=[
            {
                "id": "test-command",
                "name": "Start For Time",
                "type": "CONTROL",
                "parameters": {"name": "Structure", "elements": [element]},
            },
            {"id": "extra-command", "name": "Unreviewed Action", "type": "CONTROL"},
        ]
    )
    client.get_service = AsyncMock(
        return_value=service_factory(
            {
                "id": "fixture-service",
                "name": "shaker",
                "modules": [
                    {"id": "a05-test-shaker-module", "name": "Shaker Controller"},
                    {"id": "never-access", "name": "Other Module"},
                ],
            },
            client,
        )
    )

    signatures = await read_signatures("bioshake")
    assert signatures == {"shaker_controller.start_for_time": {"speed": element}}
    signatures["shaker_controller.start_for_time"]["speed"]["dataType"].clear()
    assert (await read_signatures("bioshake"))["shaker_controller.start_for_time"]["speed"] == element
    ctor.assert_called_with()
    client.get_service.assert_awaited_with("fixture-service")
    client.get.assert_awaited_once_with(url="/modules/a05-test-shaker-module/actions")
    assert client.close.await_count == 2


@pytest.mark.asyncio
async def test_scope_gate_precedes_connection(controller, monkeypatch):
    _, ctor = controller
    monkeypatch.setattr(
        shared.devices,
        "platform_devices",
        lambda: [
            ("BioShake 3000-T elm - Sim 1", ["foreign-service"]),
        ],
    )
    with pytest.raises(ValueError):
        await read_signatures("bioshake")
    with pytest.raises(KeyError):
        await read_signatures("foreign-service")
    monkeypatch.delenv("DEVICE_SET")
    with pytest.raises(ValueError):
        await read_signatures("reader")
    ctor.assert_not_called()


@pytest.mark.asyncio
async def test_metadata_failure_and_mismatched_response_close_client(controller):
    client, _ = controller
    client.get_service = AsyncMock(side_effect=RuntimeError("metadata unavailable"))
    with pytest.raises(RuntimeError, match="metadata unavailable"):
        await read_signatures("bioshake")
    client.get_service = AsyncMock(return_value=Mock(id="wrong-service"))
    with pytest.raises(ValueError, match="authorized service"):
        await read_signatures("bioshake")
    assert client.close.await_count == 2
