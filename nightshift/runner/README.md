# Local protocol runner

From an integrated checkout with the locked workflow environment, run the supplied two-well practice protocol.

```sh
practice_dir=$(mktemp -d)
w01-hello-world/.venv/bin/python -m nightshift.runner tests/a02/practice/reader-mean.txt \
  --state tests/a02/practice/reader-state.json --device-set sim-1 \
  --output-dir "$practice_dir/reader-practice" --archive-root "$practice_dir/evidence"
```

The protocol and state are separate inputs. The example uses a synthetic reference plate on an extended reader carrier and explicit duration estimates in seconds. The command scope is the fixture catalog. Supply the actual assigned set when applicable. The output directory must be new or empty. Its basename becomes the project slug.

Stdout is one JSON record with absolute input paths, requested and generated package paths, plan versions, preparation run ID, execution receipt and scientific report. Exit 0 means a verified local result, 1 means a terminal failed or unverified scientific verdict, and 2 means the runner blocked. Check `blocked_at`, `owner` and `error` for the responsible stage and evidence. Scheduled durations are estimates. When A10 blocks a plan containing an anchored window, `timing_review` records the independent scheduling analysis. Timing feasibility alone does not clear the execution guard.

## Python and evidence

```python
from pathlib import Path
from nightshift.orchestration import Limits
from nightshift.runner import run_protocol

result = run_protocol(
    Path("tests/a02/practice/reader-mean.txt"),
    state_path=Path("tests/a02/practice/reader-state.json"),
    device_set="sim-1",
    output_dir=Path("reader-practice"),
    archive_root=Path("evidence"),
    limits=Limits(max_plans=3, max_seconds=120),
)
```

The default path uses A03/A04’s deterministic extraction and planning. To use A05’s event-model composition, supply `model` and an injected `create_response` callable, or explicitly enable its server-side model client with `--model MODEL --use-openai`. This runner uses A05 development accounting. The official timed session has separate organizer usage and transcript requirements. The synchronous Python function is suitable for a CLI or a backend worker thread.

A10 executes separate local rehearsal and execution runs. A11’s seeded trials and A12 decisions are archived with evidence IDs. A13 schedules the repaired immutable version. A09 revalidates that schedule, and A06 uses its intervals to set the phase completion order in the local-reader-bound package. The check loads the SDK entrypoint and validates the action map. A14 computes the local scientific verdict. For the single-read mean, the verifier also matches the observed settings and wells to an independent lowering of the original request and recomputes from the final run’s readings.

`Services.compile_plan` and `Services.repair_compilation` can each declare a keyword-only `schedule` parameter to receive a detached copy of the revalidated checkpoint schedule. Existing positional callbacks keep their original arguments. Resuming observation uses the stored execution receipt and schedule.

Read the archive with `ArtifactArchive(result.archive_root).read(result.checkpoint.run_id)` from `nightshift.evidence`. It includes checkpoints, revision lineage, original observations, recovery decisions, the schedule, generated source, action mapping, verification, and measured preparation metrics. The local execution store lasts for the call. A15 owns any future platform dispatch and requires a separately reviewed platform package and explicit approval of its immutable version.

## Rejected model proposals

A completed A04 `planning.graph` rejection consumes a plan attempt. If the run still has time, tokens, plan attempts and repairs, A04 may independently lower the original source. Recovery covers an unconditional single absorbance read and mean, its reader carrier operations and explicit result fields. It requires source spans covering the full request. The recovered candidate passes through Guardian and every remaining local gate. A failed grounding check, unresolved planner question or unsupported instruction blocks progression. A05 owns the model transport, token receipts and intake grounding.

The CLI includes `plan_attempts`, `rejections`, `repairs` and `tokens_used`. The archive links `model_requests` and `model_proposal_rejection` to the provider response ID when supplied. Each candidate has a `plan_origin` entry. The first valid source-lowered graph has no parent version because the rejected proposal never acquired one. Later Guardian repairs retain that graph as their parent.

## Offering a platform package to A15

The local CLI produces a fixture-bound package. The separate `nightshift.runner.handoff.PlatformHandoff` API belongs on the authenticated A15 controller host. At startup, bind the adapter as the existing canonical controller's `approved` resolver. Supply the original A15 registry, trusted platform review loader, current scoped observation reader and operator authorization service. The review loader must attest the exact package bytes, plan, spec, schedule and implemented dispatch guards from an independent platform review. The observation reader must return current controller evidence for the requested assignment.

```python
from nightshift.runner.handoff import OperatorApproval, PlatformHandoff

handoff = PlatformHandoff(
    approved=registry.lookup_slug_and_revision,
    load_review=reviews.load_verified_platform_package,
    observe=observations.read_current_assignment,
    authorize=permissions.verify_operator_approval,
)
# At the existing A15 Controller construction site, pass approved=handoff.
# In the authenticated request handler, parse the operator's explicit approval.
approval = OperatorApproval.model_validate_json(operator_approval_json)
receipt = handoff.offer(canonical_queue, actor=authenticated_operator, approval=approval)
```

An approval names the operator, approval ID, team, device set, experiment ID, exact plan version, workflow slug and A15 reviewed revision. The host checks authorization for this full identity. The handoff checks A15's checkout digest, revalidates the schedule with A09 against a connected platform observation, and requires review coverage of each dispatch guard. A15 compares the registry again inside enqueue. A repeated offer uses the same approval ID and checks the durable queued event for the exact slug and digest. A15's worker owns preflight, deployment and execution. If receipt reconciliation fails, inspect the existing job using its approval key before another offer.

## Isolated A02 checkout

The helper loads the integrated role packages, including the schedule-aware A06 compiler, B04 storage and shared steps from Git revision `35bf282` into a temporary directory. It uses the checkout's locked SDK environment. Run this from the A02 root.

```sh
practice_dir=$(mktemp -d)
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py cli tests/a02/practice/reader-mean.txt \
  --state tests/a02/practice/reader-state.json --device-set sim-1 \
  --output-dir "$practice_dir/reader-practice" --archive-root "$practice_dir/evidence"
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest -q --color=no \
  tests/a02/test_runtime.py tests/a02/test_platform_offer.py tests/a02/runner_integration.py tests/foundation w01-hello-world/tests
```
