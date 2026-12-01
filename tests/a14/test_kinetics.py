from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from shared.library.science import WELLS, kinetic_rates


def series(minutes, values):
    start = datetime(2026, 12, 1, 23, 58, 5, 120000, tzinfo=timezone.utc)
    return [
        {"at": (start + timedelta(minutes=m)).isoformat(), "readings": dict(dict.fromkeys(WELLS, 1), A1=v)}
        for m, v in zip(minutes, values, strict=True)
    ]


def test_five_actual_read_starts_and_all_96_rates():
    # Actual offsets from t0 = 0, 4.5, 10, 15.5, 20 min. For A1 the linear
    # component is 0.02 OD/min; the central residual has zero covariance with time.
    r = series([0, 4.5, 10, 15.5, 20], [0.01, 0.1, 0.22, 0.32, 0.41])
    computed = kinetic_rates(r, expected_count=5)
    assert computed == {"rates": dict(dict.fromkeys(WELLS, 0), A1=0.02), "mean_rate": pytest.approx(0.02 / 96)}
    # Distinguish all-point regression from using only the two endpoint observations:
    # add 0.1 at minute 4.5; slope change is -0.55 / (100+30.25+30.25+100).
    r[1]["readings"]["A1"] += 0.1
    assert kinetic_rates(r, expected_count=5)["rates"]["A1"] == pytest.approx(0.02 - 0.55 / 260.5)


def test_two_reads_use_elapsed_minutes_including_fractional_seconds():
    r = series([0, 9.125], [0.5, 0.135])
    computed = kinetic_rates(r, expected_count=2)
    assert computed["rates"]["A1"] == -0.04
    assert computed["mean_rate"] == pytest.approx(-0.04 / 96)


def test_protocol_time_windows_are_inclusive_and_use_the_measured_offsets():
    windows = [(270, 330), (570, 630), (870, 930), (1170, 1230)]
    r = series([0, 4.5, 10.5, 14.5, 20.5], [1, 1, 1, 1, 1])
    assert kinetic_rates(r, expected_count=5, start_windows_s=windows)["mean_rate"] == 0
    r[2]["at"] = (datetime.fromisoformat(r[2]["at"]) + timedelta(microseconds=1)).isoformat()
    with pytest.raises(ValueError, match="Read 3"):
        kinetic_rates(r, expected_count=5, start_windows_s=windows)
    two = series([0, 11], [0, 1])
    assert kinetic_rates(two, expected_count=2, start_windows_s=[(540, 660)])["rates"]["A1"] == 1 / 11


def test_require_actual_chronological_full_reads():
    r = series([0, 5], [0, 1])
    for invalid in [r[::-1], [r[0], r[0]], [r[0]], [r[0], {"readings": r[1]["readings"]}],
                    [r[0], dict(r[1], at="2026-12-01T10:00:00")]]:
        with pytest.raises(ValueError):
            kinetic_rates(invalid, expected_count=2)
    for bad in [None, float("nan")]:
        invalid = deepcopy(r)
        invalid[0]["readings"]["F2"] = bad
        with pytest.raises(ValueError, match="F2"):
            kinetic_rates(invalid, expected_count=2)
