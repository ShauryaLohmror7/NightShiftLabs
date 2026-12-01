"""Local integration tests using the published carrier fixtures and actual SQLite files."""

import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

from nightshift.contracts import ExecutionEvent, ExperimentResult, ExperimentSpec, WorkflowPlan
from nightshift.storage import Conflict, InvalidData, NotFound, SQLiteStore
from nightshift.storage._migrations import _create_evidence_tables

FIXTURES = Path(__file__).resolve().parents[3] / "contracts/v1/fixtures"


def fixture(cls):
    return cls.model_validate_json((FIXTURES / f"{cls.__name__}.json").read_bytes())


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "nightshift.sqlite3"
        self.store = self.open_store()
        self.spec = fixture(ExperimentSpec)
        self.plan = fixture(WorkflowPlan)
        self.event = fixture(ExecutionEvent)
        self.report = fixture(ExperimentResult)
        self.run = self.event.run_id
        self.experiment = self.spec.experiment_id
        self.store.create_experiment(self.experiment, self.spec.protocol_text, "local_mock")

    def open_store(self):
        store = SQLiteStore(self.path)
        self.addCleanup(store.close)
        return store

    def seed_run(self):
        self.store.save_spec(self.spec)
        self.store.append_plan(self.plan)
        self.store.create_run(self.run, self.experiment, self.plan.plan_version, self.event.source)

    def test_restart_roundtrip_and_report_evidence(self):
        self.seed_run()
        self.assertIsNone(self.store.get_report(self.run))
        revision = self.plan.model_copy(update={"plan_version": "v2", "parent_version": self.plan.plan_version})
        self.store.append_plan(revision)
        self.store.append_event(self.event)
        with self.store.transaction():
            self.store.update_run(self.run, self.report.run_status)
            self.store.save_report(self.report)
        self.store.close()
        fresh = self.open_store()
        self.assertEqual(fresh.get_experiment(self.experiment)["spec"], self.spec.model_dump(mode="json"))
        self.assertEqual(fresh.list_versions(self.experiment), [self.plan, revision])
        self.assertEqual(fresh.get_run(self.run)["status"], self.report.run_status)
        self.assertEqual(fresh.get_run(self.run)["plan_version"], self.plan.plan_version)
        self.assertEqual(fresh.get_report(self.run), self.report)
        self.assertEqual(fresh.read_events(self.run), [self.event])
        with self.assertRaises(Conflict):
            fresh.save_report(self.report)
        with self.assertRaises(Conflict):
            fresh.update_run(self.run, "running")

    def test_immutable_requirements_and_lineage(self):
        self.assertIsNone(self.store.get_experiment(self.experiment)["spec"])
        with self.assertRaises(Conflict):
            self.store.append_plan(self.plan)
        with self.assertRaises(Conflict):
            self.store.save_spec(self.spec.model_copy(update={"protocol_text": self.spec.protocol_text + " changed"}))
        self.seed_run()
        with self.assertRaises(Conflict):
            self.store.save_spec(self.spec.model_copy(update={"output_keys": ("replacement",)}))
        other = self.spec.model_copy(update={"experiment_id": "other"})
        self.store.create_experiment(other.experiment_id, other.protocol_text, "platform")
        self.store.save_spec(other)
        with self.assertRaises(Conflict):
            self.store.append_plan(self.plan.model_copy(update={"experiment_id": "other", "parent_version": "v1",
                                                                "plan_version": "v2"}))
        for parent, version in [(None, "v2"), ("missing", "v2"), (None, "v1")]:
            with self.subTest(parent=parent, version=version), self.assertRaises(Conflict):
                self.store.append_plan(self.plan.model_copy(update={"parent_version": parent, "plan_version": version}))
        self.assertEqual(self.store.list_versions(self.experiment), [self.plan])
        with self.assertRaises(Conflict):
            self.store.create_run("other-run", "other", "v1", "platform")

    def test_immutable_evidence_tables_reject_sql_updates_and_deletes(self):
        self.seed_run()
        self.store.append_event(self.event)
        self.store.update_run(self.run, self.report.run_status)
        self.store.save_report(self.report)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            for table, field in [("experiments", "mode"), ("specs", "document"), ("plans", "version"),
                                 ("events", "document"), ("reports", "document")]:
                for statement in [f"DELETE FROM {table}", f"UPDATE {table} SET {field} = {field}"]:
                    with self.subTest(statement=statement), self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                        db.execute(statement)

    def test_events_are_idempotent_contiguous_and_paged(self):
        self.seed_run()
        self.store.append_event(self.event)
        second = self.event.model_copy(update={"event_id": "second", "sequence": 2})
        self.store.append_event(second)
        self.assertEqual(self.store.append_event(self.event), self.event)
        self.assertEqual(self.store.read_events(self.run, after=0, limit=1), [self.event])
        self.assertEqual(self.store.read_events(self.run, after=1), [second])
        self.assertEqual(self.store.read_events(self.run, after=2), [])
        self.store.create_run("other", self.experiment, self.plan.plan_version, self.event.source)
        for changes in [{"run_id": "other"}, {"sequence": 3}, {"payload": {"different": True}},
                        {"event_id": "new", "sequence": 4}, {"event_id": "new", "sequence": 2},
                        {"event_id": "new", "sequence": 3, "source": "platform"},
                        {"event_id": "new", "sequence": 3, "plan_version": "v2"}]:
            with self.subTest(changes=changes), self.assertRaises(Conflict):
                self.store.append_event(self.event.model_copy(update=changes))
        self.assertEqual(self.store.latest_sequence(self.run), 2)
        self.assertEqual(self.store.latest_sequence("other"), 0)
        with self.assertRaises(NotFound):
            self.store.read_events("missing")

    def test_storage_assigns_duplicate_observations_their_original_sequence(self):
        self.seed_run()

        def record(event_id, payload):
            return self.store.record_event(self.run, lambda sequence: self.event.model_copy(
                update={"sequence": sequence, "event_id": event_id, "payload": payload}
            ))

        original = record("observed", {"state": "unknown"})
        record("next", {})
        self.assertEqual(record("observed", {"state": "unknown"}), original)
        with self.assertRaises(Conflict):
            record("observed", {"state": "changed"})
        self.assertEqual(record("last", {}).sequence, 3)
        self.assertEqual([e.event_id for e in self.store.read_events(self.run)], ["observed", "next", "last"])

    def test_transaction_rollback_and_uncommitted_evidence_visibility(self):
        self.seed_run()
        reader = self.open_store()
        with self.assertRaises(Conflict), self.store.transaction():
            self.store.update_run(self.run, "running")
            self.store.append_event(self.event)
            self.assertEqual(reader.read_events(self.run), [])
            self.assertEqual(reader.get_run(self.run)["status"], "queued")
            self.store.append_event(self.event.model_copy(update={"payload": {"changed": True}}))
        self.assertEqual(reader.read_events(self.run), [])
        self.assertEqual(reader.get_run(self.run)["status"], "queued")
        self.store.append_event(self.event)
        self.assertEqual(reader.read_events(self.run), [self.event])

    def test_report_rejects_foreign_or_missing_evidence(self):
        self.seed_run()
        self.store.create_run("other", self.experiment, self.plan.plan_version, self.event.source)
        self.store.append_event(self.event.model_copy(update={"run_id": "other"}))
        self.store.update_run(self.run, self.report.run_status)
        for changes in [{}, {"evidence_by_requirement": {"unknown": ()}}, {"run_status": "completed"},
                        {"source": "platform"}, {"experiment_id": "unknown"}, {"plan_version": "v2"}]:
            with self.subTest(changes=changes), self.assertRaises(Conflict):
                self.store.save_report(self.report.model_copy(update=changes))
        self.assertIsNone(self.store.get_report(self.run))

    def test_concurrent_writers_separate_connections(self):
        self.seed_run()
        writers = [self.store, self.store, self.open_store(), self.open_store()]
        ready = Barrier(len(writers))

        def write_events(worker):
            store = writers[worker]
            ready.wait(timeout=10)
            for index in range(10):
                with store.transaction():
                    sequence = store.latest_sequence(self.run) + 1
                    store.append_event(self.event.model_copy(update={
                        "event_id": f"writer-{worker}-{index}", "sequence": sequence,
                    }))

        with ThreadPoolExecutor(max_workers=len(writers)) as pool:
            list(pool.map(write_events, range(len(writers))))
        events = self.store.read_events(self.run)
        self.assertEqual([event.sequence for event in events], list(range(1, 41)))
        self.assertEqual(len({event.event_id for event in events}), 40)

    def test_two_revisions_from_same_parent(self):
        self.seed_run()
        stores = [self.store, self.open_store()]
        ready = Barrier(2)

        def revise(index):
            ready.wait(timeout=10)
            plan = self.plan.model_copy(update={
                "parent_version": self.plan.plan_version, "plan_version": f"rev-{index}",
            })
            try:
                stores[index].append_plan(plan)
            except Conflict:
                return False
            return True

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(revise, (0, 1))), [False, True])
        self.assertEqual(len(self.store.list_versions(self.experiment)), 2)

    def test_pending_form_and_idempotent_response_after_restart(self):
        self.seed_run()
        form = {"form_id": "confirm", "prompt": "Is the carrier empty?", "fields_schema": {"type": "object"}}
        self.store.update_run(self.run, "awaiting_operator", form)
        self.store.close()
        fresh = self.open_store()
        self.assertEqual(fresh.get_run(self.run)["pending_form"], form)
        args = ("operator", "operator-responses", self.run, "request-01")
        request = {"form_id": "confirm", "answers": {"empty": True}}
        with fresh.transaction():
            self.assertIsNone(fresh.get_receipt(*args, request))
            response = fresh.update_run(self.run, "running")
            fresh.save_receipt(*args, request, response)
        fresh.update_run(self.run, "completed")
        fresh.close()
        again = self.open_store()
        self.assertEqual(again.get_receipt(*args, dict(reversed(request.items()))), response)
        self.assertEqual(again.save_receipt(*args, request, {"new": "receipt"}), response)
        for args_changed in [("other", *args[1:]), (args[0], "execute", *args[2:]),
                             (*args[:2], "other", args[3]), (*args[:3], "another")]:
            self.assertIsNone(again.get_receipt(*args_changed, request))
        with self.assertRaises(Conflict):
            again.get_receipt(*args, {"form_id": "other"})
        self.assertNotIn(args[3].encode(), self.path.read_bytes())

    def test_migration_from_v1_preserves_records_and_unknown_version_fails_closed(self):
        path = self.path.with_name("older.sqlite3")
        with closing(sqlite3.connect(path)) as db:
            _create_evidence_tables(db)
            db.execute(
                "INSERT INTO experiments VALUES (?, ?, ?)", (self.experiment, self.spec.protocol_text, "local_mock")
            )
            db.execute("INSERT INTO specs VALUES (?, ?)", (self.experiment, self.spec.model_dump_json()))
            db.execute("PRAGMA user_version=1")
            db.commit()
        with closing(SQLiteStore(path)) as upgraded:
            self.assertEqual(upgraded.get_experiment(self.experiment)["spec"], self.spec.model_dump(mode="json"))
            upgraded.save_receipt("caller", "endpoint", "resource", "key", {}, {"ok": True})
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 4)
            db.execute("PRAGMA user_version=100")
        with self.assertRaisesRegex(RuntimeError, "Unsupported"):
            SQLiteStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 100)

    def test_failed_upgrade_rolls_back_ddl_and_retries_cleanly(self):
        path = self.path.with_name("interrupted.sqlite3")
        with closing(sqlite3.connect(path)) as db:
            _create_evidence_tables(db)
            db.execute("PRAGMA user_version=1")
            # Force migration 2 to fail after creating its table and its first trigger.
            db.execute("CREATE TRIGGER receipts_no_DELETE BEFORE DELETE ON runs BEGIN SELECT 1; END")
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='receipts'").fetchone())
            db.execute("DROP TRIGGER receipts_no_DELETE")
        with closing(SQLiteStore(path)) as repaired:
            repaired.save_receipt("caller", "endpoint", "resource", "key", {}, {"ok": True})

    def test_invalid_wire_models_and_credentials_leave_no_evidence_or_logs(self):
        self.seed_run()
        marker = "fixture-only-canary-1234"
        with self.assertNoLogs():
            for payload in [
                {"nested": [{"Client_Secret": marker}]}, {"request": {"X-Api-Key": marker}},
                {"message": "Authorization: Bearer " + marker}, {"token": marker},
                {"headers": "Cookie: session=" + marker}, {"aws_secret_access_key": marker},
                {"log": "OPENAI_API_KEY=" + marker}, {"url": "https://user:" + marker + "@invalid.example"},
            ]:
                with self.subTest(shape=list(payload)), self.assertRaises(InvalidData) as exc:
                    self.store.append_event(self.event.model_copy(update={"payload": payload}))
                self.assertNotIn(marker, str(exc.exception))
            invalid = self.event.model_copy(update={"sequence": marker})
            with self.assertRaises(InvalidData) as exc:
                self.store.append_event(invalid)
            self.assertNotIn(marker, str(exc.exception))
            with self.assertRaises(InvalidData):
                self.store.create_experiment("rejected", "CLIENT_SECRET=" + marker, "local_mock")
            with self.assertRaises(InvalidData):
                self.store.save_receipt("caller", "endpoint", "resource", "key", {}, {"api_key": marker})
        self.assertEqual(self.store.latest_sequence(self.run), 0)
        self.store.close()
        for file in self.path.parent.iterdir():
            self.assertNotIn(marker.encode(), file.read_bytes())
