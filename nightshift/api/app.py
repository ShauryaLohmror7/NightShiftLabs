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

from .errors import Problem, conflict, register_errors, unavailable
from .foundation import CONTRACT_ROOT, fixture_router
from .models import (
    CreateExperiment, Experiment, ExperimentDetail, OperatorResponse, Revision, RunReceipt, RunSnapshot,
    EvaluationRecord, ExperimentSummary, RunContext, StressResult, VersionRequest, Versions,
)
from .services import Services, installed_services
from nightshift.platform.implementations import implementation_router
from nightshift.platform.smoke import smoke_router
from nightshift.platform.levels import level_router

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


def _once(store, scope, payload, mutate: Callable):
    with store.transaction():
        receipt = store.get_receipt(*scope, payload)
        if receipt is not None:
            return receipt
        response = mutate().model_dump(mode="json")
        return store.save_receipt(*scope, payload, response)


def _caller(request):
    # This app serves one local workbench. A trusted ASGI auth layer may supply
    # a distinct non-secret principal; HTTP headers do not set ASGI state.
    return getattr(request.state, "nightshift_caller", "local-workbench")


def _platform_gate(request):
    if getattr(request.state, "nightshift_controller", False) is not True:
        raise Problem(403, "unauthorized", "Platform actions require the designated execution controller.")
    raise unavailable("The approved-version controller queue")


def create_app(*, store=None, db_path: str | Path = "instance/nightshift.sqlite3",
               services: Services | None = None, platform_services: Services | None = None,
               fixture_root: Path = CONTRACT_ROOT,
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
    app.include_router(level_router())
    app.include_router(smoke_router())
    errors = {status: {"model": ErrorEnvelope} for status in (403, 404, 409, 422, 503)}
    router = APIRouter(prefix="/api", responses=errors)

    def db():
        return _required(store, "Experiment storage")

    app.include_router(implementation_router(lambda id: db().get_experiment(id)["protocol_text"]))

    @router.get("/experiments")
    def experiments() -> list[ExperimentSummary]:
        return [ExperimentSummary(**item) for item in db().list_experiments()]

    @router.get("/experiments/{experiment_id}/runs")
    def experiment_runs(experiment_id: str) -> list[RunReceipt]:
        return [RunReceipt(**item) for item in db().list_runs(experiment_id)]

    @router.get("/experiments/{experiment_id}/evaluations")
    def evaluations(experiment_id: str, plan_version: Annotated[Text | None, Query()] = None) -> list[EvaluationRecord]:
        return [EvaluationRecord(**item) for item in db().list_evaluations(experiment_id, plan_version)]

    @router.get("/experiments/{experiment_id}/evaluations/{evaluation_id}/events")
    def evaluation_events(experiment_id: str, evaluation_id: int) -> list[ExecutionEvent]:
        return db().evaluation_events(experiment_id, evaluation_id)

    @router.get("/runs/{run_id}/context")
    def run_context(run_id: str) -> RunContext:
        return RunContext(**db().run_context(run_id))

    @router.post("/experiments", status_code=201)
    def create(body: CreateExperiment) -> Experiment:
        return Experiment(**db().create_experiment(uuid4().hex, body.protocol_text, body.mode))

    @router.get("/experiments/{experiment_id}")
    def detail(experiment_id: str) -> ExperimentDetail:
        return _experiment(db(), experiment_id)

    @router.post("/experiments/{experiment_id}/plan", status_code=201)
    def plan(experiment_id: str, body: Revision) -> WorkflowPlan:
        store = db()
        experiment = _experiment(store, experiment_id)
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
        callback = _required(getattr(selected, method), service)
        try:
            result = callback(detail.spec, plan)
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
            _platform_gate(request)

        def start():
            plan = _head(store.list_versions(experiment_id), body.plan_version)
            start_mock = _required(bindings("local_mock").start_mock, "Local mock execution")
            run_id = uuid4().hex
            store.create_run(run_id, experiment_id, plan.plan_version, "local_mock")
            start_mock(store, run_id, plan)
            run = RunSnapshot(**store.get_run(run_id))
            return RunReceipt(**run.model_dump(exclude={"pending_form"}))

        scope = (_caller(request), "execute", experiment_id, key)
        return _once(store, scope, body.model_dump(mode="json"), start)

    @router.get("/runs/{run_id}")
    def snapshot(run_id: str) -> RunSnapshot:
        return RunSnapshot(**db().get_run(run_id))

    @router.post("/runs/{run_id}/operator-responses")
    def respond(run_id: str, body: OperatorResponse, request: Request, key: Key) -> RunSnapshot:
        store = db()
        source = snapshot(run_id).source
        if source == "platform":
            _platform_gate(request)
        if source == "replay":
            raise conflict("A recorded run cannot accept operator answers.")

        def consume():
            form = snapshot(run_id).pending_form
            if form is None or form.form_id != body.form_id:
                raise conflict("This form is no longer pending.")
            _answers_match(form.fields_schema, body.answers)
            accept = _required(bindings("local_mock").respond_mock, "The local operator response handler")
            accept(store, run_id, body.form_id, body.answers)
            result = snapshot(run_id)
            if result.pending_form and result.pending_form.form_id == form.form_id:
                raise unavailable("Consumption of this operator form")
            return result

        scope = (_caller(request), "operator-responses", run_id, key)
        return _once(store, scope, body.model_dump(mode="json"), consume)

    @router.get("/runs/{run_id}/events", response_class=StreamingResponse,
                responses={200: {"content": {"text/event-stream": {}}}})
    def events(run_id: str, last_event_id: Annotated[str | None, Header()] = None,
               after: str | None = None):
        store = db()
        store.get_run(run_id)
        try:
            from nightshift.events import parse_cursor, stream_events
        except ModuleNotFoundError:
            raise unavailable("Event streaming") from None
        try:
            cursor = parse_cursor(last_event_id if last_event_id is not None else after)
        except ValueError:
            raise Problem(422, "invalid_cursor", "Expected a nonnegative event sequence.") from None
        return StreamingResponse(stream_events(store.read_events, run_id, cursor), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @router.get("/runs/{run_id}/report")
    def report(run_id: str) -> ExperimentResult:
        result = db().get_report(run_id)
        if result is None:
            raise conflict("The run report is pending.")
        return result

    app.include_router(router)
    return app


app = create_app()
