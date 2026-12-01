from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from nightshift.controller import inventory


async def test_only_assigned_services_are_scoped_and_resolved(monkeypatch):
    client = MagicMock()
    client.__aenter__.return_value = client
    client.list_devices = AsyncMock(return_value=[
        SimpleNamespace(name="Reader - Sim 1", server_uuids=["reader"]),
        SimpleNamespace(name="Arm - Sim 1", server_uuids=["arm"]),
        SimpleNamespace(name="Other - Sim 10", server_uuids=["other"]),
    ])
    client.get_service = AsyncMock(side_effect=[object(), RuntimeError("private response body")])
    checked = []
    def check(service):
        checked.append(service)
        return service
    monkeypatch.setattr(inventory, "Client", lambda: client)
    monkeypatch.setattr(inventory, "check_device", check)
    monkeypatch.setattr(inventory, "current_device_set", lambda: "sim-1")
    report = await inventory.assigned_inventory("team", "sim-1")
    assert checked == ["reader", "arm"]
    assert [row["services"][0]["status"] for row in report["devices"]] == ["lookup_failed", "available"]
    assert "private response body" not in repr(report)
