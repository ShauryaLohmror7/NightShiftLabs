"""Durable FIFO for a single controller checkout. Commit command intent before each mutation."""

import fcntl
import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator

from nightshift.contracts import ExecutionEvent

from . import _structured as structured


class Conflict(ValueError):
    """A request conflicts with an earlier receipt or checkpoint."""


def encode(value) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


class Controller:
    """Server-only service. The host supplies its approved version registry and authenticated actor."""

    def __init__(self, database: Path, platform, approved):
        self.database = database.resolve()
        if self.database != getattr(platform, "database", self.database):
            raise PermissionError("Live commands require the designated controller database")
        self.platform = platform
        self.approved = approved  # (experiment_id, plan_version) -> (workflow slug, reviewed_revision)
        identity = encode([platform.source, *platform.assignment])
        with self._db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS controller_identity (singleton INTEGER PRIMARY KEY, identity TEXT);
                CREATE TABLE IF NOT EXISTS controller_jobs (
                    id TEXT PRIMARY KEY, experiment TEXT, version TEXT, slug TEXT, revision TEXT,
                    status TEXT, checkpoint TEXT, remote TEXT UNIQUE, form TEXT, after_id TEXT);
                CREATE TABLE IF NOT EXISTS controller_receipts (
                    actor TEXT, endpoint TEXT, scope TEXT, key TEXT, request TEXT, receipt TEXT,
                    PRIMARY KEY(actor,endpoint,scope,key));
                CREATE TABLE IF NOT EXISTS controller_logs (run TEXT, log_id TEXT, PRIMARY KEY(run,log_id));
                CREATE TABLE IF NOT EXISTS controller_events (
                    run TEXT, seq INTEGER, body TEXT, PRIMARY KEY(run,seq));
            """)
            db.execute("INSERT OR IGNORE INTO controller_identity VALUES (1,?)", (identity,))
            if db.execute("SELECT identity FROM controller_identity").fetchone()[0] != identity:
                raise PermissionError("Queue belongs to a different source or assignment")

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.database, timeout=30)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    @contextmanager
    def _worker(self):
        # Also survives web process restarts. A dead worker leaves its command intent in SQLite.
        with self.database.with_suffix(self.database.suffix + ".worker").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _event(self, db, job, kind, payload, *, observation=None):
        seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM controller_events WHERE run=?", (job["id"],)).fetchone()[0]
        origin = observation or {}
        event = ExecutionEvent(
            event_id=str(uuid4()),
            run_id=job["id"],
            sequence=seq,
            timestamp=datetime.fromisoformat(origin["timestamp"]) if observation else datetime.now(timezone.utc),
            device_id=origin.get("device_id"),
            action_id=origin.get("action_id"),
            plate_id=origin.get("plate_id"),
            source=self.platform.source,
            plan_version=job["version"],
            kind=kind,
            payload=payload,
        )
        db.execute("INSERT INTO controller_events VALUES (?,?,?)", (job["id"], seq, event.model_dump_json()))

    def events(self, run_id, after=0):
        with self._db() as db:
            rows = db.execute("SELECT body FROM controller_events WHERE run=? AND seq>? ORDER BY seq", (run_id, after))
            return [ExecutionEvent.model_validate_json(row[0]) for row in rows]

    def _job(self, db, run_id):
        row = db.execute("SELECT * FROM controller_jobs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return row

    def _snapshot(self, job):
        return {
            "run_id": job["id"],
            "plan_version": job["version"],
            "source": self.platform.source,
            "status": job["status"],
            "pending_form": json.loads(job["form"]) if job["form"] else None,
        }

    def get(self, run_id):
        with self._db() as db:
            return self._snapshot(self._job(db, run_id))

    def _receipt(self, db, scope, request):
        if any(not isinstance(value, str) or not value.strip() for value in scope):
            raise ValueError("Actor, scope and idempotency key are required")
        row = db.execute(
            "SELECT request, receipt FROM controller_receipts WHERE actor=? AND endpoint=? AND scope=? AND key=?", scope
        ).fetchone()
        if row:
            if row["request"] != encode(request):
                raise Conflict("Idempotency key reused for different content")
            return json.loads(row["receipt"])
        return None

    def enqueue(self, actor, experiment_id, plan_version, key, *, after=None):
        scope = (actor, "execute", experiment_id, key)
        request = [plan_version, after]
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if receipt := self._receipt(db, scope, request):
                return receipt
            slug, revision = self.approved(experiment_id, plan_version)
            if after:
                self._job(db, after)
            run_id = str(uuid4())
            db.execute(
                "INSERT INTO controller_jobs VALUES (?,?,?,?,?,'queued','queued',NULL,NULL,?)",
                (run_id, experiment_id, plan_version, slug, revision, after),
            )
            job = self._job(db, run_id)
            self._event(db, job, "queued", {"workflow": slug, "revision": revision})
            receipt = self._snapshot(job)
            db.execute(
                "INSERT INTO controller_receipts VALUES (?,?,?,?,?,?)", (*scope, encode(request), encode(receipt))
            )
            return receipt

    def _save(self, db, job, status, checkpoint, payload=None, *, form=None, remote=None):
        db.execute(
            "UPDATE controller_jobs SET status=?,checkpoint=?,form=?,remote=COALESCE(?,remote) WHERE id=?",
            (status, checkpoint, encode(form) if form else None, remote, job["id"]),
        )
        self._event(db, job, checkpoint, payload or {})
        return self._snapshot(self._job(db, job["id"]))

    def _mark(self, job, status, checkpoint, payload=None, **kwargs):
        with self._db() as db:
            return self._save(db, job, status, checkpoint, payload, **kwargs)

    def _observe_job(self, job):
        observer = getattr(self.platform, "observe_started", self.platform.observe)
        return observer(job["remote"], job["id"], job["slug"])

    def tick(self, run_id: str | None = None):
        """Observe the held reservation, or advance one untouched job (FIFO unless selected)."""
        with self._worker(), self._db() as db:
            # A selected job may have a later rowid than queued peers. Its first durable
            # command intent gives it priority on subsequent ticks, including after restart.
            job = db.execute(
                "SELECT *, (status='queued' AND checkpoint='queued' AND remote IS NULL AND form IS NULL) AS untouched "
                "FROM controller_jobs WHERE status != 'completed' "
                "AND checkpoint NOT IN ('prerequisite_incomplete','released','withdrawn') "
                "ORDER BY untouched, (id = ?) DESC, rowid LIMIT 1",
                (run_id,),
            ).fetchone()
            if run_id is not None:
                if job and not job["untouched"]:
                    message = f"Local job {job['id']} holds the reservation. Use tick or reconcile its checkpoint."
                    raise Conflict(message)
                if not job or job["id"] != run_id:
                    message = "The requested local job is not queued in this controller."
                    raise Conflict(message)
            if not job:
                return None
            if job["untouched"]:
                if job["after_id"]:
                    prerequisite = self._job(db, job["after_id"])
                    if run_id is not None and prerequisite["status"] == "queued":
                        message = "The prerequisite is still queued. Advance it first."
                        raise Conflict(message)
                    if prerequisite["status"] != "completed":
                        return self._mark(job, "stopped", "prerequisite_incomplete")
                if tuple(self.approved(job["experiment"], job["version"])) != (job["slug"], job["revision"]):
                    raise PermissionError("Queued artifact no longer matches approval")
                self.platform.preflight(job["slug"], job["revision"])
                self._mark(job, "blocked", "deploy_intent")
                self.platform.deploy(job["slug"])
                self.platform.preflight(job["slug"], job["revision"])
                self._mark(job, "blocked", "start_intent")
                remote = self.platform.start(job["slug"], job["id"])
                return self._mark(job, "running", "started", {"platform_run_id": remote}, remote=remote)
            if job["status"] in ("failed", "stopped"):
                return self._snapshot(job)
            if job["remote"]:
                observed = self._observe_job(job)
                return self._observed(job, observed)
            return self._snapshot(job)

    def _record_logs(self, db, job, evidence):
        slug = job["slug"]
        logs = [log for log in evidence if isinstance(log, dict) and structured.safe_id(log.get("id"))]
        records = [
            log["observation"]
            if "observation" in log
            else structured.log_record(log.get("message"), log.get("at"), slug)
            for log in logs
        ]
        bindings = structured.service_roles(records, slug)
        for log, record in zip(logs, records, strict=True):
            message = log.get("message")
            obs = (
                structured.observation(record, self.platform.assignment[1], slug, bindings)
                if record is not None
                else None
            )
            if not obs and (
                "observation" in log or not isinstance(message, str) or not message.startswith(structured.LOG_PREFIXES)
            ):
                continue
            inserted = db.execute("INSERT OR IGNORE INTO controller_logs VALUES (?,?)", (job["id"], log["id"]))
            if not inserted.rowcount:
                continue
            if obs:
                payload = {**obs["payload"], "log_id": log["id"], "received_at": datetime.now(timezone.utc).isoformat()}
                if logged_at := structured.timestamp(log.get("at")):
                    payload["logged_at"] = logged_at
                self._event(db, job, obs["kind"], payload, observation=obs)
                continue
            kind = "platform_log"
            payload = {"id": log["id"], "at": structured.timestamp(log.get("at")), "message": message}
            for prefix, event_kind in (
                ("RESULT ", "reported_result"),
                ("WASH_READINGS ", "reader_measurement"),
                ("OPERATOR_BARCODE ", "operator_barcode"),
            ):
                if message.startswith(prefix):
                    try:
                        data = json.loads(message[len(prefix) :])
                    except ValueError:
                        break
                    if isinstance(data, dict):
                        kind = event_kind
                        fields = {"result": data} if kind == "reported_result" else data
                        payload = {**fields, "log_id": log["id"], "logged_at": log.get("at"), "message": message}
                    break
            self._event(db, job, kind, payload)

    def refresh(self, run_id):
        """Fetch late log lines for a terminal run without changing its reservation or verdict."""
        with self._worker(), self._db() as db:
            job = self._job(db, run_id)
            if job["status"] not in ("completed", "stopped", "failed") or not job["remote"]:
                raise Conflict("Refresh is for a finished platform run")
            observed = self._observe_job(job)
            if observed["status"] != job["checkpoint"]:
                raise Conflict("Platform terminal state has changed; reconcile the run")
            return self._observed(job, observed)

    def _observed(self, job, observed):
        with self._db() as db:
            self._record_logs(db, job, observed["evidence"])
        raw = observed["status"]
        form = observed["pending_form"]
        status = {"COMPLETED": "completed", "FAILED": "failed", "CRASHED": "failed", "CANCELLED": "stopped"}.get(raw)
        if status is None:
            if raw in ("PAUSED", "AWAITING_INPUT"):
                status = "awaiting_operator" if form else "blocked"
                # No replay even when an accepted request timed out or the platform is eventually consistent.
                if form and self._already_answered(job["id"], form["form_id"]):
                    status, form = "blocked", None
            else:
                status = "running" if raw in ("RUNNING", "SCHEDULED", "PENDING", "QUEUED") else "blocked"
        start = structured.timestamp(observed.get("start_time"))
        end = structured.timestamp(observed.get("end_time"))
        if job["checkpoint"] == raw and status == job["status"] and self._snapshot(job)["pending_form"] == form:
            with self._db() as db:
                row = db.execute(
                    "SELECT body FROM controller_events WHERE run=? AND json_extract(body,'$.kind')=? ORDER BY seq DESC LIMIT 1",
                    (job["id"], raw),
                ).fetchone()
            previous = json.loads(row[0])["payload"] if row else {}
            if (not start or start == previous.get("start_time")) and (not end or end == previous.get("end_time")):
                return self._snapshot(job)
            start, end = start or previous.get("start_time"), end or previous.get("end_time")
        return self._mark(job, status, raw, {"start_time": start, "end_time": end, "pending_form": form}, form=form)

    def _already_answered(self, run_id, form_id):
        with self._db() as db:
            requests = db.execute(
                "SELECT request FROM controller_receipts WHERE endpoint='respond' AND scope=?", (run_id,)
            )
            return any(json.loads(row[0])[0].rsplit("/", 1)[-1] == form_id.rsplit("/", 1)[-1] for row in requests)

    def respond(self, actor, run_id, form_id, answers, key):
        scope = (actor, "respond", run_id, key)
        request = [form_id, answers]
        with self._worker(), self._db() as db:
            if receipt := self._receipt(db, scope, request):
                return receipt
            job = self._job(db, run_id)
            pending = self._snapshot(job)["pending_form"]
            if not pending or pending["form_id"] != form_id or job["status"] != "awaiting_operator":
                raise Conflict("Form is stale or already answered")
            observed = self._observe_job(job)
            self._observed(job, observed)
            if observed["pending_form"] != pending:
                raise Conflict("Pending platform form changed")
            schema = pending["fields_schema"]
            Draft202012Validator(schema).validate(answers)
            props = schema["properties"]
            if not isinstance(answers, dict) or set(answers) - props.keys():
                raise ValueError("Unexpected operator answer fields")
            if any(name not in answers and field.get("type") == "boolean" for name, field in props.items()):
                raise ValueError("Provide each yes/no answer explicitly")
            if "confirmed" in answers and answers["confirmed"] is not True:
                raise ValueError("Resume requires operator confirmation")
            receipt = self._save(db, job, "blocked", "resume_intent", {"form_id": form_id, "answers": answers})
            db.execute(
                "INSERT INTO controller_receipts VALUES (?,?,?,?,?,?)", (*scope, encode(request), encode(receipt))
            )
            db.commit()
            self.platform.resume(job["remote"], answers)
            receipt = self._save(db, job, "running", "resumed", {"form_id": form_id})
            db.execute(
                "UPDATE controller_receipts SET receipt=? WHERE actor=? AND endpoint=? AND scope=? AND key=?",
                (encode(receipt), *scope),
            )
            return receipt

    def release(self, actor, run_id, evidence):
        """Record human state reconciliation after a known failure, or withdraw an unstarted job."""
        if not actor.strip() or not evidence.strip():
            raise ValueError("Identify the operator and the verified device/plate state")
        with self._worker(), self._db() as db:
            job = self._job(db, run_id)
            if job["checkpoint"] in ("queued", "deploy_intent") and not job["remote"]:
                return self._save(db, job, "stopped", "withdrawn", {"operator": actor, "evidence": evidence})
            if job["checkpoint"] not in ("FAILED", "CANCELLED", "CRASHED"):
                raise Conflict("Only a confirmed terminal failure or a job before start can be released")
            return self._save(db, job, job["status"], "released", {"operator": actor, "evidence": evidence})

    def attach_started_run(self, run_id, platform_id):
        """Reconcile a lost start receipt using the backend-generated run name and official run status."""
        with self._worker(), self._db() as db:
            job = self._job(db, run_id)
            if job["checkpoint"] != "start_intent" or job["remote"]:
                raise Conflict("Only a start with an unknown outcome needs reconciliation")
            observed = self.platform.observe(platform_id, run_id, job["slug"])
            if not observed.get("verified_workflow"):
                raise Conflict("Missing evidence that this run belongs to the assigned workflow")
            self._save(db, job, "running", "attached", {"platform_run_id": platform_id}, remote=platform_id)
            db.commit()
            return self._observed(self._job(db, run_id), observed)
