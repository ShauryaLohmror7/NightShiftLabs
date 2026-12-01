"""Read-only connector health for the controller's assigned simulator set."""
from datetime import UTC, datetime

from shared.devices import check_device, current_device_set, in_set
from unitelabs.sdk import Client


async def assigned_inventory(team, device_set):
    if current_device_set() != device_set:
        raise PermissionError("Inventory scope differs from the controller assignment")
    rows = []
    async with Client() as client:
        for device in await client.list_devices(auto=True):
            if not in_set(device.name or "", device_set):
                continue
            services = []
            for candidate in device.server_uuids or ():
                service_id = check_device(candidate)
                try:
                    await client.get_service(service_id)
                except Exception as error:
                    # An SDK exception can include response bodies. Retain only its class.
                    services.append({"service_id": service_id, "status": "lookup_failed", "error_type": type(error).__name__})
                else:
                    services.append({"service_id": service_id, "status": "available"})
            rows.append({"display_name": device.name, "services": services})
    return {"schema_version": "1", "source": "platform", "team_name": team, "device_set": device_set,
            "observed_at": datetime.now(UTC).isoformat(), "devices": sorted(rows, key=lambda row: row["display_name"])}


if __name__ == "__main__":
    import asyncio
    import json
    import os
    from .platform import ROOT, OfficialPlatform

    config = json.loads((ROOT / ".env.controller/approvals.json").read_bytes())
    team, device_set = config["team"], config["device_set"]
    os.environ.update(OfficialPlatform(team, device_set)._environment())
    print(json.dumps(asyncio.run(assigned_inventory(team, device_set)), indent=2))
