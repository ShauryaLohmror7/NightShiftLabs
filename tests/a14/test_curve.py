from dataclasses import replace
from math import sqrt

import pytest

from shared.library.science import PlateMap, UndefinedReadAgreement, WELLS, read_difference_pct, standard_curve_result


@pytest.fixture
def layout():
    # Plate map and ranges in challenges/level-3-standard-curve.md.
    return PlateMap.from_columns(
        blanks=tuple(f"{r}1" for r in "ABCDEFGH"), standard_rows="AB",
        standards_by_column={col: 10 * (col - 1) for col in range(2, 10)},
        sample_rows="CDEFGH", sample_column_pairs=[(2, 3), (4, 5), (6, 7), (8, 9), (10, 11)],
        sample_ids=[f"S{i:02}" for i in range(1, 31)],
    )


@pytest.fixture
def plate(layout):
    # Raw OD = 1 (mean blank) + 0.5 + 0.1 * concentration.
    values = dict.fromkeys(WELLS, 4)
    for i, well in enumerate(layout.blanks):
        values[well] = 2 if i % 2 else 0
    values.update({well: 1.5 + 0.1 * x for well, x in layout.standards.items()})
    values.update(C2=1.5, C3=2.5, D2=9.5, D3=9.5, E2=1.5, E3=1.5, F2=10.5, F3=11.5,
                  G2=2.5, G3=2.5, H2=0.5, H3=1.5)
    return values


def reduce(layout, a, b, choice=None):
    return standard_curve_result(
        "scanned", a, b, layout, protocol="L3", agreement_limit_pct=5, cv_limit_pct=20, read_choice=choice,
    )


def test_plate_map_and_full_result(layout, plate):
    assert layout.samples["S01"] == ("C2", "C3")
    assert layout.samples["S06"] == ("H2", "H3")
    assert layout.samples["S07"] == ("C4", "C5")
    assert layout.samples["S30"] == ("H10", "H11")
    assert (len(layout.blanks), len(layout.standards), len(layout.samples)) == (8, 16, 30)
    r = reduce(layout, plate, plate)
    assert set(r) == {"protocol", "plate", "raw", "read_difference_pct", "used", "blank", "fit", "samples"}
    assert (r["protocol"], r["plate"], r["raw"]) == ("L3", "scanned", {"A": plate, "B": plate})
    assert (r["read_difference_pct"], r["used"], r["blank"]) == (0, "mean", 1)
    assert r["fit"] == {"slope": 0.1, "intercept": 0.5, "r2": 1.0}
    assert set(r["samples"]) == {f"S{i:02d}" for i in range(1, 31)}
    assert r["samples"]["S01"] == {"conc_ng_ml": 5, "cv_pct": pytest.approx(100 * sqrt(2)), "flags": ["below", "cv"]}
    assert r["samples"]["S02"] == {"conc_ng_ml": 80, "cv_pct": 0, "flags": []}
    assert r["samples"]["S03"] == {"conc_ng_ml": 0, "cv_pct": None, "flags": ["below"]}
    assert r["samples"]["S04"]["flags"] == ["above"]
    assert r["samples"]["S05"]["flags"] == []
    assert r["samples"]["S06"]["flags"] == ["below"]
    assert r["samples"]["S06"]["cv_pct"] == pytest.approx(-100 * sqrt(2))


def test_fit_includes_scatter_within_standard_duplicates():
    layout = PlateMap(("A1",), {"A2": 10, "B2": 10, "A3": 20, "B3": 20}, {"X": ("C2", "C3")})
    p = dict(dict.fromkeys(WELLS, 1), A2=2, B2=4, A3=4, B3=6, C2=4, C3=4)
    r = reduce(layout, p, p)
    assert r["fit"] == {"slope": 0.2, "intercept": 0, "r2": 0.5}
    assert r["samples"]["X"] == {"conc_ng_ml": 15, "cv_pct": 0, "flags": []}


def test_agreement_boundary_operator_selection_and_averaging(layout, plate):
    a = {w: 39 * od for w, od in plate.items()}
    b = {w: 41 * od for w, od in plate.items()}
    b["A10"] = 1000  # empty wells have no bearing on the standard-well comparison
    b["D2"] = a["D2"]  # sample affects the mean result, not the agreement decision
    averaged = reduce(layout, a, b)
    assert averaged["read_difference_pct"] == 5
    assert averaged["used"] == "mean"
    assert averaged["samples"]["S02"]["conc_ng_ml"] == pytest.approx(78.8125)
    with pytest.raises(ValueError, match="only valid"):
        reduce(layout, a, b, "A")
    b["A2"] *= 2
    assert read_difference_pct(a, b, layout) > 5
    for invalid in [None, "mean", "C"]:
        with pytest.raises(ValueError, match="operator"):
            reduce(layout, a, b, invalid)
    for choice, expected_blank in [("A", 39), ("B", 41)]:
        result = reduce(layout, a, b, choice)
        assert (result["used"], result["blank"]) == (choice, expected_blank)


def test_zero_standard_denominator_and_flat_calibration(layout, plate):
    plate["A2"] = 0
    assert read_difference_pct(plate, plate, layout) is None
    with pytest.raises(UndefinedReadAgreement, match="read_difference_pct is null") as exc:
        reduce(layout, plate, plate)
    assert exc.value.observed == {"protocol": "L3", "plate": "scanned", "read_difference_pct": None,
                                  "raw": {"A": plate, "B": plate}}
    plate.update(dict.fromkeys(layout.standards, 2))
    with pytest.raises(ValueError, match="zero calibration slope"):
        reduce(layout, plate, plate)


def test_bad_plate_map_and_partial_raw_read(layout, plate):
    for blanks in [("A13",), ("A2",), (), ("A1", "A1")]:
        with pytest.raises(ValueError):
            reduce(replace(layout, blanks=blanks), plate, plate)
    del plate["A12"]  # even empty wells are part of the full acquisition
    with pytest.raises(ValueError, match="A12"):
        reduce(layout, plate, plate)
