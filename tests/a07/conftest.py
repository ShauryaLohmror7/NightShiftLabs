"""Inject in-memory services below the real SDK steps and the official device gate."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from unitelabs.sdk import Context, RuntimeContext

from shared import devices
from shared.steps import bioshake, hettich, reader, stx, vspin


MODELS = {
    bioshake: "BioShake 3000-T elm",
    reader: "Infinite 200 Pro",
    hettich: "SBS 300 Robotic",
    vspin: "Microplate Centrifuge",
    stx: "STX110-HCBT",
}


@pytest.fixture
def bench(monkeypatch):
    # Both sets are local fixtures. check_device uses these rows, including for ID lookups.
    inventory = [(f"{model} - Sim {n}", [f"{model}-{n}"]) for model in MODELS.values() for n in (3, 10)]
    monkeypatch.setenv("DEVICE_SET", "sim-3")
    monkeypatch.setattr(devices, "platform_devices", lambda: inventory)
    services = {ids[0]: SimpleNamespace() for _, ids in inventory}
    client = MagicMock()
    client.__aenter__.return_value = client
    client.get_service = AsyncMock(side_effect=services.__getitem__)
    factory = MagicMock(return_value=client)
    for module in MODELS:
        monkeypatch.setattr(module._helpers, "platform_devices", lambda: inventory)
        monkeypatch.setattr(module._helpers, "Client", factory)
    with Context.provide(RuntimeContext()):
        yield SimpleNamespace(
            service=lambda mod: services[f"{MODELS[mod]}-3"],
            id=lambda mod: f"{MODELS[mod]}-3",
            name=lambda mod: f"{MODELS[mod]} - Sim 3",
            client=client,
            factory=factory,
        )
    assert client.__aenter__.await_count == client.__aexit__.await_count
