"""Server-side adapter to A15's durable queue. Its exclusive worker advances the jobs."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass
from typing import Protocol

from nightshift.contracts import ExecutionEvent

from .interfaces import ExecutionRequest, ObservationBatch


class _Platform(Protocol):
    source: str


class Queue(Protocol):
    platform: _Platform

    def enqueue(self, actor: str, experiment_id: str, plan_version: str, key: str) -> dict: ...
    def get(self, run_id: str) -> dict: ...
    def events(self, run_id: str, after: int = 0) -> list[ExecutionEvent]: ...


@dataclass(frozen=True)
class QueueController:
    """Bind the host's authenticated principal and version-specific authorization to A15."""

    queue: Queue
    actor: str
    authorize: Callable[[ExecutionRequest], bool]

    def submit(self, request: ExecutionRequest) -> str:
        if self.queue.platform.source != request.mode:
            msg = "request and queue sources differ"
            raise PermissionError(msg)
        if request.mode == "platform" and self.authorize(deepcopy(request)) is not True:
            msg = "actor lacks controller permission for this version"
            raise PermissionError(msg)
        receipt = self.queue.enqueue(
            self.actor, request.spec.experiment_id, request.plan.plan_version, request.idempotency_key
        )
        if (receipt["source"], receipt["plan_version"]) != (request.mode, request.plan.plan_version):
            msg = "unexpected controller receipt"
            raise ValueError(msg)
        return receipt["run_id"]

    def observe(self, receipt: str, after: int) -> ObservationBatch:
        snapshot = self.queue.get(receipt)
        return ObservationBatch(
            run_id=snapshot["run_id"],
            plan_version=snapshot["plan_version"],
            source=snapshot["source"],
            status=snapshot["status"],
            events=tuple(self.queue.events(receipt, after=after)),
        )
