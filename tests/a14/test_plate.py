from math import inf, nan

import pytest

from shared.library.science import WELLS, plate_mean, validated_readings, wash_result


def test_wash_result_strict_limit_and_actual_barcode():
    plate = dict.fromkeys(reversed(WELLS), 0.005)
    plate["H12"] = 0.101
    result = wash_result("actual scan", plate, 0.005, 492)
    assert result == {
        "protocol": "L1", "plate": "actual scan", "wavelength_nm": 492,
        "readings": plate, "mean": pytest.approx(0.006), "above_threshold": ["H12"], "passed": False,
    }
    plate["H12"] = 0.005
    assert result["readings"]["H12"] == 0.101
    assert wash_result("second scan", plate, 0.005, 492)["passed"] is True


@pytest.mark.parametrize("bad", [nan, inf, -inf, None, True, "0.004"])
def test_invalid_measurement(bad):
    with pytest.raises(ValueError, match="A1"):
        wash_result("P", dict(dict.fromkeys(WELLS, 0), A1=bad), 0.005, 492)


def test_well_selection_is_exact():
    half = tuple(f"{row}{col}" for row in "ABCDEFGH" for col in range(1, 7))
    readings = dict.fromkeys(half, 0.125)
    assert plate_mean(readings, half) == 0.125
    for invalid in [dict(readings, A7=2), {"A1": 0}]:
        with pytest.raises(ValueError):
            plate_mean(invalid, half)
    for invalid in [("A13",), ("A1", "A1"), ()]:
        with pytest.raises(ValueError):
            validated_readings(readings, invalid)
    with pytest.raises(ValueError, match="missing"):
        wash_result("P", readings, 0.005, 492)
