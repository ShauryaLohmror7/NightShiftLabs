"""Recompute the published protocol fields supported by independently observed inputs."""

from datetime import datetime
from decimal import Decimal

from shared.library.science import PlateMap, WELLS, plate_mean, standard_curve_result
from shared.library.science.curve import _read_difference

from ._capture_inputs import MissingObservation, measurements, ordered_reads
from ._manual_read import check_carrier, check_operator_steps
from .workcell_results import check_workcell

CURVE_LAYOUT = PlateMap.from_columns(
    blanks=[f"{row}1" for row in "ABCDEFGH"], standard_rows="AB",
    standards_by_column={col: 10 * (col - 1) for col in range(2, 10)},
    sample_rows="CDEFGH", sample_column_pairs=[(col, col + 1) for col in range(2, 11, 2)],
    sample_ids=[f"S{i:02}" for i in range(1, 31)],
)


def _answers(audit, field):
    return [r for r in audit.events("operator_answer_accepted") if field in r["answers"]]


def _mean(audit, wells=WELLS, wavelength=True):
    obs, = measurements(audit, 1, wells)
    values, rows = obs["readings"], [obs["row"]]
    audit.compare("readings", values, rows)
    audit.compare("mean", plate_mean(values, wells), rows)
    if wavelength and obs["wavelength_nm"] is not None:
        audit.compare("wavelength_nm", obs["wavelength_nm"], rows)


def _spin(audit):
    masses = _answers(audit, "sample_plate_g")
    if masses:
        keys = ("sample_plate_g", "counterweight_g")
        if any(not all(k in r["answers"] for k in keys) for r in masses):
            raise MissingObservation("Missing paired counterweight measurement")
        pairs = [{k: r["answers"][k] for k in keys} for r in masses]
        audit.compare("weighings", pairs, masses)
        diffs = [abs(Decimal(str(v[keys[0]])) - Decimal(str(v[keys[1]]))) for v in pairs]
        if len(pairs) > 3 or any(d <= 2 for d in diffs[:-1]):
            raise ValueError("Weighing sequence violates balance decision")
        if diffs[-1] > 2:
            if len(diffs) != 3:
                raise MissingObservation("Balance branch is unresolved")
            for key, value in (("spin", None), ("readings", {}), ("mean", None), ("wavelength_nm", 492)):
                audit.compare(key, value, masses)
            forbidden = audit.events("reader_measurement") + audit.events("instrument.measurement") + [
                r for r in audit.events("instrument.operation.started") if r.get("operation") == "configure and spin to standstill"]
            if forbidden:
                audit.note("stop", "failed", "Observed spin or read despite third failed weighing", forbidden)
            return
    else:
        audit.note("weighings", "unverified", "Missing accepted weight pairs")
    audit.note("spin", "unverified", "Run-specific centrifuge settings are absent from A15 operation records")
    _mean(audit)


def _curve(audit, barcode):
    a, b = ordered_reads(measurements(audit, 2))
    rows = [a["row"], b["row"]]
    if (datetime.fromisoformat(b["at"]) - datetime.fromisoformat(a["at"])).total_seconds() < 120:
        audit.note("read_interval", "failed", "Read starts are less than 120 seconds apart", rows)
    choices = _answers(audit, "read")
    if len(choices) > 1:
        raise MissingObservation("Ambiguous operator read selection")
    audit.compare("raw", {"A": a["readings"], "B": b["readings"]}, rows)
    if not barcode:
        return
    difference = _read_difference(a["readings"], b["readings"], CURVE_LAYOUT)
    audit.compare("read_difference_pct", None if difference is None else float(difference), rows)
    if difference is None:
        raise MissingObservation("Zero standard mean prevents independent read selection")
    if difference > 5 and not choices:
        raise MissingObservation("Disagreeing reads require an accepted operator A/B selection")
    expected = standard_curve_result(barcode, a["readings"], b["readings"], CURVE_LAYOUT, protocol="L3",
                                     agreement_limit_pct=5, cv_limit_pct=20,
                                     read_choice=choices[0]["answers"]["read"] if choices else None)
    for field in ("used", "blank", "fit", "samples"):
        audit.compare(field, expected[field], rows + choices)


def _manual(audit):
    requests = _answers(audit, "read_mode")
    if not requests:
        raise MissingObservation("Missing accepted read request")
    request = requests[0]
    for field in ("read_mode", "initials"):
        audit.compare(field, request["answers"][field], [request])
    mode = request["answers"]["read_mode"]
    if mode not in ("full plate", "columns 1-6"):
        raise ValueError("Unsupported operator read mode")
    lids = _answers(audit, "lid_removed")
    stopped = len(lids) == 3 and all(r["answers"]["lid_removed"] is False for r in lids)
    accepted = audit.events("operator_answer_accepted")
    steps = audit.result.get("operator_steps", [])
    if len(accepted) > len(steps):
        audit.note("operator_steps.answers", "failed", "Reported fewer pauses than accepted answers", accepted)
    if len(accepted) == len(steps):
        audit.compare("operator_steps.answers", [r["answers"] for r in accepted], accepted,
                      actual=[step.get("answer") for step in steps])
    if not stopped and "stopped" in audit.result:
        audit.note("stop", "failed" if any(r["answers"]["lid_removed"] is True for r in lids) else "unverified",
                   "Reported stop lacks three independently observed negative lid answers", lids)
    check_operator_steps(audit, accepted)
    check_carrier(audit, stopped)
    if stopped:
        for key, value in (("stopped", "lid"), ("readings", {}), ("mean", None), ("spill", None),
                           ("carrier", []), ("carrier_retracted", True), ("wavelength_nm", 492)):
            audit.compare(key, value, lids)
        if audit.events("reader_measurement") or audit.events("instrument.measurement"):
            audit.note("stop", "failed", "Observed a read after three negative lid responses")
    else:
        if not lids or not any(r["answers"]["lid_removed"] is True for r in lids):
            audit.note("lid_removed", "unverified", "Missing affirmative lid confirmation")
        spills = _answers(audit, "spill")
        if spills:
            audit.compare("spill", any(r["answers"]["spill"] for r in spills), spills)
        else:
            audit.note("spill", "unverified", "Missing accepted unload answer")
        carrier = [r for r in audit.events("workcell.resources.observed") if "reader.carrier" in r.get("resources", {})]
        if carrier:
            last = max(carrier, key=lambda r: datetime.fromisoformat(r["timestamp"]))
            audit.compare("carrier_retracted", last["resources"]["reader.carrier"] == "retracted", [last])
        _mean(audit, WELLS if mode == "full plate" else [w for w in WELLS if int(w[1:]) <= 6])


def check_advanced(level, audit):
    if level in (4, 6, 7):
        check_workcell(level, audit)
        return
    try:
        barcode, _ = audit.barcode()
    except MissingObservation as error:
        audit.note("plate", "unverified", str(error))
        barcode = None
    if level == 2:
        _spin(audit)
    elif level == 3:
        _curve(audit, barcode)
    elif level == 5:
        _manual(audit)
