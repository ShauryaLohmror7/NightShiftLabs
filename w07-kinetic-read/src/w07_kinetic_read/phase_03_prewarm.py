from shared.steps import hettich
from shared.utils.evidence import emit_event
from unitelabs.sdk import phase


@phase(name="03: Prewarm Hettich")
async def phase_prewarm(device: str) -> dict:
    warm = await hettich.prewarm(device, 37.0, 36.5, 300.0)
    for sample in warm["temperatures"]:
        emit_event(
            "temperature.observed",
            action_id="prewarm",
            device_id="hettich",
            timestamp=sample["at"],
            payload={"celsius": sample["celsius"]},
        )
    emit_event(
        "device.operation.completed",
        action_id="prewarm",
        device_id="hettich",
        timestamp=warm["reached_at"],
        payload={"target_celsius": 37.0, "started_at": warm["started_at"], "reached_at": warm["reached_at"]},
    )
    return warm
