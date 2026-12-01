from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from pydantic import ValidationError

from nightshift.contracts import ExecutionEvent, ExperimentResult, ExperimentSpec, OperatorForm, Text, WorkflowPlan

from ._data import Conflict, InvalidData, NotFound, digest, document, encode, text_fields
from ._migrations import migrate


class _PendingForm(OperatorForm):
    form_id: Text


_FINAL = ("completed", "failed", "stopped")
_STATUSES = (*_FINAL, "queued", "running", "awaiting_operator", "blocked")


class SQLiteStore:
    """One synchronous connection per instance. Use transaction() for compound writes."""

    def __init__(self, path: str | Path):
        self._lock = RLock()
        self._depth = 0
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        try:
            self._db.execute("PRAGMA foreign_keys = ON")
            self._db.execute("PRAGMA recursive_triggers = ON")
            with self.transaction():
                migrate(self._db)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def transaction(self) -> Iterator[SQLiteStore]:
        """Reserve the writer before reading state. Nested calls use savepoints."""
        with self._lock:
            outer = self._depth == 0
            name = f"nested_{self._depth}"
            self._db.execute("BEGIN IMMEDIATE" if outer else f"SAVEPOINT {name}")
            self._depth += 1
            try:
                yield self
                self._db.execute("COMMIT" if outer else f"RELEASE {name}")
            except BaseException as exc:
                if self._db.in_transaction:
                    if outer:
                        self._db.rollback()
                    else:
                        self._db.execute(f"ROLLBACK TO {name}")
                        self._db.execute(f"RELEASE {name}")
                if isinstance(exc, sqlite3.IntegrityError):
                    raise Conflict("Record conflicts with stored state") from None
                raise
            finally:
                self._depth -= 1

    def create_experiment(self, experiment_id: str, protocol_text: str, mode: str) -> dict:
        text_fields(experiment_id, protocol_text)
        if mode not in ("platform", "local_mock"):
            raise InvalidData("Invalid experiment mode")
        with self.transaction():
            self._db.execute("INSERT INTO experiments VALUES (?, ?, ?)", (experiment_id, protocol_text, mode))
        return {"experiment_id": experiment_id, "protocol_text": protocol_text, "mode": mode}

    def list_experiments(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("""
                SELECT experiment_id, protocol_text, mode FROM experiments ORDER BY rowid DESC
                """).fetchall()

        def title(protocol: str) -> str:
            for line in protocol.splitlines():
                heading = line.strip().lstrip("#").strip()
                if heading:
                    return heading[:120]
            return protocol.strip()[:120]

        return [{"experiment_id": row["experiment_id"], "title": title(row["protocol_text"]), "mode": row["mode"]}
                for row in rows]

    def get_experiment(self, experiment_id: str) -> dict:
        with self._lock:
            row = self._db.execute("""
                SELECT e.*, s.document FROM experiments e LEFT JOIN specs s USING (experiment_id)
                WHERE experiment_id = ?""", (experiment_id,)).fetchone()
        if row is None:
            raise NotFound("Unknown experiment")
        return {"experiment_id": row["experiment_id"], "protocol_text": row["protocol_text"], "mode": row["mode"],
                "spec": json.loads(row["document"]) if row["document"] is not None else None}

    def save_spec(self, spec: ExperimentSpec) -> ExperimentSpec:
        spec, data = document(ExperimentSpec, spec)
        with self.transaction():
            experiment = self.get_experiment(spec.experiment_id)
            if experiment["protocol_text"] != spec.protocol_text:
                raise Conflict("Requirements must preserve the original protocol")
            self._db.execute("INSERT INTO specs VALUES (?, ?)", (spec.experiment_id, data))
        return spec

    def append_plan(self, plan: WorkflowPlan) -> WorkflowPlan:
        plan, data = document(WorkflowPlan, plan)
        with self.transaction():
            experiment = self.get_experiment(plan.experiment_id)
            if experiment["spec"] is None:
                raise Conflict("Record the original requirements before planning")
            head = self._db.execute("""
                SELECT version FROM plans WHERE experiment_id = ? ORDER BY revision DESC LIMIT 1
                """, (plan.experiment_id,)).fetchone()
            if plan.parent_version != (head["version"] if head else None):
                raise Conflict("Revision parent differs from the current head")
            self._db.execute("""
                INSERT INTO plans(experiment_id, version, parent, document) VALUES (?, ?, ?, ?)
                """, (plan.experiment_id, plan.plan_version, plan.parent_version, data))
        return plan

    def list_versions(self, experiment_id: str) -> list[WorkflowPlan]:
        with self._lock:
            self.get_experiment(experiment_id)
            rows = self._db.execute("""
                SELECT document FROM plans WHERE experiment_id = ? ORDER BY revision
                """, (experiment_id,)).fetchall()
        return [WorkflowPlan.model_validate_json(row["document"]) for row in rows]

    def create_run(self, run_id: str, experiment_id: str, plan_version: str,
                   source: str, status: str = "queued") -> dict:
        text_fields(run_id, experiment_id, plan_version)
        if status not in _STATUSES or status == "awaiting_operator":
            raise InvalidData("Invalid initial run status")
        if source not in ("local_mock", "platform", "replay"):
            raise InvalidData("Invalid run source")
        with self.transaction():
            experiment = self.get_experiment(experiment_id)
            if source != "replay" and source != experiment["mode"]:
                raise Conflict("Run source differs from experiment mode")
            self._db.execute("""
                INSERT INTO runs(run_id, experiment_id, version, source, status) VALUES (?, ?, ?, ?, ?)
                """, (run_id, experiment_id, plan_version, source, status))
            return self.get_run(run_id)

    def list_runs(self, experiment_id: str) -> list[dict]:
        with self._lock:
            self.get_experiment(experiment_id)
            rows = self._db.execute("""
                SELECT run_id, version AS plan_version, source, status FROM runs
                WHERE experiment_id = ? ORDER BY rowid DESC""", (experiment_id,)).fetchall()
        return [dict(row) for row in rows]

    def run_context(self, run_id: str) -> dict:
        with self._lock:
            row = self._run(run_id)
            return {"experiment_id": row["experiment_id"], "run_id": run_id, "plan_version": row["version"],
                    "source": row["source"], "status": row["status"]}

    def append_evaluation(self, experiment_id: str, plan_version: str, kind: str, result: dict,
                          *, events: tuple[ExecutionEvent, ...] | list[ExecutionEvent] = ()) -> None:
        if result.get("plan_version") != plan_version or kind not in ("validation", "stress_test", "schedule"):
            raise InvalidData("Invalid evaluation kind or plan version")
        data = encode(result)
        with self.transaction():
            row = self._db.execute("""INSERT INTO evaluations(experiment_id, plan_version, kind, document)
                VALUES (?, ?, ?, ?)""", (experiment_id, plan_version, kind, data))

            for position, event in enumerate(events):
                observed, payload = document(ExecutionEvent, event)
                if kind != "stress_test" or observed.source != "local_mock" or observed.plan_version != plan_version:
                    raise Conflict("Trial evidence must belong to this local plan revision")
                self._db.execute("INSERT INTO evaluation_events VALUES (?, ?, ?, ?)",
                                 (row.lastrowid, position, observed.event_id, payload))

    def evaluation_events(self, experiment_id: str, evaluation_id: int) -> list[ExecutionEvent]:
        with self._lock:
            owner = self._db.execute("SELECT experiment_id FROM evaluations WHERE evaluation_id = ?",
                                     (evaluation_id,)).fetchone()
            if owner is None or owner["experiment_id"] != experiment_id:
                raise NotFound("Unknown evaluation for this experiment")
            rows = self._db.execute("SELECT document FROM evaluation_events WHERE evaluation_id = ? ORDER BY position",
                                    (evaluation_id,)).fetchall()
        return [ExecutionEvent.model_validate_json(row["document"]) for row in rows]

    def list_evaluations(self, experiment_id: str, plan_version: str | None = None) -> list[dict]:
        query = """SELECT evaluation_id, experiment_id, plan_version, kind, recorded_at, document
                   FROM evaluations WHERE experiment_id = ?"""
        params = [experiment_id]
        if plan_version is not None:
            query += " AND plan_version = ?"
            params.append(plan_version)
        with self._lock:
            self.get_experiment(experiment_id)
            rows = self._db.execute(query + " ORDER BY evaluation_id", params).fetchall()
        records = [dict(row) for row in rows]
        for record in records:
            record["result"] = json.loads(record.pop("document"))
        return records

    def _run(self, run_id: str) -> sqlite3.Row:
        row = self._db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise NotFound("Unknown run")
        return row

    def get_run(self, run_id: str) -> dict:
        with self._lock:
            row = self._run(run_id)
        return {
            "run_id": run_id,
            "plan_version": row["version"],
            "source": row["source"],
            "status": row["status"],
            "pending_form": json.loads(row["pending_form"]) if row["pending_form"] else None,
        }

    def update_run(self, run_id: str, status: str, pending_form: dict | None = None) -> dict:
        if status not in _STATUSES or (status == "awaiting_operator") != (pending_form is not None):
            raise InvalidData("Invalid status or missing/unexpected pending form")
        form = None
        if pending_form is not None:
            try:
                form = encode(_PendingForm.model_validate(pending_form).model_dump(mode="json"))
            except ValidationError:
                raise InvalidData("Invalid pending form") from None
        with self.transaction():
            current = self._run(run_id)["status"]
            if current in _FINAL and status != current:
                raise Conflict("Run already ended")
            self._db.execute("UPDATE runs SET status = ?, pending_form = ? WHERE run_id = ?", (status, form, run_id))
            return self.get_run(run_id)

    def latest_sequence(self, run_id: str) -> int:
        with self._lock:
            self._run(run_id)
            return self._db.execute("""
                SELECT COALESCE(MAX(sequence), 0) FROM events WHERE run_id = ?
                """, (run_id,)).fetchone()[0]

    def append_event(self, event: ExecutionEvent) -> ExecutionEvent:
        event, data = document(ExecutionEvent, event)
        with self.transaction():
            run = self._run(event.run_id)
            if (event.plan_version, event.source) != (run["version"], run["source"]):
                raise Conflict("Event differs from pinned run version or provenance")
            prior = self._db.execute("SELECT document FROM events WHERE event_id = ?", (event.event_id,)).fetchone()
            if prior is not None:
                if prior["document"] != data:
                    raise Conflict("Event ID already identifies different evidence")
                return event
            if event.sequence != self.latest_sequence(event.run_id) + 1:
                raise Conflict("Expected the next sequence for this run")
            self._db.execute(
                "INSERT INTO events VALUES (?, ?, ?, ?)", (event.event_id, event.run_id, event.sequence, data)
            )
        return event

    def record_event(self, run_id: str, build_event: Callable[[int], ExecutionEvent]) -> ExecutionEvent:
        """Assign a sequence to a synchronous producer observation, including duplicate polls."""
        with self.transaction():
            sequence = self.latest_sequence(run_id) + 1
            event = build_event(sequence)
            if not isinstance(event, ExecutionEvent) or (event.run_id, event.sequence) != (run_id, sequence):
                raise InvalidData("Producer must use the assigned run and sequence")
            # A stable producer ID can reappear long after its first observation. Compare it
            # at the original position, then leave the tail available for the next new event.
            prior = self._db.execute("SELECT sequence FROM events WHERE event_id = ?", (event.event_id,)).fetchone()
            if prior is not None:
                event = event.model_copy(update={"sequence": prior["sequence"]})
            return self.append_event(event)

    def read_events(self, run_id: str, after: int = 0, limit: int = 256) -> list[ExecutionEvent]:
        if type(after) is not int or after < 0 or type(limit) is not int or limit <= 0:
            raise InvalidData("Invalid event cursor or page size")
        with self._lock:
            self._run(run_id)
            rows = self._db.execute("""
                SELECT document FROM events WHERE run_id = ? AND sequence > ? ORDER BY sequence LIMIT ?
                """, (run_id, min(after, 2**63 - 1), min(limit, 2**63 - 1))).fetchall()
        return [ExecutionEvent.model_validate_json(row["document"]) for row in rows]

    def save_report(self, report: ExperimentResult) -> ExperimentResult:
        report, data = document(ExperimentResult, report)
        with self.transaction():
            run = self._run(report.run_id)
            if (report.experiment_id, report.plan_version, report.source, report.run_status) != (
                    run["experiment_id"], run["version"], run["source"], run["status"]):
                raise Conflict("Report differs from recorded run identity or status")
            spec = self.get_experiment(report.experiment_id)["spec"]
            requirements = {item["requirement_id"] for item in spec["requirements"]}
            for requirement, event_ids in report.evidence_by_requirement.items():
                if requirement not in requirements:
                    raise Conflict("Unknown report requirement")
                for event_id in set(event_ids):
                    found = self._db.execute("SELECT 1 FROM events WHERE run_id = ? AND event_id = ?",
                                             (report.run_id, event_id)).fetchone()
                    if found is None:
                        raise Conflict("Report references missing evidence for this run")
            self._db.execute("INSERT INTO reports VALUES (?, ?)", (report.run_id, data))
        return report

    def get_report(self, run_id: str) -> ExperimentResult | None:
        with self._lock:
            self._run(run_id)
            row = self._db.execute("SELECT document FROM reports WHERE run_id = ?", (run_id,)).fetchone()
        return ExperimentResult.model_validate_json(row["document"]) if row else None

    def get_receipt(self, caller: str, endpoint: str, resource_id: str, key: str, request: dict) -> dict | None:
        text_fields(caller, endpoint, resource_id, key)
        scope_hash = digest([caller, endpoint, resource_id, key])
        request_hash = digest(request)
        with self._lock:
            row = self._db.execute("SELECT * FROM receipts WHERE scope_hash = ?", (scope_hash,)).fetchone()
        if row is None:
            return None
        if row["request_hash"] != request_hash:
            raise Conflict("Idempotency key already used for a different request")
        return json.loads(row["response"])

    def save_receipt(self, caller: str, endpoint: str, resource_id: str, key: str,
                     request: dict, response: dict) -> dict:
        if not isinstance(response, dict):
            raise InvalidData("Expected a response object")
        data = encode(response)
        with self.transaction():
            previous = self.get_receipt(caller, endpoint, resource_id, key, request)
            if previous is not None:
                return previous
            self._db.execute("INSERT INTO receipts VALUES (?, ?, ?)",
                             (digest([caller, endpoint, resource_id, key]), digest(request), data))
        return json.loads(data)
