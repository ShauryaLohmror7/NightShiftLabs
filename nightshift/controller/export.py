"""Read an authenticated controller SQLite snapshot and publish a sanitized per-run evidence file."""

import argparse
import fcntl
import json
import math
import os
import re
import sqlite3
import sys
import tempfile
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Never

import tomllib

from nightshift.contracts import ExecutionEvent, ExperimentResult

from . import _manual_read as manual
from . import _structured as structured
from ._level8 import OutputReview
from ._public_fields import OMIT, SECRET, WELL, PublicFields, finite_number
from ._register import bind_verification, sync_register

ROOT = Path(__file__).resolve().parents[2]
REMOTE_ID = re.compile(r"[A-Za-z0-9_-]+")
TERMINAL = {"COMPLETED", "FAILED", "CRASHED", "CANCELLED"}
OBSERVED = TERMINAL | {"PAUSED", "AWAITING_INPUT", "RUNNING", "SCHEDULED", "PENDING", "QUEUED"}
PROMPT = "OPERATOR ACTION REQUIRED: "


class ExportError(ValueError):
    """Public diagnostic without the contents of rejected data."""


class PendingObservation(ExportError):
    """An existing nonterminal job is awaiting authenticated platform identity."""


def _refuse(public_reason: str) -> Never:
    raise ExportError(public_reason)


def utc(value):
    date = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(date, datetime) or date.utcoffset() is None:
        _refuse("A recorded time lacks an explicit timezone")
    return date.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _reader(database):
    return sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)


def list_jobs(database):
    """List just the queue handles needed to select an export. Runs may still lack remote evidence."""
    with closing(_reader(database)) as db:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("SELECT id,slug,status FROM controller_jobs ORDER BY rowid")
        public = []
        for local_id, slug, status in rows:
            if (
                not REMOTE_ID.fullmatch(local_id)
                or SECRET.search(local_id)
                or SECRET.search(slug)
                or not re.fullmatch(r"w\d+-[a-z0-9-]+", slug)
                or status not in ("queued", "running", "awaiting_operator", "completed", "stopped", "failed", "blocked")
            ):
                _refuse("Invalid controller job metadata")
            public.append({"controller_run_id": local_id, "workflow_slug": slug, "queue_status": status})
    return public


def read_run(database, run_id, *, with_revision=False):
    # mode=ro never creates/migrates the database. BEGIN pins all three reads to one SQLite snapshot.
    with closing(_reader(database)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        identity = db.execute("SELECT identity FROM controller_identity WHERE singleton=1").fetchone()
        if not identity:
            _refuse("Missing controller identity")
        source, team, device_set = json.loads(identity[0])
        if (
            source != "platform"
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", team)
            or SECRET.search(team)
            or not re.fullmatch(r"sim-(?:[1-9]|10)", device_set)
        ):
            _refuse("Expected an assigned platform controller")
        job = db.execute(
            "SELECT id, version, experiment, slug, remote, status" + (", revision" if with_revision else "") +
            " FROM controller_jobs WHERE id=?", (run_id,)
        ).fetchone()
        if job and not job["remote"] and job["status"] in ("queued", "running", "blocked", "awaiting_operator"):
            raise PendingObservation("Waiting for this job's authenticated start receipt")
        if not job or not job["remote"] or not REMOTE_ID.fullmatch(job["remote"]) or SECRET.search(job["remote"]):
            _refuse("Missing or invalid platform run identity")
        events = []
        for seq, body in db.execute("SELECT seq,body FROM controller_events WHERE run=? ORDER BY seq", (run_id,)):
            e = ExecutionEvent.model_validate_json(body)
            if e.sequence != seq or e.run_id != run_id or e.source != source or e.plan_version != job["version"]:
                _refuse("Event provenance disagrees with its controller job")
            events.append(e)
    receipts = [e for e in events if e.kind in ("started", "attached")]
    if len(receipts) != 1 or receipts[0].payload.get("platform_run_id") != job["remote"]:
        _refuse("Expected one matching authenticated start or attachment receipt")
    observed = [e for e in events if e.sequence > receipts[0].sequence]
    # attach requires observe() to have checked workflow ownership. For normal starts, require
    # a subsequent status emitted only after observe() checked the remote ID and unique local run name.
    if receipts[0].kind == "started" and not any(e.kind in OBSERVED for e in observed):
        raise PendingObservation("Start receipt is awaiting remote identity observation")
    return job, team, device_set, receipts[0], observed


def workflow_level(root, slug):
    if not re.fullmatch(r"w\d+-[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        _refuse("Invalid workflow slug")
    with (root / slug / "pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)
    display = project["tool"]["unitelabs"]["workflow"]["display_name"]
    match = re.fullmatch(r"Level ([1-8])", display)
    if not match or project["project"]["name"] != slug:
        _refuse("Expected a level workflow with a matching slug")
    return int(match[1])


def _original_line(message, data):
    def unique(pairs):
        obj = dict(pairs)
        if len(pairs) != len(obj):
            _refuse("Duplicate RESULT keys")
        return obj

    if not isinstance(message, str) or not message.startswith("RESULT ") or not message.isprintable():
        return None
    try:
        parsed = json.loads(message[7:], object_pairs_hook=unique)
    except ValueError:
        return None
    # Use type-sensitive comparison (False and 0 compare equal in Python).
    if json.dumps(parsed, sort_keys=True) == json.dumps(data, sort_keys=True):
        return message
    return None


def reader_values(p):
    metadata = {}
    readings = p.get("readings", p)  # early WASH_READINGS log contained the bare well map
    if not isinstance(readings, dict):
        _refuse("Invalid reader measurement record")
    wells = {k: v for k, v in readings.items() if WELL.fullmatch(k) and finite_number(v)}
    if "readings" in p or wells:
        metadata["readings"] = wells
    if finite_number(p.get("wavelength_nm")):
        metadata["wavelength_nm"] = p["wavelength_nm"]
    # Preserve native SiLA arrays in the returned order when the log contains them.
    for key in ("Wavelength", "Bandwidth"):
        if finite_number(p.get(key)):
            metadata[key] = p[key]
    if "WellIds" in p or "Absorbances" in p:
        ids, values = p.get("WellIds"), p.get("Absorbances")
        if (
            not isinstance(ids, list)
            or not isinstance(values, list)
            or len(ids) != len(values)
            or not all(isinstance(k, str) and WELL.fullmatch(k) for k in ids)
            or not all(finite_number(v) for v in values)
        ):
            _refuse("Invalid native reader observation")
        metadata.update(WellIds=ids, Absorbances=values)
    if "readings" not in metadata and "Absorbances" not in metadata:
        _refuse("Missing raw reader observation")
    return metadata


def _link_acquisitions(timeline, replay):
    """Link the phase's identity/label to one matching raw observation, never by order or RESULT."""
    reader_rows = {}
    phase_rows = {}
    time_fields = {
        "curve.read": "at",
        "plate.read.observed": "at",
        "device.read.completed": "started_at",
        "measurement.observed": "started_at",
    }
    for row, event in zip(timeline, replay, strict=True):
        kind = row["kind"]
        if kind == "instrument.measurement":
            reader_rows.setdefault(row["read_started_at"], []).append(row)
        elif kind in time_fields:
            phase_rows.setdefault(row[time_fields[kind]], []).append((row, event))
    for at, phases in phase_rows.items():
        raw = reader_rows.get(at, [])
        if len(raw) != 1 or len(phases) != 1:
            continue
        row, event = phases[0]
        acquired = raw[0]
        if (
            row["wavelength_nm"] != acquired["wavelength_nm"]
            or row["readings"] != acquired["readings"]
            or (row.get("device_id") not in (None, "reader", acquired.get("device_id")))
            or (row.get("plate_id") and acquired.get("plate_id") and row["plate_id"] != acquired["plate_id"])
        ):
            continue
        row["measurement_log_id"] = event["payload"]["measurement_log_id"] = acquired["log_id"]


def build_export(
    database: Path, run_id: str, root: Path, *, review: OutputReview | None = None, midnight: bool = False
):
    if midnight and review is not None:
        _refuse("A Level 8 output review cannot be used for Midnight Express")
    job, team, device_set, receipt, events = (
        read_run(database, run_id, with_revision=True) if midnight else read_run(database, run_id)
    )
    if SECRET.search(job["slug"]):
        _refuse("Non-public workflow slug")
    if midnight:
        from nightshift.controller.platform import reviewed_revision
        from nightshift.midnight.science import SLUG, check_result, plan_identifier, setup_fields

        if (
            job["slug"] != SLUG
            or (team, device_set) != ("team-pipette", "sim-1")
            or job["revision"] != reviewed_revision(root, SLUG)
        ):
            _refuse("Midnight Express workflow or approved revision differs from the controller job")
        level = None
        protocol = root / SLUG / "protocol.md"
        fields = PublicFields(protocol, events, declared_inputs=setup_fields(protocol.read_text()))
    else:
        level = workflow_level(root, job["slug"])
        if review is not None and (level != 8 or not review.matches(job, team, device_set)):
            _refuse("Level 8 review does not match the authenticated job and assignment")
        (protocol,) = (root / "challenges").glob(f"level-{level}-*.md")
        fields = PublicFields(protocol, events)
    forms = {}
    intents = {}
    seen_logs = set()
    result = line = status = started = ended = None
    result_sequence = None
    timeline = []
    replay = []
    if not all(
        fields.public_text(job[key]) and (structured.safe_id(job[key]) or midnight and key=="version" and plan_identifier(job[key]))
        for key in ("id", "experiment", "version")
    ):
        _refuse("Non-public controller identity")

    def record(event, kind, **payload):
        if not structured.safe_id(event.event_id):
            _refuse("Invalid controller event identity")
        observed_at = payload.pop("received_at", None) or utc(event.timestamp)
        row = {"sequence": event.sequence, "observed_at": observed_at, "kind": kind, **payload}
        timeline.append(row)
        # Public replay omits private checkpoints. Its dense cursor is independent of the database cursor.
        replay_event = event.model_copy(
            update={
                "sequence": len(replay) + 1,
                "kind": kind,
                "payload": {**payload, "controller_sequence": event.sequence},
                "action_id": None,
                "device_id": None,
                "plate_id": None,
            }
        )
        replay.append(replay_event.model_dump(mode="json"))

    bindings = structured.service_roles((e.model_dump(mode="json") for e in events), job["slug"])
    record(receipt, "remote_identity", receipt=receipt.kind)
    for event in events:
        p, kind = event.payload, event.kind
        if kind in structured.KINDS:
            projection = structured.observation(event.model_dump(mode="json"), device_set, job["slug"], bindings)
            log_id = p.get("log_id")
            if not projection or not structured.safe_id(log_id) or log_id in seen_logs:
                continue
            seen_logs.add(log_id)
            if not all(
                fields.public_text(v)
                for v in (projection.get("action_id"), projection.get("plate_id"), log_id)
                if v is not None
            ):
                continue
            public = projection["payload"]
            if "error_type" in public and not fields.public_text(public["error_type"]):
                del public["error_type"]
            # Test nested barcode/plate values and map keys against withheld operator text as well.
            if not fields.public_text(json.dumps(public, ensure_ascii=False)) or (
                projection.get("device_id") and not fields.public_text(projection["device_id"])
            ):
                continue
            if kind == "workcell.transfer.completed":
                # B01's sparse placement consumes the receipt time; a completion may be logged later.
                public["emitted_kind"], public["emitted_at"] = kind, projection["timestamp"]
                if public.get("plate_locations", {}).get(projection["plate_id"], True) is None:
                    kind = "workcell.transfer.uncertain"
                else:
                    kind = "plate.location.observed"
                    if "receipt" in public:
                        projection["timestamp"] = public["receipt"]["at"]
            elif kind == "workcell.transfer.started":
                # A reservation is an intent, without B01's reconciled post-event snapshot.
                public["emitted_kind"] = kind
                kind = "action.requested"
            public["log_id"] = log_id
            if at := structured.timestamp(p.get("logged_at")):
                public["logged_at"] = at
            record(event, kind, received_at=structured.timestamp(p.get("received_at")), **public)
            for key in ("device_id", "action_id", "plate_id"):
                replay[-1][key] = projection.get(key)
                if projection.get(key) is not None:
                    timeline[-1][key] = projection[key]
            timeline[-1]["timestamp"] = replay[-1]["timestamp"] = projection["timestamp"]
        elif kind in OBSERVED:
            status = kind
            if p.get("start_time"):
                started = utc(p["start_time"])
            ended = utc(p["end_time"]) if p.get("end_time") else None
            times = {key: utc(p[key]) for key in ("start_time", "end_time") if p.get(key)}
            record(event, "run_state", status=kind, **times)
            form = p.get("pending_form")
            if (
                form
                and form["form_id"] not in forms
                and fields.public_text(form["form_id"])
                and re.fullmatch(r"[A-Za-z0-9_.:/-]+", form["form_id"])
            ):
                schema = fields.form(form["fields_schema"])
                forms[form["form_id"]] = schema["properties"]
                prompt = form["prompt"] if fields.public_text(form["prompt"]) else None
                timeline[-1]["form"] = {"form_id": form["form_id"], "prompt": prompt, "fields_schema": schema}
                replay[-1]["payload"]["form"] = timeline[-1]["form"]
        elif kind == "resume_intent" and p.get("form_id") in forms:
            allowed = forms[p["form_id"]]
            answers = {
                k: v for k, item in p["answers"].items() if k in allowed and (v := fields.answer(k, item)) is not OMIT
            }
            intents[p["form_id"]] = (utc(event.timestamp), answers)
        elif kind == "resumed" and p.get("form_id") in intents:
            submitted, answers = intents.pop(p["form_id"])
            record(event, "operator_answer_accepted", form_id=p["form_id"], submitted_at=submitted, answers=answers)
        elif kind in ("reported_result", "reader_measurement", "operator_barcode", "platform_log"):
            log_id = p.get("log_id") if kind != "platform_log" else p.get("id")
            if not fields.public_text(log_id) or not re.fullmatch(r"[A-Za-z0-9_.:-]+", log_id) or log_id in seen_logs:
                continue
            seen_logs.add(log_id)
            metadata = {"log_id": log_id}
            logged_at = p.get("logged_at") if kind != "platform_log" else p.get("at")
            if logged_at:
                metadata["logged_at"] = utc(logged_at)
            if kind == "operator_barcode":
                barcode = fields.answer("barcode", p.get("barcode"))
                if barcode is not OMIT:
                    record(event, kind, barcode=barcode, **metadata)
            elif kind == "platform_log":
                message = p.get("message")
                if isinstance(message, str) and message.startswith(PROMPT) and fields.public_text(message):
                    record(event, "operator_prompt_logged", prompt=message, **metadata)
            elif kind == "reader_measurement":
                metadata.update(reader_values(p))
                record(event, kind, **metadata)
            elif kind == "reported_result":
                message = p.get("message")
                if level == 8:
                    projected, whole = review.project(p.get("result"), fields) if review else (OMIT, False)
                    result = projected if isinstance(projected, dict) else None
                    line = _original_line(message, result) if whole and fields.public_text(message) else None
                    # A withheld field can later be added at the same authenticated receipt and replay cursor.
                    if result is not None:
                        metadata["result"] = result
                    if line is not None:
                        metadata["original_line"] = line
                else:
                    if midnight:
                        result = p.get("result")
                        check_result(result)
                        if not fields.public_text(json.dumps(result, ensure_ascii=False)):
                            _refuse("Midnight Express RESULT contains withheld fields")
                    else:
                        result = fields.result(p.get("result"))
                    if not isinstance(result, dict):
                        _refuse("No reviewed RESULT structure available for this level")
                    line = _original_line(message, result)
                    metadata.update(result=result, original_line=line)
                result_sequence = event.sequence
                record(event, kind, **metadata)
    if job["slug"] == manual.SLUG:
        manual.link_receipts(timeline, replay)
    _link_acquisitions(timeline, replay)
    return {
        "schema_version": "1",
        "source": "platform",
        "platform_run_id": job["remote"],
        **({"demo": "midnight-express", "workflow_revision": job["revision"]} if midnight else {"level": level}),
        **({"level8_output_spec_sha256": review.sha256} if review else {}),
        "workflow_slug": job["slug"],
        "controller_run_id": job["id"],
        "run_id": job["id"],  # canonical capture importer uses this key
        "experiment_id": job["experiment"],
        "plan_version": job["version"],
        "events": replay,
        "team_name": team,
        "device_set": device_set,
        "start_time": started,
        "workflow_status": status,
        "terminal_state": status if status in TERMINAL else None,
        "end_time": ended,
        "scientific_verdict": "unverified",
        "reported_result": result,
        "original_result_line": line,
        "result_sequence": result_sequence,
        "timeline": timeline,
    }


def _load_review(path):
    if path is None:
        return None
    try:
        return OutputReview.load(path)
    except (ValueError, OSError, RecursionError):
        _refuse("Invalid or unreadable local Level 8 output specification")


def export_run(
    database: Path,
    run_id: str,
    *,
    root: Path = ROOT,
    update_register: bool = False,
    verification: ExperimentResult | None = None,
    level8_output_spec: Path | None = None,
) -> Path:
    review = _load_review(level8_output_spec)
    path, _ = _export_snapshot(database, run_id, root, update_register, verification, review=review)
    return path


def _includes(current, prior):
    """Existing observations may acquire fields, but keep their values and ordered positions."""
    if type(current) is not type(prior):
        return False
    if isinstance(prior, dict):
        return all(k in current and _includes(current[k], v) for k, v in prior.items())
    if isinstance(prior, list):
        return len(current) == len(prior) and all(_includes(a, b) for a, b in zip(current, prior))
    return current == prior


def _check_history(previous, latest):
    required = ("platform_run_id", "level", "team_name", "device_set", "workflow_slug", "source")
    if any(previous.get(key) != latest[key] for key in required):
        _refuse("Existing file belongs to a different run scope")
    for key in ("controller_run_id", "run_id", "experiment_id", "plan_version"):
        if key in previous and previous[key] != latest[key]:
            _refuse("Existing file belongs to a different run scope")
    if "level8_output_spec_sha256" in previous and previous["level8_output_spec_sha256"] != latest.get(
        "level8_output_spec_sha256"
    ):
        _refuse("Existing capture is pinned to a different Level 8 output review")
    for key in ("timeline", "events"):
        old = previous.get(key, [])
        new = latest[key]
        if len(old) > len(new) or any(not _includes(a, b) for a, b in zip(new, old)):
            _refuse("A newer, richer or conflicting replay has already been published")

    for key in ("start_time", "end_time", "terminal_state"):
        if previous.get(key) is not None and latest[key] != previous[key]:
            _refuse("Conflicting recorded run times or terminal state")
    if previous.get("result_sequence") == latest["result_sequence"]:
        for key in ("reported_result", "original_result_line"):
            if previous.get(key) is not None and not _includes(latest[key], previous[key]):
                _refuse("Existing capture contains a richer RESULT")


def _export_snapshot(database, run_id, root, update_register, verification, *, expected_path=None, review=None):
    # All publishers acquire this advisory directory lock before taking the SQLite snapshot.
    # The controller never takes it. No lock file or database write is needed.
    fd = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        latest = build_export(database, run_id, root, review=review)
        directory = root / "evidence" / "platform" / f"level-{latest['level']}"
        path = directory / (latest["platform_run_id"] + ".json")
        if expected_path is not None and path != expected_path:
            _refuse("The followed job changed platform identity or level")
        if path.resolve() != path.absolute():
            _refuse("Evidence destination must be inside the repository")
        directory.mkdir(parents=True, exist_ok=True)
        previous = json.loads(path.read_bytes()) if path.exists() else None
        if (
            latest["level"] == 8
            and verification is not None
            and verification.verification in ("passed", "failed")
            and latest["original_result_line"] is None
        ):
            _refuse("Verification requires the entire reviewed Level 8 RESULT")
        bind_verification(latest, verification)
        if previous is not None:
            _check_history(previous, latest)
            if (
                previous.get("scientific_verdict") in ("passed", "failed")
                and latest["scientific_verdict"] == "unverified"
            ):
                # Only a fresh independent report may replace a verified capture. Never import its verdict.
                if previous.get("events") != latest["events"]:
                    _refuse("Fresh verification required to change the verified capture")
                return path, latest
            if previous.keys() - latest.keys():
                _refuse("Existing capture contains additional published fields")
        if previous != latest:
            data = (json.dumps(latest, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
            _publish(directory, path, data)
        if update_register:
            sync_register(root, database, latest)
        return path, latest
    finally:
        os.close(fd)


def _publish(directory, path, data):
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            tmp.close()
            Path(tmp.name).replace(path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _job_cursor(database, run_id):
    # Fresh read-only connections see commits in WAL and replacement snapshot files.
    inode = database.stat().st_ino
    with closing(_reader(database)) as db:
        row = db.execute(
            "SELECT remote, status, (SELECT MAX(seq) FROM controller_events WHERE run=?) "
            "FROM controller_jobs WHERE id=?",
            (run_id, run_id),
        ).fetchone()
    if row is None:
        _refuse("Unknown local controller run")
    return (inode, *row)


def follow_run(database, run_id, *, root=ROOT, interval=1.0, after=0, update_register=False, level8_output_spec=None):
    """Publish one run and yield its sanitized events in dense replay order through terminal."""
    if not math.isfinite(interval) or interval < 0.25 or type(after) is not int or after < 0:
        raise ValueError("Invalid follow interval or cursor")
    review = _load_review(level8_output_spec)
    previous_cursor = None
    path = None
    while True:
        try:
            cursor = _job_cursor(database, run_id)
            if cursor != previous_cursor:
                path, capture = _export_snapshot(
                    database, run_id, root, update_register, None, expected_path=path, review=review
                )
                previous_cursor = cursor
                for event in capture["events"][after:]:
                    after = event["sequence"]
                    yield event
                if capture["terminal_state"]:
                    if after > len(capture["events"]):
                        _refuse("Replay cursor is ahead of the terminal capture")
                    return
        except PendingObservation:
            previous_cursor = cursor
        except sqlite3.OperationalError as exc:
            if (getattr(exc, "sqlite_errorcode", 0) & 255) not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
        time.sleep(interval)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    selector = parser.add_mutually_exclusive_group(required=True)
    selector.add_argument("run_id", nargs="?", help="Local controller job ID")
    selector.add_argument("--list", action="store_true", help="List local job handles and queue states, read-only")
    parser.add_argument(
        "--db",
        type=Path,
        default=ROOT / ".env.controller/db.sqlite3",
        help="Controller database or consistent snapshot",
    )
    parser.add_argument(
        "--update-register", action="store_true", help="Refresh LevelRegister from this verified capture"
    )
    parser.add_argument(
        "--verification-report", type=Path, help="Trusted independently generated ExperimentResult JSON"
    )
    parser.add_argument(
        "--follow", action="store_true", help="Publish local changes and stream canonical JSON lines until terminal"
    )
    parser.add_argument(
        "--interval", type=float, help="Local follow poll interval in seconds (default 1, minimum 0.25)"
    )
    parser.add_argument("--after", type=int, help="Resume after this public replay sequence (default 0)")
    parser.add_argument(
        "--level8-output-spec",
        type=Path,
        help="Local reviewer-approved RESULT specification scoped to this Level 8 job",
    )
    args = parser.parse_args(argv)
    if args.list and args.level8_output_spec is not None:
        parser.error("--level8-output-spec requires one local run ID")
    if args.follow:
        if args.list or args.verification_report:
            parser.error("--follow requires one local run ID; bind verification separately")
        interval = 1.0 if args.interval is None else args.interval
        if not math.isfinite(interval) or interval < 0.25 or (args.after or 0) < 0:
            parser.error("--interval must be finite and at least 0.25 seconds; --after must be nonnegative")
    elif args.interval is not None or args.after is not None:
        parser.error("--interval and --after require --follow")
    try:
        if args.follow:
            for event in follow_run(
                args.db,
                args.run_id,
                root=ROOT,
                interval=interval,
                after=args.after or 0,
                level8_output_spec=args.level8_output_spec,
                update_register=args.update_register,
            ):
                print(json.dumps(event, allow_nan=False), flush=True)
            return 0
        if args.list:
            sys.stdout.write(json.dumps(list_jobs(args.db), indent=2) + "\n")
            return 0
        report = (
            ExperimentResult.model_validate_json(args.verification_report.read_bytes())
            if args.verification_report
            else None
        )
        path = export_run(
            args.db,
            args.run_id,
            root=ROOT,
            update_register=args.update_register,
            verification=report,
            level8_output_spec=args.level8_output_spec,
        )
    except ExportError as exc:
        parser.exit(1, f"Export refused. {exc}\n")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError, sqlite3.Error):
        parser.exit(1, "Export refused. Missing or malformed controller evidence or protocol.\n")
    sys.stdout.write(f"{path.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
