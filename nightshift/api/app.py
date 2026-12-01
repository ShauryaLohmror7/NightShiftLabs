"""Loopback HTTP boundary for the frozen v1 experiment and run contract."""

import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Header, Query, Request
from fastapi.responses import StreamingResponse
from jsonschema import Draft202012Validator
from referencing import Registry
from pydantic import ValidationError

from nightshift.contracts import ErrorEnvelope, ExecutionEvent, ExperimentResult, Schedule, Text, ValidationResult, WorkflowPlan

from nightshift.midnight import plan as midnight
from nightshift.midnight.lookup import router as midnight_capture_router

from .errors import Problem, conflict, register_errors, unavailable
from .foundation import CONTRACT_ROOT, fixture_router
from .models import (
    CreateExperiment, Experiment, ExperimentDetail, OperatorResponse, Revision, RunReceipt, RunSnapshot,
    EvaluationRecord, ExperimentSummary, RunContext, StressResult, VersionRequest, Versions,
)
from .services import Services, installed_services
from .midnight_trials import midnight_trial_router
from .preparations import preparation_router
from .platform_host import ControllerHost, OperatorCapability, PlatformCapability, PackageIdentity, PlatformRecording, principal, queue_errors
from nightshift.platform.implementations import implementation_router
from nightshift.platform.smoke import smoke_router
from nightshift.platform.practice import practice_router
from nightshift.platform.teach_points import target_router
from nightshift.platform.joint_positions import joint_router
from nightshift.platform.levels import ROOT as PLATFORM_ROOT, level_router

Key = Annotated[Text, Header(alias="Idempotency-Key")]
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}
_WEB_ORIGINS = tuple(f"http://{host}:{port}" for host in ("localhost", "127.0.0.1", "[::1]")
                     for port in (3000, 3100))


def _local_origin(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return (parts.scheme in ("http", "https") and parts.hostname in _LOOPBACK
                and (parts.port is None or parts.port > 0)
                and parts.username is None and parts.password is None
                and not (parts.path or parts.query or parts.fragment))
    except ValueError:
        return False


def _required(callback, service):
    if callback is None:
        raise unavailable(service)
    return callback


def _head(plans, expected):
    latest = plans[-1] if plans else None
    if (latest.plan_version if latest else None) != expected:
        raise conflict("The requested version is no longer the current plan.")
    return latest


def _experiment(store, experiment_id):
    # Storage returns wire JSON. Strict canonical models use tuples in Python.
    return ExperimentDetail.model_validate_json(json.dumps(store.get_experiment(experiment_id)))


def _review_verdict(spec, plan):
    # Earlier platform branches can still serve user-injected local adapters.
    try:
        from nightshift.planning import reviewed_plan_verdict
    except ModuleNotFoundError as error:
        if error.name != "nightshift.planning":
            raise
        return None
    return reviewed_plan_verdict(spec, plan)


def _answers_match(schema, answers):
    try:
        Draft202012Validator.check_schema(schema)
        # An empty registry allows local schema references without remote retrieval.
        validator = Draft202012Validator(schema, registry=Registry(), format_checker=Draft202012Validator.FORMAT_CHECKER)
        valid = validator.is_valid(answers)
    except Exception:
        raise unavailable("The pending form schema") from None
    if not valid:
        raise Problem(422, "invalid_answers", "The answers do not match the pending form.")


def _once(store, scope, payload, mutate: Callable, *, authorize_replay=None):
    with store.transaction():
        receipt = store.get_receipt(*scope, payload)
        if receipt is not None:
            if authorize_replay is not None:
                authorize_replay(receipt)
            return receipt
        response = mutate().model_dump(mode="json")
        return store.save_receipt(*scope, payload, response)


def _caller(request):
    # This app serves one local workbench. A trusted ASGI auth layer may supply
    # a distinct non-secret principal; HTTP headers do not set ASGI state.
    return getattr(request.state, "nightshift_caller", "local-workbench")


def create_app(*, store=None, db_path: str | Path = "instance/nightshift.sqlite3",
               services: Services | None = None, platform_services: Services | None = None,
               controller_host: ControllerHost | None = None, platform_root: Path = PLATFORM_ROOT,
               fixture_root: Path = CONTRACT_ROOT, preparation_root: Path | None = None,
               web_origins: tuple[str, ...] = _WEB_ORIGINS) -> FastAPI:
    """Supply a B04 store and local service bindings for tests or server composition."""
    def bindings(mode, *, stress_events=None):
        configured = services if mode == "local_mock" else platform_services
        return configured if configured is not None else installed_services(mode, stress_events=stress_events)

    if not all(_local_origin(origin) for origin in web_origins):
        raise ValueError("The web origin must be a loopback HTTP origin.")
    try:
        from nightshift.storage import Conflict, InvalidData, NotFound, SQLiteStore
    except ModuleNotFoundError as error:
        if error.name != "nightshift.storage":
            raise
        SQLiteStore = None

    @asynccontextmanager
    async def lifespan(app):
        nonlocal store
        owned = store is None and SQLiteStore is not None
        if owned:
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            store = SQLiteStore(db_path)
        try:
            yield
        finally:
            if owned:
                store.close()
                store = None

    app = FastAPI(title="Nightshift Labs", version="1", lifespan=lifespan,
                  docs_url="/api/docs", openapi_url="/api/openapi.json", redoc_url=None)
    register_errors(app)
    if SQLiteStore is not None:
        for cls, problem in (
            (NotFound, Problem(404, "not_found", "The requested resource was not found.")),
            (Conflict, conflict("The request conflicts with stored state or a previous receipt.")),
            (InvalidData, Problem(422, "invalid_payload", "The request contains invalid data.")),
        ):
            def store_error(request, error, problem=problem):
                return problem.response()
            app.add_exception_handler(cls, store_error)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        api_origin = f"{request.scope['scheme']}://{request.headers.get('host', '')}"
        if (not _local_origin(api_origin)
                or (origin is not None and origin != api_origin and origin not in web_origins)
                or request.headers.get("sec-fetch-site") == "cross-site"):
            return Problem(403, "unauthorized", "This API serves the local workbench.").response()
        try:
            response = await call_next(request)
        except Exception:
            # Adapter exceptions may carry private diagnostics. Keep them out
            # of the HTTP body and the ASGI server's unhandled exception log.
            response = unavailable("A backend dependency").response()
        response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(fixture_router(fixture_root))
    app.include_router(level_router(platform_root))
    app.include_router(practice_router(platform_root))
    app.include_router(target_router(platform_root))
    app.include_router(joint_router(platform_root, designated_host=controller_host is not None))
    app.include_router(smoke_router(platform_root))
    errors = {status: {"model": ErrorEnvelope} for status in (403, 404, 409, 422, 503)}
    router = APIRouter(prefix="/api", responses=errors)

    def db():
        return _required(store, "Experiment storage")

    app.include_router(implementation_router(lambda id: db().get_experiment(id)["protocol_text"]))
    app.include_router(midnight_capture_router(platform_root, db))
    app.include_router(midnight_trial_router(db))
    app.include_router(preparation_router(db, preparation_root or Path(db_path).parent / "agent-preparations"))

    def trusted_host(request):
        actor = principal(request)
        return actor, _required(controller_host, "The approved-version controller queue")

    @router.get("/experiments/{experiment_id}/platform-capability", response_model=PlatformCapability)
    def platform_capability(experiment_id: str, plan_version: Annotated[Text, Query()], request: Request):
        data = {"experiment_id": experiment_id, "plan_version": plan_version, "available": False, "package": None}
        experiment = _experiment(db(), experiment_id)
        if experiment.mode != "platform":
            return {**data, "state": "wrong_mode"}
        if controller_host is None:
            return {**data, "state": "read_only"}
        try:
            actor = principal(request)
        except Problem:
            return {**data, "state": "authentication_required"}
        if not any(p.plan_version == plan_version for p in db().list_versions(experiment_id)):
            return {**data, "state": "stale_version"}
        try:
            with queue_errors():
                identity = controller_host.preflight(actor, experiment_id, plan_version, db())
        except Problem as error:
            return {**data, "state": "unavailable" if error.status >= 500 else "not_approved"}
        return {**data, "available": True, "state": "ready", "package": identity.model_dump(mode="json")}

    @router.get("/platform/packages", response_model=list[PackageIdentity])
    def platform_packages(request: Request):
        if controller_host is None:
            return []
        actor = principal(request)
        accepted = []
        with queue_errors():
            for exp, version in controller_host.list_approved(actor):
                try:
                    identity = controller_host.preflight(actor, exp, version, db())
                except (PermissionError, KeyError, NotFound):
                    continue
                accepted.append(identity.model_dump(mode="json"))
        return accepted

    @router.get("/experiments")
    def experiments() -> list[ExperimentSummary]:
        return [ExperimentSummary(**item) for item in db().list_experiments()]

    @router.get("/experiments/{experiment_id}/runs")
    def experiment_runs(experiment_id: str, request: Request) -> list[RunReceipt]:
        rows = db().list_runs(experiment_id)
        results = []
        for row in rows:
            if row["source"] != "platform":
                results.append(RunReceipt(**row))
                continue
            if controller_host is None:
                continue
            try:
                actor = principal(request)
                with queue_errors():
                    snapshot = controller_host.snapshot(actor, row)
            except Problem as error:
                if error.status in (403, 404):
                    continue
                raise
            results.append(RunReceipt(**snapshot.model_dump(exclude={"pending_form"})))
        return results

    @router.get("/experiments/{experiment_id}/evaluations")
    def evaluations(experiment_id: str, plan_version: Annotated[Text | None, Query()] = None) -> list[EvaluationRecord]:
        return [EvaluationRecord(**item) for item in db().list_evaluations(experiment_id, plan_version)]

    @router.get("/experiments/{experiment_id}/evaluations/{evaluation_id}/events")
    def evaluation_events(experiment_id: str, evaluation_id: int) -> list[ExecutionEvent]:
        return db().evaluation_events(experiment_id, evaluation_id)

    @router.get("/runs/{run_id}/context")
    def run_context(run_id: str, request: Request) -> RunContext:
        context = db().run_context(run_id)
        if context["source"] == "platform":
            actor, host = trusted_host(request)
            with queue_errors():
                context["status"] = host.snapshot(actor, context).status
        return RunContext(**context)

    @router.get("/demos/midnight-express")
    def midnight_protocol():
        return {"protocol_text": midnight.protocol_text(), "protocol_sha256": midnight.protocol_digest()}

    @router.post("/experiments", status_code=201)
    def create(body: CreateExperiment, request: Request,
               key: Annotated[Text | None, Header(alias="Idempotency-Key")] = None) -> Experiment:
        store = db()

        def save():
            return Experiment(**store.create_experiment(uuid4().hex, body.protocol_text, body.mode))

        if key is None:
            return save()
        return _once(store, (_caller(request), "create_experiment", "studio", key), body.model_dump(mode="json"), save)

    @router.post("/experiments/{experiment_id}/edits", status_code=201)
    def edit_protocol(experiment_id: str, body: CreateExperiment, key: Key, request: Request) -> Experiment:
        store = db()
        original = _experiment(store, experiment_id)
        if body.mode != original.mode or body.protocol_text == original.protocol_text:
            raise conflict("Edit the protocol before checking it again.")

        def save():
            return Experiment(**store.create_experiment(uuid4().hex, body.protocol_text, original.mode))

        return _once(store, (_caller(request), "edit_protocol", experiment_id, key), body.model_dump(mode="json"), save)

    @router.get("/experiments/{experiment_id}")
    def detail(experiment_id: str) -> ExperimentDetail:
        return _experiment(db(), experiment_id)

    @router.post("/experiments/{experiment_id}/plan", status_code=201)
    def plan(experiment_id: str, body: Revision) -> WorkflowPlan:
        store = db()
        experiment = _experiment(store, experiment_id)
        if midnight.matches_protocol(experiment.protocol_text) and body.parent_version is None:
            with store.transaction():
                spec = midnight.extract_spec(experiment_id, experiment.protocol_text)
                candidate = midnight.build_plan(spec)
                saved = store.list_versions(experiment_id)
                if saved and saved[-1].plan_version == candidate.plan_version:
                    return saved[-1]
                _head(saved, None)
                store.save_spec(spec)
                return store.append_plan(candidate)
        selected = bindings(experiment.mode)
        previous = _head(store.list_versions(experiment_id), body.parent_version)
        spec = experiment.spec
        if spec is None:
            extract = _required(selected.extract_spec, "Protocol intake")
            spec = extract(experiment_id, experiment.protocol_text)
            if (spec.experiment_id, spec.protocol_text) != (experiment_id, experiment.protocol_text):
                raise unavailable("Protocol intake for this experiment")
            with store.transaction():
                current = _experiment(store, experiment_id).spec
                if current is None:
                    store.save_spec(spec)
                else:
                    spec = current
        build = _required(selected.plan, "Planning")
        candidate = build(spec, previous, body.reason)
        if (candidate.experiment_id != experiment_id or candidate.parent_version != body.parent_version
                or (body.reason is not None and candidate.reason != body.reason)):
            raise unavailable("Planning for this revision")
        return store.append_plan(candidate)

    @router.get("/experiments/{experiment_id}/versions")
    def versions(experiment_id: str) -> Versions:
        return Versions(versions=tuple(db().list_versions(experiment_id)))

    def evaluate(experiment_id, version, method, service, kind, schema):
        store = db()
        detail = _experiment(store, experiment_id)
        plan = next((p for p in store.list_versions(experiment_id) if p.plan_version == version), None)
        if plan is None:
            raise conflict("The requested plan version is unavailable for this experiment.")
        events = []
        selected = bindings(detail.mode, stress_events=events if kind == "stress_test" else None)
        try:
            review = _review_verdict(detail.spec, plan) if detail.mode == "local_mock" else None
            if review is None:
                result = _required(getattr(selected, method), service)(detail.spec, plan)
            elif kind == "validation":
                result = review
            else:
                raise Problem(422, "validation.blocked", "This source package requires controller review.", review.issues)
        except Problem as error:
            if error.status in (409, 422):
                record = {"plan_version": version, "http_status": error.status,
                          "error": error.envelope.model_dump(mode="json")}
                store.append_evaluation(experiment_id, version, kind, record, events=events)
            raise
        try:
            result = schema.model_validate_json(result.model_dump_json())
        except (AttributeError, TypeError, ValidationError):
            raise unavailable(f"{service} result") from None
        if result.plan_version != version:
            raise unavailable(f"{service} for this version")
        store.append_evaluation(experiment_id, version, kind, result.model_dump(mode="json"), events=events)
        return result

    @router.post("/experiments/{experiment_id}/validate")
    def validate(experiment_id: str, body: VersionRequest) -> ValidationResult:
        return evaluate(experiment_id, body.plan_version, "validate", "Validation", "validation", ValidationResult)

    @router.post("/experiments/{experiment_id}/stress-test")
    def stress_test(experiment_id: str, body: VersionRequest) -> StressResult:
        return evaluate(experiment_id, body.plan_version, "stress_test", "Local stress testing", "stress_test", StressResult)

    @router.get("/experiments/{experiment_id}/schedule")
    def schedule(experiment_id: str, plan_version: Annotated[Text, Query()]) -> Schedule:
        return evaluate(experiment_id, plan_version, "schedule", "Scheduling", "schedule", Schedule)

    @router.post("/experiments/{experiment_id}/execute", status_code=202)
    def execute(experiment_id: str, body: VersionRequest, request: Request, key: Key) -> RunReceipt:
        store = db()
        experiment = _experiment(store, experiment_id)
        if experiment.mode == "platform":
            actor, host = trusted_host(request)
            def offer():
                with queue_errors():
                    receipt = host.offer(actor, experiment_id, body.plan_version, store)
                try:
                    existing = store.run_context(receipt.run_id)
                except NotFound:
                    # Only the ownership link is stored in this database. The
                    # A15 queue remains the source of status, forms and events.
                    store.create_run(receipt.run_id, experiment_id, body.plan_version, "platform")
                else:
                    if (existing["experiment_id"], existing["plan_version"], existing["source"]) != (
                            experiment_id, body.plan_version, "platform"):
                        raise conflict("The controller receipt belongs to a different experiment.")
                return RunReceipt(**receipt.model_dump(exclude={"pending_form"}))
            scope = (actor, "execute", experiment_id, key)
            def check_replay(receipt):
                with queue_errors():
                    host.allow_run(actor, receipt["run_id"], "read")
            return _once(store, scope, body.model_dump(mode="json"), offer, authorize_replay=check_replay)

        def start():
            plan = _head(store.list_versions(experiment_id), body.plan_version)
            review = _review_verdict(experiment.spec, plan)
            if review is not None:
                raise Problem(422, "validation.blocked", "This source package requires controller review.", review.issues)
            start_mock = _required(bindings("local_mock").start_mock, "Local mock execution")
            run_id = uuid4().hex
            store.create_run(run_id, experiment_id, plan.plan_version, "local_mock")
            start_mock(store, run_id, plan)
            run = RunSnapshot(**store.get_run(run_id))
            return RunReceipt(**run.model_dump(exclude={"pending_form"}))

        scope = (_caller(request), "execute", experiment_id, key)
        return _once(store, scope, body.model_dump(mode="json"), start)

    @router.get("/runs/{run_id}")
    def snapshot(run_id: str, request: Request) -> RunSnapshot:
        context = db().run_context(run_id)
        if context["source"] == "platform":
            actor, host = trusted_host(request)
            with queue_errors():
                return host.snapshot(actor, context)
        return RunSnapshot(**db().get_run(run_id))

    @router.get("/runs/{run_id}/platform-recording", response_model=PlatformRecording)
    def platform_recording(run_id: str, request: Request):
        context = db().run_context(run_id)
        if context["source"] != "platform":
            return {"run_id": run_id, "platform_run_id": None, "level": None}
        actor, host = trusted_host(request)
        with queue_errors():
            return host.recording(actor, context, platform_root)

    @router.get("/runs/{run_id}/operator-capability", response_model=OperatorCapability)
    def operator_capability(run_id: str, request: Request):
        context = db().run_context(run_id)
        result = {"run_id": run_id, "available": False, "form_id": None}
        if context["source"] == "replay" or (context["source"] == "platform" and controller_host is None):
            return {**result, "state": "read_only"}
        if context["source"] == "platform":
            try:
                actor = principal(request)
            except Problem:
                return {**result, "state": "authentication_required"}
            try:
                with queue_errors():
                    run = controller_host.snapshot(actor, context)
                    controller_host.allow_run(actor, run_id, "respond")
            except Problem as error:
                return {**result, "state": "unavailable" if error.status >= 500 else "not_authorized"}
        else:
            run = RunSnapshot(**db().get_run(run_id))
        if run.pending_form is None:
            return {**result, "state": "no_pending_form"}
        return {**result, "available": True, "state": "ready", "form_id": run.pending_form.form_id}

    @router.post("/runs/{run_id}/operator-responses")
    def respond(run_id: str, body: OperatorResponse, request: Request, key: Key) -> RunSnapshot:
        store = db()
        context = store.run_context(run_id)
        source = context["source"]
        if source == "platform":
            actor, host = trusted_host(request)
            with queue_errors():
                host.snapshot(actor, context)
                host.allow_run(actor, run_id, "respond")
                response = RunSnapshot(**host.queue.respond(actor, run_id, body.form_id, body.answers, key))
                if (response.run_id, response.plan_version, response.source) != (run_id, context["plan_version"], source):
                    raise PermissionError("Mismatched controller response")
                return response
        if source == "replay":
            raise conflict("A recorded run cannot accept operator answers.")

        def consume():
            form = snapshot(run_id, request).pending_form
            if form is None or form.form_id != body.form_id:
                raise conflict("This form is no longer pending.")
            _answers_match(form.fields_schema, body.answers)
            accept = _required(bindings("local_mock").respond_mock, "The local operator response handler")
            accept(store, run_id, body.form_id, body.answers)
            result = snapshot(run_id, request)
            if result.pending_form and result.pending_form.form_id == form.form_id:
                raise unavailable("Consumption of this operator form")
            return result

        scope = (_caller(request), "operator-responses", run_id, key)
        return _once(store, scope, body.model_dump(mode="json"), consume)

    @router.get("/runs/{run_id}/events", response_class=StreamingResponse,
                responses={200: {"content": {"text/event-stream": {}}}})
    def events(run_id: str, request: Request, last_event_id: Annotated[str | None, Header()] = None,
               after: str | None = None):
        store = db()
        context = store.run_context(run_id)
        reader = store.read_events
        if context["source"] == "platform":
            actor, host = trusted_host(request)
            with queue_errors():
                host.snapshot(actor, context)
            def reader(run, cursor):
                host.allow_run(actor, run, "read")
                rows = host.queue.events(run, after=cursor)
                if any(e.source != "platform" or e.plan_version != context["plan_version"] for e in rows):
                    raise PermissionError("Mismatched controller event")
                return rows
        try:
            from nightshift.events import parse_cursor, stream_events
        except ModuleNotFoundError:
            raise unavailable("Event streaming") from None
        try:
            cursor = parse_cursor(last_event_id if last_event_id is not None else after)
        except ValueError:
            raise Problem(422, "invalid_cursor", "Expected a nonnegative event sequence.") from None
        return StreamingResponse(stream_events(reader, run_id, cursor), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @router.get("/runs/{run_id}/report")
    def report(run_id: str, request: Request) -> ExperimentResult:
        context = db().run_context(run_id)
        if context["source"] == "platform":
            actor, host = trusted_host(request)
            with queue_errors():
                host.snapshot(actor, context)
        result = db().get_report(run_id)
        if result is None:
            raise conflict("The run report is pending.")
        return result

    app.include_router(router)
    return app


app = create_app()
