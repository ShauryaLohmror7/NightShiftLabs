"""Controller-only, read-only inspection using the SDK 0.23 service model."""

from copy import deepcopy
from inspect import isawaitable

from shared.devices import DEVICE_SETS, check_device, current_device_set

from ._catalog import catalog
from ._fixtures import DEVICES


async def read_signatures(device_type: str) -> dict[str, dict]:
    """Read raw SiLA parameter definitions for documented actions present on the assigned device.

    Only the controller may call this against the event tenant. Use catalog() for
    offline planning. ModuleProxy caches action metadata in the SDK. No action
    (including sensor/property reads) is invoked. Missing actions stay absent.
    """
    from unitelabs.sdk import Client

    display_name, _ = DEVICES[device_type]
    device_set = current_device_set()
    service_id = check_device(f"{display_name} - {DEVICE_SETS[device_set]}")
    client = Client()
    try:
        service = await client.get_service(service_id)
        if service.id != service_id:
            msg = "Service response does not match the authorized service ID"
            raise ValueError(msg)
        known = {entry.operation for entry in catalog(device_set) if entry.device_type == device_type}
        signatures = {}
        for feature in sorted({operation.split(".")[0] for operation in known}):
            module = service.modules.get(feature)
            if module is None:
                continue
            if isawaitable(module):
                module = await module
            for name, action in module.actions.items():
                operation = f"{feature}.{name}"
                if operation in known:
                    signatures[operation] = {
                        field: deepcopy(param.schema) for field, param in action.parameters.items()
                    }
        return signatures
    finally:
        await client.close()
