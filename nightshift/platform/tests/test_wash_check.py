from copy import deepcopy
from shared.library.science import wash_result
from nightshift.platform.wash_check import reconcile_wash


def test_reconciliation_requires_independent_unambiguous_raw_observations():
    values = {row + str(col): 0.0 for row in "ABCDEFGH" for col in range(1, 13)}
    values["A1"] = 0.006
    result = wash_result("plate", values, 0.005, 492)
    rows = [{"kind": "operator_barcode", "sequence": 3, "barcode": "plate"},
            {"kind": "reader_measurement", "sequence": 5, "readings": values, "wavelength_nm": 492}]
    summary = reconcile_wash(result, rows, 8)
    assert summary["matches"] and summary["above_limit"] == 1 and not summary["assay_passed"]
    changed = deepcopy(result)
    changed["passed"] = True
    assert not reconcile_wash(changed, rows, 8)["matches"]
    assert reconcile_wash(result, rows[:1], 8) is None
    assert reconcile_wash(result, rows + rows, 8) is None
    assert reconcile_wash(result, rows, 4) is None
