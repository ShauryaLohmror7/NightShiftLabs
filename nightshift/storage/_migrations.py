"""Ordered migrations. The caller holds a SQLite write transaction throughout."""

import sqlite3


def _create_evidence_tables(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE experiments (
        experiment_id TEXT PRIMARY KEY NOT NULL, protocol_text TEXT NOT NULL,
        mode TEXT NOT NULL CHECK(mode IN ('local_mock','platform')))""")
    db.execute("""CREATE TABLE specs (
        experiment_id TEXT PRIMARY KEY NOT NULL REFERENCES experiments, document TEXT NOT NULL)""")
    db.execute("""CREATE TABLE plans (
        revision INTEGER PRIMARY KEY, experiment_id TEXT NOT NULL REFERENCES specs,
        version TEXT NOT NULL, parent TEXT, document TEXT NOT NULL,
        UNIQUE(experiment_id, version),
        FOREIGN KEY(experiment_id, parent) REFERENCES plans(experiment_id, version))""")
    db.execute("""CREATE TABLE runs (
        run_id TEXT PRIMARY KEY NOT NULL, experiment_id TEXT NOT NULL, version TEXT NOT NULL,
        source TEXT NOT NULL CHECK(source IN ('local_mock','platform','replay')),
        status TEXT NOT NULL CHECK(status IN
            ('queued','running','awaiting_operator','completed','stopped','failed','blocked')),
        pending_form TEXT,
        CHECK((status = 'awaiting_operator') = (pending_form IS NOT NULL)),
        FOREIGN KEY(experiment_id, version) REFERENCES plans(experiment_id, version))""")
    db.execute("""CREATE TABLE events (
        event_id TEXT PRIMARY KEY NOT NULL, run_id TEXT NOT NULL REFERENCES runs,
        sequence INTEGER NOT NULL CHECK(sequence > 0), document TEXT NOT NULL,
        UNIQUE(run_id, sequence))""")
    db.execute("""CREATE TABLE reports (
        run_id TEXT PRIMARY KEY NOT NULL REFERENCES runs, document TEXT NOT NULL)""")

    for table in ('experiments', 'specs', 'plans', 'events', 'reports'):
        _immutable(db, table)


def _immutable(db: sqlite3.Connection, table: str) -> None:
    for operation in ('UPDATE', 'DELETE'):
        db.execute(f"""CREATE TRIGGER {table}_no_{operation} BEFORE {operation} ON {table}
            BEGIN SELECT RAISE(ABORT, 'immutable record'); END""")


def _create_receipts(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE receipts (
        scope_hash TEXT PRIMARY KEY NOT NULL, request_hash TEXT NOT NULL, response TEXT NOT NULL)""")
    _immutable(db, 'receipts')


def _create_evaluations(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE evaluations (
        evaluation_id INTEGER PRIMARY KEY,
        experiment_id TEXT NOT NULL, plan_version TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('validation','stress_test','schedule')),
        recorded_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
        document TEXT NOT NULL,
        FOREIGN KEY(experiment_id, plan_version) REFERENCES plans(experiment_id, version))""")
    db.execute("CREATE INDEX evaluation_history ON evaluations(experiment_id, plan_version, evaluation_id)")
    _immutable(db, "evaluations")


def _create_evaluation_events(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE evaluation_events (
        evaluation_id INTEGER NOT NULL REFERENCES evaluations, position INTEGER NOT NULL,
        event_id TEXT NOT NULL, document TEXT NOT NULL,
        PRIMARY KEY(evaluation_id, position), UNIQUE(evaluation_id, event_id))""")
    _immutable(db, "evaluation_events")


_MIGRATIONS = (_create_evidence_tables, _create_receipts, _create_evaluations, _create_evaluation_events)


def migrate(db: sqlite3.Connection) -> None:
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if not 0 <= version <= len(_MIGRATIONS):
        raise RuntimeError("Unsupported Nightshift database version")
    for number, migration in enumerate(_MIGRATIONS[version:], start=version + 1):
        migration(db)
        db.execute(f"PRAGMA user_version = {number}")
