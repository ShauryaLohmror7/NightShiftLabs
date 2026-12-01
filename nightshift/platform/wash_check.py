"""Check the reported wash calculation against independent captured reader and barcode logs."""

from math import isclose

from shared.library.science import wash_result


def reconcile_wash(result, timeline, result_sequence):
    if not isinstance(result, dict) or type(result_sequence) is not int:
        return None
    prior = [row for row in timeline if row["sequence"] < result_sequence]
    barcode = [row for row in prior if row["kind"] == "operator_barcode"]
    reads = [row for row in prior if row["kind"] == "reader_measurement"]
    if len(barcode) != 1 or len(reads) != 1:
        return None
    read = reads[0]
    values = read.get("readings")
    if values is None:
        ids, od = read.get("WellIds"), read.get("Absorbances")
        if not isinstance(ids, list) or not isinstance(od, list) or len(ids) != len(od) or len(set(ids)) != len(ids):
            return None
        values = dict(zip(ids, od))
    wavelength = read.get("wavelength_nm", read.get("Wavelength"))
    if wavelength != 492:
        return None
    try:
        calculated = wash_result(barcode[0].get("barcode"), values, 0.005, wavelength)
    except (ValueError, TypeError):
        return None
    flagged = result.get("above_threshold")
    checks = [
        calculated["protocol"] == result.get("protocol"), calculated["plate"] == result.get("plate"),
        type(result.get("wavelength_nm")) in (int, float) and result["wavelength_nm"] == wavelength,
        isinstance(result.get("readings"), dict) and all(type(v) in (int,float) for v in result["readings"].values())
        and result["readings"] == calculated["readings"],
        type(result.get("mean")) in (int, float) and isclose(result["mean"], calculated["mean"], rel_tol=1e-12, abs_tol=1e-15),
        isinstance(flagged, list) and all(isinstance(w, str) for w in flagged) and sorted(flagged) == sorted(calculated["above_threshold"]),
        result.get("passed") is calculated["passed"],
    ]
    return {"matches": all(checks), "mean_od": calculated["mean"], "wells": len(calculated["readings"]),
            "above_limit": len(calculated["above_threshold"]), "assay_passed": calculated["passed"], "limit_od": 0.005,
            "reader_sequence": read["sequence"], "barcode_sequence": barcode[0]["sequence"], "result_sequence": result_sequence}
