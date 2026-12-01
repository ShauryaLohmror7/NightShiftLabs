"""Pure quality decision shared by the SDK workflow and offline fault trials."""

from collections.abc import Mapping
from math import isfinite

WELLS = ("A2", "H11")
LIMIT_OD = 0.005


def decide_qc(readings: object) -> dict:
    """Classify only complete numeric observations of both requested wells."""
    if not isinstance(readings, Mapping) or set(readings) != set(WELLS):
        reason = "The reader must return exactly A2 and H11."
    elif any(type(readings[w]) not in (int, float) for w in WELLS):
        reason = "Both absorbances must be finite numbers."
    else:
        try:
            values = {w: float(readings[w]) for w in WELLS}
        except OverflowError:
            values = {}
        if values and all(isfinite(x) for x in values.values()):
            accepted = all(x <= LIMIT_OD for x in values.values())
            return {
                "status": "classified", "readings": values,
                "mean_od": values["A2"] / 2 + values["H11"] / 2,
                "classification": "ACCEPTED" if accepted else "REVIEW_REQUIRED",
                "final_station": "OUT_1" if accepted else "OUT_2", "reason": None,
            }
        reason = "Both absorbances must be finite numbers."
    return {
        "status": "attention_required", "readings": None, "mean_od": None,
        "classification": None, "final_station": None, "reason": reason,
    }
