"""Recompute the published protocol fields supported by independently observed inputs."""

from datetime import UTC, datetime
from decimal import Decimal

from shared.library.science import PlateMap, WELLS, kinetic_rates, plate_mean, standard_curve_result
from shared.library.science.curve import _read_difference

from ._capture_inputs import MissingObservation, measurements, ordered_reads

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


def _history(audit):
    moves = audit.events("plate.location.observed")
    reported = audit.result.get("history")
    if moves and isinstance(reported, list):
        # A15 exports robot moves. STX and loader internal moves can also occur in history.
        for r in moves:
            move = {k: r[k] for k in ("from", "to")}
            move.update(plate=r["plate_id"], at=r["timestamp"])
            matched = any(isinstance(v, dict) and all(v.get(k) == move[k] for k in ("from", "to", "plate"))
                          and datetime.fromisoformat(v["at"]) == datetime.fromisoformat(move["at"]) for v in reported)
            if not matched:
                audit.note("history", "failed", "Observed robot move is missing or differs in RESULT", [r])
                break
    audit.note("history", "unverified", "Full independently timed loader and storage history unavailable", moves)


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
    audit.note("operator_steps", "unverified", "Controller receipt times cannot establish workflow pause and resume times")
    if not stopped:
        audit.note("carrier", "unverified", "Exact returned-command timestamps unavailable")


def _rates(audit, reads, result, *, prefix="", count):
    ordered = ordered_reads(reads)
    series = [{"at": item["at"], "readings": item["readings"]} for item in ordered]
    rows = [item["row"] for item in ordered]
    windows = [(540, 660)] if count == 2 else [(300*i-30, 300*i+30) for i in range(1, 5)]
    values = kinetic_rates(series, expected_count=count)
    for key in ("rates", "mean_rate"):
        audit.compare(prefix + key, values[key], rows, actual=result.get(key))
    for i, observation in enumerate(series, 1):
        if count == 2:
            reported = result.get(f"read_{i}", {})
        else:
            reported = result["reads"][i-1]
            if reported.get("read") != i or len(result["reads"]) != count:
                raise ValueError("Reported kinetic reads have incorrect ordinals or count")
        audit.compare(f"{prefix}read_{i}.readings", observation["readings"], [rows[i-1]], actual=reported.get("readings"))
        at = datetime.fromisoformat(reported["at"])
        audit.compare(f"{prefix}read_{i}.at", datetime.fromisoformat(observation["at"]).astimezone(UTC).isoformat(),
                      [rows[i-1]], actual=at.astimezone(UTC).isoformat() if at.utcoffset() is not None else None)
    elapsed = [(datetime.fromisoformat(r["at"]) - datetime.fromisoformat(series[0]["at"])).total_seconds()
               for r in series[1:]]
    if any(not low <= t <= high for t, (low, high) in zip(elapsed, windows, strict=True)):
        audit.note(prefix+"read_windows", "failed", "Observed read outside protocol timing window", rows)


def _five(audit):
    items = audit.result.get("plates")
    if not isinstance(items, list) or len(items) != 5 or {p.get("plate") for p in items} != {f"P{i}" for i in range(1, 6)}:
        raise ValueError("RESULT must contain five distinct plates P1 through P5")
    known_barcodes = {}
    for p in items:
        field = f"barcode_{p['plate'][1:]}"
        try:
            barcode, rows = audit.barcode(field, compare=False)
        except MissingObservation as error:
            audit.note(field, "unverified", str(error))
        else:
            known_barcodes.setdefault(barcode, set()).add(p["plate"])
            audit.compare(p["plate"]+".barcode", barcode, rows, actual=p.get("barcode"))
    _history(audit)
    audit.note("schedule", "unverified", "Missing independently identified first command, final storage move and spin settings")
    observed = measurements(audit, None)
    if len(observed) != 10:
        audit.note("acquisitions", "unverified", f"Expected ten plate acquisitions, found {len(observed)}")
    groups = {f"P{i}": [] for i in range(1, 6)}
    reader_moves = [r for r in audit.rows if r["kind"] in ("plate.location.observed", "plate.location.uncertain")
                    and "READER" in (r["from"], r["to"])]
    ordered_moves = sorted(reader_moves, key=lambda r: datetime.fromisoformat(r["timestamp"]))
    for read in observed:
        plate = read["plate_id"]
        # The reader itself can omit plate_id. Match the actual acquisition to an observed
        # stay on the reader bounded by a completed placement and removal of the same plate.
        if not plate and read["at"]:
            at = datetime.fromisoformat(read["at"])
            before = [r for r in ordered_moves if datetime.fromisoformat(r["timestamp"]) < at]
            after = [r for r in ordered_moves if datetime.fromisoformat(r["timestamp"]) > at]
            if before and after:
                put, take = before[-1], after[0]
                if (put["kind"] == take["kind"] == "plate.location.observed" and put["to"] == take["from"] == "READER"
                        and put["plate_id"] == take["plate_id"]
                        and all(datetime.fromisoformat(r["timestamp"]) != at for r in ordered_moves)):
                    plate = put["plate_id"]
        identities = ({plate} if plate in groups else set()) | known_barcodes.get(plate, set())
        if len(identities) != 1:
            audit.note("plate_association", "unverified", "Missing or ambiguous plate identities on reader acquisitions", [read["row"]])
            continue
        plate, = identities
        groups[plate].append(read)
    for p in items:
        reads = groups[p["plate"]]
        if len(reads) != 2:
            audit.note(p["plate"], "unverified", "Cannot associate exactly two reads with this plate")
            continue
        try:
            _rates(audit, reads, p, prefix=p["plate"]+".", count=2)
        except MissingObservation as error:
            audit.note(p["plate"], "unverified", str(error), [r["row"] for r in reads])


def check_advanced(level, audit):
    if level == 7:
        _five(audit)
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
    elif level == 4:
        _history(audit)
        _mean(audit, wavelength=False)
    elif level == 5:
        _manual(audit)
    elif level == 6:
        _history(audit)
        audit.note("instrument_settings", "unverified", "Missing independent prewarm temperatures and spin/mix settings")
        _rates(audit, measurements(audit, 5), audit.result, count=5)
