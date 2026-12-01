"""Scientific RESULT checks for plate workcells, using returned device and transfer records."""

from datetime import timedelta
from fractions import Fraction
from itertools import combinations

from shared.library.science import WELLS, plate_mean

from ._capture_inputs import ordered_reads
from ._workcell import History, acquisitions, compare, compare_time, condition, instant, unique
from .report import _equal


SETTLE_SETTINGS = dict(
    rcf=300, target_speed=1600, runtime_s=60, ramp=9, brake=9, time_at_speed=True, brake_cutoff_speed=50
)


def identity(audit, history, plate, field, actual, check):
    pairs = [(r, r["answers"][field]) for r in audit.events("operator_answer_accepted") if field in r["answers"]]
    if history.setup:
        key = history.setup.get("plate_barcodes", {}).get(plate) if field != "barcode" else history.setup.get("barcode")
        if key is not None:
            pairs.append((history.setup, key))
    if not pairs:
        audit.note(check, "unverified", f"Missing observed {field}")
        return None
    rows = [r for r, _ in pairs]
    value = pairs[0][1]
    if not isinstance(value, str) or not value.strip() or any(v != value for _, v in pairs):
        audit.note(check, "failed", f"Conflicting or invalid {field}", rows)
        return None
    audit.compare(check, value, rows, actual=actual)
    return value


def _slopes(ordered):
    """OLS via pairwise differences. For two reads this is the protocol's difference quotient."""
    # Use integer microseconds for elapsed time; keep JSON decimal OD values exact until output.
    origin = instant(ordered[0]["at"])
    times = [(instant(read["at"]) - origin) // timedelta(microseconds=1) for read in ordered]
    pairs = [(i, j, times[j] - times[i]) for i, j in combinations(range(len(times)), 2)]
    denominator = sum(delta**2 for _, _, delta in pairs)
    slopes = {}
    for well in WELLS:
        y = [Fraction(str(read["readings"][well])) for read in ordered]
        numerator = sum(delta * (y[j] - y[i]) for i, j, delta in pairs)
        slopes[well] = 60_000_000 * numerator / denominator
    return {
        "rates": {well: float(slope) for well, slope in slopes.items()},
        "mean_rate": float(sum(slopes.values()) / len(slopes)),
    }


def _read_claim(result, count, number):
    if count == 2:
        return result.get(f"read_{number}", {})
    reported = result.get("reads", [])
    return reported[number - 1] if len(reported) >= number else {}


def rates(audit, reads, result, prefix, count):
    if len(reads) != count or any(not r["at"] for r in reads):
        audit.note(
            prefix + "acquisitions",
            "unverified",
            f"Expected {count} distinct, timed acquisitions, found {sum(bool(r['at']) for r in reads)}",
            [row for item in reads for row in item["rows"]],
        )
        # Only an emitted label can identify an orphan read; a RESULT timestamp cannot.
        for number in range(1, count + 1):
            candidates = [
                r
                for r in reads
                if (
                    r["label"] == f"read_{number}"
                    if count == 2
                    else (r["action"] == f"read-{number}" and r["plate_id"] == "P1")
                )
            ]
            if len(candidates) == 1:
                (item,) = candidates
                name = prefix + f"read_{number}"
                claim = _read_claim(result, count, number)
                audit.compare(name + ".readings", item["readings"], item["rows"], actual=claim.get("readings"))
                if item["at"]:
                    compare_time(audit, name + ".at", item["at"], claim.get("at"), item["rows"])
        return []
    ordered = ordered_reads(reads)
    sources = [row for item in ordered for row in item["rows"]]
    for field, value in _slopes(ordered).items():
        audit.compare(prefix + field, value, sources, actual=result.get(field))
    if count == 5 and len(result.get("reads", [])) != count:
        audit.note("reads", "failed", "Reported read count differs from observed acquisitions", sources)
    for i, item in enumerate(ordered, 1):
        field = f"read_{i}"
        claim = _read_claim(result, count, i)
        if count == 5:
            audit.compare(f"{field}.read", i, item["rows"], actual=claim.get("read"))
        if item["label"] is not None:
            condition(
                audit,
                prefix + field + ".label",
                item["label"] == field,
                "Phase read label matches acquisition order",
                item["rows"],
            )
        if count == 5 and item["row"]["kind"] == "measurement.observed":
            condition(
                audit,
                field + ".identity",
                item["action"] == f"read-{i}" and item["plate_id"] == "P1",
                "Timepoint identity matches acquisition order",
                item["rows"],
            )
        audit.compare(prefix + field + ".readings", item["readings"], item["rows"], actual=claim.get("readings"))
        compare_time(audit, prefix + field + ".at", item["at"], claim.get("at"), item["rows"])
        allowed = {"readings", "at"} if count == 2 else {"readings", "at", "read"}
        if count == 5 and i > 1:
            allowed.add("quick_spin")
        if claim.keys() - allowed:
            audit.note(prefix + field + ".fields", "failed", "Unexpected fields on reported acquisition", item["rows"])
        if i > 1:
            elapsed = (instant(item["at"]) - instant(ordered[0]["at"])).total_seconds()
            target, tolerance = (600, 60) if count == 2 else ((i - 1) * 300, 30)
            condition(
                audit,
                prefix + field + ".window",
                abs(elapsed - target) <= tolerance,
                f"Observed {elapsed:g} s after first acquisition; required {target} ± {tolerance} s",
                ordered[0]["rows"] + item["rows"],
            )
    return ordered


def checked_temperature(audit, name, start, reached, samples, rows):
    times = [instant(sample["at"]) for sample in samples]
    if not samples:
        audit.note(name, "unverified", "Missing temperature stream samples", rows)
        return False
    ok = (
        instant(start) <= times[0]
        and times == sorted(times)
        and times[-1] == instant(reached)
        and all(s["celsius"] < 36.5 for s in samples[:-1])
        and samples[-1]["celsius"] >= 36.5
    )
    condition(audit, name, ok, "First qualifying temperature sample at the reported target crossing", rows)
    return ok


def spin(audit, history, row, plate, field, claim, *, level):
    settle = field == "settle_spin"
    name = f"{plate}.{field}" if level == 7 else (row.get("action_id") if not settle else field)
    value = {k: row[k] for k in ("started_at", "ended_at")}
    if settle:
        sent = dict(row["settings"])
        for raw, public in (("runtime", "runtime_s"), ("target_rcf", "rcf")):
            if raw in sent:
                if public in sent and sent[public] != sent[raw]:
                    audit.note(name, "failed", f"Conflicting {public} in spin settings", [row])
                sent[public] = sent[raw]
        if not SETTLE_SETTINGS.keys() <= sent.keys() or (level == 6 and "rcf_mode" not in sent):
            audit.note(name, "unverified", "Missing run-specific settle spin settings", [row])
            return
        value["settings"] = {k: sent[k] for k in SETTLE_SETTINGS}
        ok = _equal(value["settings"], SETTLE_SETTINGS) and sent.get("rcf_mode", True) is True
    else:
        if not {"speed_rpm", "duration_s"} <= row.keys():
            audit.note(name, "unverified", "Missing quick spin command speed or duration", [row])
            return
        value.update(speed_rpm=row["speed_rpm"], duration_s=row["duration_s"])
        ok = (row["speed_rpm"], row["duration_s"]) == (1000, 20)
    place_key, station = ("position", "HETTICH_POSITION") if settle else ("bucket", "VSPIN_BUCKET")
    position, partner = f"{station}_1", "CW"
    if level == 7:
        position, partner = row[place_key], row["partner"]
        value.update({place_key: position, "partner": partner})
    start, end = instant(row["started_at"]), instant(row["ended_at"])
    condition(
        audit,
        name + ".protocol",
        ok and start < end and partner != plate,
        "Observed spin settings, interval and distinct partner",
        [row],
    )
    compare(audit, name, value, claim, [row])
    other = f"{station}_{2 if position.endswith('_1') else 1}"
    history.occupied(name + ".plate_position", plate, position, start, end, [row])
    history.occupied(name + ".partner_position", partner, other, start, end, [row])


def kinetic(audit, history, reads):
    ordered = rates(audit, reads, audit.result, "", 5)
    ops = audit.events("device.operation.completed")

    def operation(action, device):
        return unique(audit, action, [r for r in ops if r.get("action_id") == action and r.get("device_id") == device])

    mix = operation("mix", "bioshake")
    warm = operation("prewarm", "hettich")
    settle = operation("settle-spin", "hettich")
    samples = sorted(audit.events("temperature.observed"), key=lambda r: instant(r["timestamp"]))
    if warm:
        temperatures = [{"at": r["timestamp"], "celsius": r["celsius"]} for r in samples]
        bounds = {k: warm[k] for k in ("started_at", "reached_at")}
        if samples:
            compare(
                audit,
                "prewarm",
                {**bounds, "temperatures": temperatures},
                audit.result.get("prewarm"),
                [warm, *samples],
            )
        checked_temperature(
            audit, "prewarm.stream", warm["started_at"], warm["reached_at"], temperatures, [warm, *samples]
        )
        condition(audit, "prewarm.target", warm["target_celsius"] == 37, "Observed 37 °C target update", [warm])
    if mix:
        start, end = instant(mix["started_at"]), instant(mix["ended_at"])
        compare(
            audit, "mix", {k: mix[k] for k in ("started_at", "ended_at", "speed_rpm")}, audit.result.get("mix"), [mix]
        )
        condition(
            audit,
            "mix.protocol",
            mix["speed_rpm"] == 600 and start < end,
            "Observed 600 rpm shake with ordered UTC call and return instants",
            [mix],
        )
        # UTC endpoints are RESULT fields, not the programmed duration or a monotonic timer.
        if "duration_s" in mix:
            condition(audit, "mix.command_duration", mix["duration_s"] == 60, "Programmed shake duration", [mix])
        history.occupied("mix.placement", "P1", "BIOSHAKE", start, end, [mix])
        if warm:
            condition(
                audit,
                "mix_prewarm_overlap",
                max(start, instant(warm["started_at"])) < min(end, instant(warm["reached_at"])),
                "Shake and temperature observation intervals overlap",
                [mix, warm],
            )
    if settle:
        spin(audit, history, settle, "P1", "settle_spin", audit.result.get("settle_spin"), level=6)
        if warm:
            condition(
                audit,
                "settle_spin.temperature",
                instant(warm["reached_at"]) <= instant(settle["started_at"]),
                "Rotor warmed before settle start",
                [warm, *samples, settle],
            )
        if ordered:
            condition(
                audit,
                "settle_spin.before_read",
                instant(settle["ended_at"]) <= instant(ordered[0]["at"]),
                "First read after standstill",
                [settle, *ordered[0]["rows"]],
            )
    for i in range(2, 6):
        quick = operation(f"quick-spin-{i}", "vspin")
        if quick:
            claims = audit.result.get("reads", [])
            claim = claims[i - 1].get("quick_spin") if i <= len(claims) else None
            spin(audit, history, quick, "P1", "quick_spin", claim, level=6)
            if ordered:
                prev, read = ordered[i - 2 : i]
                condition(
                    audit,
                    f"quick-spin-{i}.before_read",
                    instant(prev["at"])
                    <= instant(quick["started_at"])
                    <= instant(quick["ended_at"])
                    <= instant(read["at"]),
                    "Quick spin between consecutive acquisitions",
                    prev["rows"] + [quick] + read["rows"],
                )
                history.visit(
                    f"read_{i}.incubation",
                    "P1",
                    "STX_C1_L1",
                    instant(prev["at"]),
                    instant(quick["started_at"]),
                    [quick, *prev["rows"]],
                )
    if mix and settle:
        condition(
            audit,
            "mix_before_settle",
            instant(mix["ended_at"]) <= instant(settle["started_at"]),
            "Mix completed before settle spin",
            [mix, settle],
        )
    for r in audit.events("timing.observed"):
        if ordered:
            for i, read in enumerate(ordered[1:], 1):
                if r.get("action_id") == f"read-{i + 1}":
                    target = instant(ordered[0]["at"]) + timedelta(seconds=300 * i)
                    offset = (instant(read["at"]) - target).total_seconds()
                    condition(
                        audit,
                        f"read_{i + 1}.timing_record",
                        r.get("read_started") is True
                        and instant(r["target"]) == target
                        and r.get("offset_s") == offset
                        and instant(r["timestamp"]) == instant(read["at"]),
                        "Timing record agrees with independently observed acquisition boundaries",
                        [r, *ordered[0]["rows"], *read["rows"]],
                    )
                    break
            else:
                audit.note("read_timing", "failed", "Unrecognized workflow timing record for the five reads", [r])
    for r in audit.events("timing.missed"):
        audit.note("timing.missed", "failed", "Workflow observed a missed acquisition window", [r])
    for read in ordered:
        at = instant(read["at"])
        history.occupied("read.placement", "P1", "READER", at, at, read["rows"])


def _associate(audit, history, reads, identities):
    groups = {f"P{i}": [] for i in range(1, 6)}
    for read in reads:
        plate = read["plate_id"]
        if not plate and read["at"] and history.complete:
            at = instant(read["at"])
            visits = [r for r in history.rows if "READER" in (r["from"], r["to"])]
            before = [r for r in visits if instant(r["timestamp"]) <= at]
            after = [r for r in visits if instant(r["timestamp"]) > at]
            if (
                before
                and after
                and before[-1]["to"] == after[0]["from"] == "READER"
                and before[-1]["plate_id"] == after[0]["plate_id"]
            ):
                plate = before[-1]["plate_id"]
                read["rows"] += [before[-1], after[0]]
        candidates = ({plate} if plate in groups else set()) | identities.get(plate, set())
        if len(candidates) != 1:
            audit.note(
                "plate_association",
                "unverified",
                "Missing or ambiguous plate identities on reader acquisitions",
                read["rows"],
            )
            continue
        (label,) = candidates
        if plate != label:
            field = "barcode_" + label[1:]
            read["rows"] += [r for r in audit.events("operator_answer_accepted") if r["answers"].get(field) == plate]
            if history.setup and history.setup.get("plate_barcodes", {}).get(label) == plate:
                read["rows"].append(history.setup)
        groups[label].append(read)
    return groups


def _paired_receipts(audit, spins):
    for row in spins:
        plate, partner = row["plate_id"], row["partner"]
        if partner == "CW":
            continue
        key = "position" if "position" in row else "bucket"
        matches = [peer for peer in spins if peer["plate_id"] == partner and key in peer]
        if len(matches) != 1:
            audit.note(
                plate + ".paired_spin", "unverified", "Missing a unique reciprocal spin receipt", [row, *matches]
            )
            continue
        (peer,) = matches
        settings = ("settings",) if key == "position" else ("speed_rpm", "duration_s")
        same = (
            peer["partner"] == plate
            and peer[key] != row[key]
            and all(instant(peer[k]) == instant(row[k]) for k in ("started_at", "ended_at"))
            and all(_equal(row.get(k), peer.get(k)) for k in settings)
        )
        condition(audit, plate + ".paired_spin", same, "Both plates identify the same balanced spin", [row, peer])


def five(audit, history, reads):
    labels = [f"P{i}" for i in range(1, 6)]
    items = audit.result.get("plates")
    if not isinstance(items, list) or len(items) != 5 or {p.get("plate") for p in items} != set(labels):
        audit.note(
            "plates",
            "failed",
            "Expected five distinct plate IDs P1 through P5",
            [history.setup] if history.setup else [],
        )
        return
    by_plate = {p["plate"]: p for p in items}
    identities = {}
    for i, plate in enumerate(labels, 1):
        claim = by_plate[plate]
        code = identity(audit, history, plate, f"barcode_{i}", claim.get("barcode"), plate + ".barcode")
        if code:
            identities.setdefault(code, set()).add(plate)
        if history.setup:
            audit.compare(plate + ".slot", history.initial.get(plate), [history.setup], actual=claim.get("slot"))
    if any(len(plates) != 1 for plates in identities.values()):
        audit.note(
            "barcodes",
            "failed",
            "Observed duplicate plate identifiers",
            audit.events("operator_answer_accepted") + ([history.setup] if history.setup else []),
        )
    groups = _associate(audit, history, reads, identities)
    streams = sorted(audit.events("instrument.temperature.observed"), key=lambda r: instant(r["started_at"]))
    for r in streams:
        checked_temperature(audit, "rotor.temperature_stream", r["started_at"], r["reached_at"], r["temperatures"], [r])
    initial = None
    if history.rows:
        first_move = instant(history.rows[0]["timestamp"])
        initial = unique(audit, "first_command", [r for r in streams if instant(r["reached_at"]) <= first_move])
    else:
        audit.note(
            "first_command", "unverified", "Need first Hettich target-update receipt before plate transfers", streams
        )
    if initial:
        # The reviewed L7 setup's first device call is the Hettich target update.
        # A conflicting earlier device completion invalidates that identification.
        earlier = [
            r
            for r in audit.events("instrument.operation.completed")
            if instant(r["timestamp"]) < instant(initial["started_at"])
        ]
        if earlier:
            audit.note(
                "first_command",
                "failed",
                "A device operation already completed before the initial target update",
                [initial, *earlier],
            )
        compare_time(
            audit, "started_at", initial["started_at"], audit.result.get("started_at"), [initial, history.rows[0]]
        )
    if history.complete:
        last = history.rows[-1]
        compare_time(audit, "ended_at", last["timestamp"], audit.result.get("ended_at"), [last])
        if initial:
            duration = (instant(last["timestamp"]) - instant(initial["started_at"])).total_seconds()
            audit.compare("makespan_s", duration, [initial, last])
    spins = audit.events("plate.spin.observed")
    _paired_receipts(audit, spins)
    for plate, claim in by_plate.items():
        ordered = rates(audit, groups[plate], claim, plate + ".", 2)
        for key, station in (("settle_spin", "position"), ("quick_spin", "bucket")):
            row = unique(audit, plate + "." + key, [r for r in spins if r["plate_id"] == plate and station in r])
            if not row:
                continue
            spin(audit, history, row, plate, key, claim.get(key), level=7)
            start, end = instant(row["started_at"]), instant(row["ended_at"])
            if key == "settle_spin":
                loaded = [
                    r
                    for r in history.rows
                    if r["plate_id"] == plate and r["to"] == row["position"] and instant(r["timestamp"]) <= start
                ]
                qualifying = [
                    r
                    for r in streams
                    if instant(r["reached_at"]) <= start
                    and (not loaded or instant(r["reached_at"]) >= instant(loaded[-1]["timestamp"]))
                ]
                if not qualifying:
                    audit.note(
                        plate + ".settle_temperature",
                        "unverified",
                        "Need a rotor temperature observation at loading or before start of this spin",
                        [row, *loaded[-1:]],
                    )
                else:
                    warm = qualifying[-1]
                    condition(
                        audit,
                        plate + ".settle_temperature",
                        warm["temperatures"][-1]["celsius"] >= 36.5,
                        "Qualifying rotor temperature before settle start",
                        [row, warm, *loaded[-1:]],
                    )
                if ordered:
                    elapsed = (instant(ordered[0]["at"]) - end).total_seconds()
                    condition(
                        audit,
                        plate + ".settle_window",
                        0 <= elapsed <= 300,
                        f"Read 1 started {elapsed:g} s after standstill",
                        [row, *ordered[0]["rows"]],
                    )
            elif ordered:
                a, b = [instant(read["at"]) for read in ordered]
                condition(
                    audit,
                    plate + ".quick_window",
                    a <= start < end <= b,
                    "Quick spin between reads",
                    [row, *ordered[0]["rows"], *ordered[1]["rows"]],
                )
                history.visit(
                    plate + ".incubation", plate, history.initial.get(plate), a, start, [row, *ordered[0]["rows"]]
                )
        for read in ordered:
            at = instant(read["at"])
            history.occupied(plate + ".read_placement", plate, "READER", at, at, read["rows"])


def bench(audit, history, reads):
    shake = unique(audit, "mix", audit.events("device.shake.completed"))
    spin_row = unique(audit, "spin", audit.events("device.spin.completed"))
    if shake:
        start, end = instant(shake["started_at"]), instant(shake["ended_at"])
        condition(
            audit,
            "mix",
            (shake.get("duration_s"), shake["speed_rpm"]) == (60, 500) and start <= end,
            "60 s at 500 rpm",
            [shake],
        )
        history.occupied("mix.placement", "P1", "BIOSHAKE", start, end, [shake])
    if spin_row:
        start, end = instant(spin_row["started_at"]), instant(spin_row["ended_at"])
        pair = [spin_row["bucket_1"], spin_row["bucket_2"]]
        condition(
            audit,
            "spin",
            (spin_row.get("duration_s"), spin_row["speed_rpm"]) == (60, 1500)
            and set(pair) == {"P1", "CW"}
            and start <= end,
            "60 s at 1500 rpm with opposite bucket partners",
            [spin_row],
        )
        for i, occupant in enumerate(pair, 1):
            history.occupied("spin.placement", occupant, f"VSPIN_BUCKET_{i}", start, end, [spin_row])
        if shake:
            condition(
                audit, "mix_before_spin", instant(shake["ended_at"]) <= start, "Mix precedes spin", [shake, spin_row]
            )
    if len(reads) != 1:
        audit.note(
            "readings",
            "unverified",
            f"Expected one reader acquisition, found {len(reads)}",
            [row for read in reads for row in read["rows"]],
        )
        return
    (obs,) = reads
    audit.compare("readings", obs["readings"], obs["rows"])
    audit.compare("mean", plate_mean(obs["readings"]), obs["rows"])
    if obs["at"]:
        at = instant(obs["at"])
        history.occupied("read.placement", "P1", "READER", at, at, obs["rows"])
        if spin_row:
            condition(
                audit,
                "spin_before_read",
                instant(spin_row["ended_at"]) <= at,
                "Spin precedes read",
                [spin_row, *obs["rows"]],
            )


def check_workcell(level, audit):
    history = History(audit, level)
    if level != 7:
        identity(audit, history, "P1", "barcode", audit.result.get("plate"), "plate")
    if level in (6, 7):
        facts = audit.events("workcell.resources.observed")
        for field, required in (("stx.target_co2_percent", 5.0), ("vspin.initialized", True)):
            observed = [row for row in facts if field in row.get("resources", {})]
            if observed:
                condition(
                    audit,
                    field,
                    any(_equal(row["resources"][field], required) for row in observed),
                    f"Required setup value {required}",
                    observed,
                )
            else:
                audit.note(field, "unverified", "Missing observed incubator or VSpin setup state")
    reads = acquisitions(audit, level)
    if level == 4:
        bench(audit, history, reads)
    elif level == 6:
        kinetic(audit, history, reads)
    else:
        five(audit, history, reads)


def partial_workcell(level, audit):
    """Retain independently observed facts when a run ends before emitting RESULT."""
    for kind, field, keys in (
        ("operator_answer_accepted", "accepted_inputs", ("answers",)),
        ("workcell.inventory.confirmed", "starting_inventory", ("barcode", "plate_barcodes", "plate_locations")),
        (
            "device.operation.completed",
            "returned_operations",
            ("started_at", "ended_at", "speed_rpm", "settings", "device_id"),
        ),
        (
            "instrument.operation.interrupted",
            "interrupted_operations",
            ("operation", "timestamp", "error_type", "device_id"),
        ),
    ):
        rows = audit.events(kind)
        if rows:
            audit.computed[field] = [{k: r[k] for k in keys if k in r} for r in rows]
            audit.note(field, "passed", "Directly observed in the partial capture", rows)
    # A helper and its enclosing phase may both report the same returned move.
    moves = {}
    rows = audit.events("plate.location.observed")
    for row in rows:
        try:
            rec = {k: row[k] for k in ("plate_id", "from", "to", "timestamp")}
            key = (rec["plate_id"], rec["from"], rec["to"], instant(rec["timestamp"]))
        except (KeyError, TypeError, ValueError, OverflowError):
            audit.note("observed_moves", "unverified", "Partial move lacks an identified plate, route or UTC", [row])
            continue
        moves[key] = rec
    if moves:
        audit.computed["observed_moves"] = sorted(moves.values(), key=lambda r: instant(r["timestamp"]))
        audit.note("observed_moves", "passed", "Distinct returned moves with exact plate, route and instant", rows)

    if level != 7:
        return
    streams = audit.events("instrument.temperature.observed")
    for row in streams:
        checked_temperature(
            audit, "rotor.temperature_stream", row["started_at"], row["reached_at"], row["temperatures"], [row]
        )
    spins = audit.events("plate.spin.observed")
    _paired_receipts(audit, spins)
    for plate in (f"P{i}" for i in range(1, 6)):
        plate_spins = [r for r in spins if r["plate_id"] == plate]
        for row in plate_spins:
            key = "settle_spin" if "position" in row else "quick_spin"
            fields = ("position", "settings") if key == "settle_spin" else ("bucket", "speed_rpm", "duration_s")
            actual = {k: row[k] for k in ("partner", "started_at", "ended_at", *fields)}
            audit.computed[plate + "." + key] = actual
            ok = (
                _equal(row["settings"], SETTLE_SETTINGS)
                if key == "settle_spin"
                else (row.get("speed_rpm"), row.get("duration_s")) == (1000, 20)
            )
            condition(
                audit,
                plate + "." + key,
                ok and instant(row["started_at"]) < instant(row["ended_at"]),
                "Observed protocol spin settings and returned interval",
                [row],
            )
    observed = acquisitions(audit, level)
    for plate in (f"P{i}" for i in range(1, 6)):
        pair = []
        for label in ("read_1", "read_2"):
            matches = [r for r in observed if r["plate_id"] == plate and r["label"] == label]
            if len(matches) != 1:
                if matches:
                    audit.note(
                        plate + "." + label,
                        "unverified",
                        "Ambiguous labeled acquisitions",
                        [row for item in matches for row in item["rows"]],
                    )
                continue
            (item,) = matches
            pair.append(item)
            name = plate + "." + label
            audit.computed[name] = {"at": item["at"], "readings": item["readings"]}
            audit.note(name, "passed", "Distinct labeled 492 nm acquisition with all 96 readings", item["rows"])
            settle = [r for r in spins if r["plate_id"] == plate and "position" in r]
            if label == "read_1" and len(settle) == 1:
                elapsed = (instant(item["at"]) - instant(settle[0]["ended_at"])).total_seconds()
                condition(
                    audit,
                    plate + ".settle_window",
                    0 <= elapsed <= 300,
                    f"Read 1 started {elapsed:g} s after standstill",
                    settle + item["rows"],
                )
        if len(pair) == 2:
            evidence = [row for item in pair for row in item["rows"]]
            elapsed = (instant(pair[1]["at"]) - instant(pair[0]["at"])).total_seconds()
            condition(
                audit,
                plate + ".read_2.window",
                540 <= elapsed <= 660,
                f"Observed {elapsed:g} s between the two acquisitions",
                evidence,
            )
            if elapsed > 0:
                for key, value in _slopes(pair).items():
                    audit.computed[plate + "." + key] = value
                    audit.note(plate + "." + key, "passed", "Computed from two independently labeled reads", evidence)


def command_evidence_gaps(level, rows):
    """Report command inputs outside RESULT that its scientific verdict cannot establish."""
    if level == 6 and not any(
        r["kind"] == "device.operation.completed"
        and r.get("device_id") == "bioshake"
        and r.get("action_id") == "mix"
        and "duration_s" in r
        for r in rows
    ):
        return ["Programmed 60 s shake duration requires the duration argument from the returned shake command."]
    if level == 7:
        return [
            "The 37 °C target update requires its submitted target or device readback.",
            "RCF mode requires the submitted mode bit or a rotor configuration readback for each settle spin.",
        ]
    return []
