"""Reconstruct workcell history and acquisitions from A15's public observation rows."""

from collections import defaultdict
from datetime import UTC, datetime

from shared.library.science import WELLS

from ._capture_inputs import MissingObservation, _measurement
from .report import _equal


def instant(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        message = "Observation timestamp lacks timezone"
        raise ValueError(message)
    return dt.astimezone(UTC)


def normalized(value):
    """Compare equivalent UTC notation without changing numeric values or list order."""
    if isinstance(value, list):
        return [normalized(item) for item in value]
    if isinstance(value, dict):
        return {
            k: (instant(v).isoformat() if k in {"at", "started_at", "ended_at", "reached_at"} else normalized(v))
            for k, v in value.items()
        }
    return value


def compare(audit, name, observed, claimed, rows):
    try:
        actual = normalized(claimed)
    except (TypeError, ValueError, OverflowError):
        actual = claimed
    audit.compare(name, normalized(observed), rows, actual=actual)


def compare_time(audit, field, observed, claimed, rows):
    try:
        actual = instant(claimed).isoformat()
    except (ValueError, TypeError, OverflowError):
        actual = claimed
    audit.compare(field, instant(observed).isoformat(), rows, actual=actual)


def condition(audit, name, ok, reason, rows):
    audit.note(name, "passed" if ok else "failed", reason, rows)


def unique(audit, name, rows):
    if len(rows) == 1:
        return rows[0]
    audit.note(name, "unverified", f"Expected one independent record, found {len(rows)}", rows)
    return None


class History:
    def __init__(self, audit, level):
        self.audit = audit
        setup_kind = "operator.setup.confirmed" if level == 4 else "workcell.inventory.confirmed"
        self.setup = unique(audit, "initial_inventory", audit.events(setup_kind))
        self.initial = self.setup.get("placements", self.setup.get("plate_locations", {})) if self.setup else {}
        expected = (
            {**{f"P{i}": f"STX_C1_L{i}" for i in range(1, 6)}, "CW": "IN_1"}
            if level == 7
            else {"P1": "IN_1", "CW": "IN_2"}
        )
        self.moves = []
        self.rows = []
        self.complete = False
        if self.setup:
            condition(
                audit, "initial_inventory", self.initial == expected, "Protocol starting placements", [self.setup]
            )
        all_moves = audit.events("plate.location.observed")
        self.rows = [r for r in all_moves if r.get("emitted_kind") == "workcell.transfer.completed"]
        self.rows.sort(key=lambda r: instant(r["timestamp"]))
        self.moves = [
            {"plate": r["plate_id"], "from": r["from"], "to": r["to"], "at": r["timestamp"]} for r in self.rows
        ]
        starts = [r for r in audit.events("action.requested") if r.get("emitted_kind") == "workcell.transfer.started"]
        uncertain = [
            r
            for r in audit.rows
            if r["kind"] in {"workcell.transfer.uncertain", "plate.location.uncertain", "connection.stale"}
        ]
        start_ids = [(r.get("action_id"), r.get("plate_id")) for r in starts]
        end_ids = [(r.get("action_id"), r.get("plate_id")) for r in self.rows]
        by_move = {(r["plate_id"], r["from"], r["to"], instant(r["timestamp"])) for r in self.rows}
        helpers = [r for r in all_moves if r.get("emitted_kind") != "workcell.transfer.completed"]
        unmatched = [r for r in helpers if (r["plate_id"], r["from"], r["to"], instant(r["timestamp"])) not in by_move]
        sources = starts + all_moves + uncertain + ([self.setup] if self.setup else [])
        # Validate returned phase moves against helper receipts even on a partial capture.
        returned = {(r["action_id"], r["plate_id"]): r for r in self.rows}
        for helper in unmatched:
            phase = returned.get((helper.get("action_id"), helper.get("plate_id")))
            if phase:
                audit.note("history", "failed", "Helper and phase transfer receipts disagree", [helper, phase])
        declared = audit.result.get("history")
        if isinstance(declared, list):
            reported = normalized(declared)
            for row in all_moves:
                move = {"plate": row["plate_id"], "from": row["from"], "to": row["to"], "at": row["timestamp"]}
                if normalized(move) not in reported:
                    audit.note("history", "failed", "Observed transfer absent or changed in RESULT", [row])
                    break
        if (
            not self.setup
            or not self.moves
            or uncertain
            or unmatched
            or len(set(end_ids)) != len(end_ids)
            or set(start_ids) != set(end_ids)
            or len(starts) != len(self.rows)
        ):
            audit.note(
                "history",
                "unverified",
                "Need initial inventory and paired, unambiguous arm and internal move receipts",
                sources,
            )
            return
        if len({instant(r["timestamp"]) for r in self.rows}) != len(self.rows):
            audit.note("history", "unverified", "Equal completion instants leave move order ambiguous", self.rows)
            return
        for row in self.rows:
            pos = row.get("plate_locations", {})
            receipt = row.get("receipt")
            if (level in (4, 7) and receipt is None) or (level in (6, 7) and row["plate_id"] not in pos):
                audit.note("history", "unverified", "Missing returned receipt or post-transfer inventory", [row])
                return
            if (row["plate_id"] in pos and pos[row["plate_id"]] != row["to"]) or (
                receipt is not None
                and (
                    receipt.get("plate") != row["plate_id"]
                    or (receipt.get("from"), receipt.get("to")) != (row["from"], row["to"])
                    or instant(receipt["at"]) != instant(row["timestamp"])
                )
            ):
                audit.note(
                    "history", "failed", "Returned move conflicts with its receipt or post-transfer inventory", [row]
                )
                return
        for row in starts:
            end = returned[(row["action_id"], row["plate_id"])]
            if any(row[k] != end.get(k) for k in ("mover", "from", "to") if k in row):
                audit.note("history", "failed", "Returned transfer contradicts its reserved route", [row, end])
                return
        positions = dict(self.initial)
        for move in self.moves:
            if positions.get(move["plate"]) != move["from"] or move["to"] in positions.values():
                audit.note("history", "failed", "Observed transfer violates continuity or exclusive occupancy", sources)
                return
            positions[move["plate"]] = move["to"]
        expected_end = expected if level == 7 else {"P1": "OUT_1", "CW": "OUT_2"}
        condition(audit, "final_inventory", positions == expected_end, "Final placement of every plate", sources)
        compare(audit, "history", self.moves, audit.result.get("history"), sources)
        self.complete = True

    def occupied(self, name, plate, place, start, end, rows):
        """Check occupancy over the observed interval, including its initial placement receipt."""
        if not self.complete:
            return
        transitions = [r for r in self.rows if r["plate_id"] == plate]
        before = [r for r in transitions if instant(r["timestamp"]) <= start]
        inside = [r for r in transitions if start < instant(r["timestamp"]) < end]
        position = before[-1]["to"] if before else self.initial.get(plate)
        condition(
            self.audit,
            name,
            position == place and not inside,
            f"{plate} at {place} during operation",
            rows + (before[-1:] or [self.setup]) + inside,
        )

    def visit(self, name, plate, place, after, before, rows):
        if self.complete:
            visits = [
                r
                for r in self.rows
                if r["plate_id"] == plate and r["to"] == place and after <= instant(r["timestamp"]) <= before
            ]
            condition(
                self.audit, name, bool(visits), f"Observed return of {plate} to {place} between reads", rows + visits
            )


def acquisitions(audit, level):
    """Associate helper and phase by actual acquisition time. Count a physical read once."""
    phase_kind = {4: "device.read.completed", 6: "measurement.observed", 7: "plate.read.observed"}[level]
    phases = audit.events(phase_kind)
    helpers = audit.events("instrument.measurement") + audit.events("reader_measurement")
    streams = defaultdict(lambda: {"phase": [], "helper": []})
    for source, rows in (("phase", phases), ("helper", helpers)):
        for row in rows:
            at = row.get("at", row.get("started_at")) if source == "phase" else row.get("read_started_at")
            audit.input_rows = [row]
            try:
                item = _measurement(row, WELLS)
                when = instant(at) if at else None
            except MissingObservation as exc:
                audit.note("acquisition", "unverified", str(exc), [row])
                continue
            except (TypeError, ValueError, OverflowError) as exc:
                audit.note("acquisition", "failed", str(exc), [row])
                continue
            item.update(at=at, rows=[row], label=row.get("read"), action=row.get("action_id"))
            streams[when][source].append(item)
    reads = []
    for parts in streams.values():
        ps, hs = parts["phase"], parts["helper"]
        sources = [v["row"] for v in ps + hs]
        if len(ps) > 1 or len(hs) > 1:
            audit.note("acquisition", "unverified", "Ambiguous simultaneous reader records", sources)
            continue
        item = (ps or hs)[0]
        if ps and hs:
            helper = hs[0]
            link = item["row"].get("measurement_log_id")
            if (
                not _equal(item["readings"], helper["readings"])
                or item["wavelength_nm"] != helper["wavelength_nm"]
                or item["row"].get("device_id") not in (None, "reader", helper["row"].get("device_id"))
                or (link is not None and link != helper["row"].get("log_id"))
                or (helper["plate_id"] and item["plate_id"] and helper["plate_id"] != item["plate_id"])
            ):
                audit.note("acquisition", "failed", "Helper and phase disagree on a single acquisition", sources)
            item["rows"] = sources
        elif ps and "measurement_log_id" in item["row"]:
            linked = [r for r in helpers if r.get("log_id") == item["row"]["measurement_log_id"]]
            audit.note(
                "acquisition",
                "failed" if linked else "unverified",
                "Linked reader log has a different acquisition time" if linked else "Linked reader log is missing",
                sources + linked,
            )
        if item["wavelength_nm"] is None:
            audit.note("wavelength", "unverified", "Missing observed reader wavelength", sources)
        reads.append(item)
    return reads
