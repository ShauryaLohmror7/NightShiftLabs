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

A10 executes separate local rehearsal and execution runs. A11’s seeded trials and A12 decisions are archived with evidence IDs. A13 schedules the repaired immutable version, A09 revalidates it, and A06 produces a local-reader-bound package. The check loads its SDK entrypoint and validates the action map. A14 computes the local scientific verdict. For the single-read mean, the verifier also matches the observed settings and wells to an independent lowering of the original request and recomputes from the final run’s readings.

Read the archive with `ArtifactArchive(result.archive_root).read(result.checkpoint.run_id)` from `nightshift.evidence`. It includes checkpoints, revision lineage, original observations, recovery decisions, the schedule, generated source, action mapping, verification, and measured preparation metrics. The local execution store lasts for the call. A15 owns any future platform dispatch and requires a separately reviewed platform package and explicit approval of its immutable version.

## Isolated A02 checkout

The A02 foundation predates several dependencies. The helper loads the reviewed role packages and shared steps from Git revision `513f6ae` and B04 storage from `0527c17` into a temporary directory. It uses the checkout's locked SDK environment. Run this from the A02 root.

```sh
practice_dir=$(mktemp -d)
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py cli tests/a02/practice/reader-mean.txt \
  --state tests/a02/practice/reader-state.json --device-set sim-1 \
  --output-dir "$practice_dir/reader-practice" --archive-root "$practice_dir/evidence"
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest -q --color=no \
  tests/a02/test_runtime.py tests/a02/runner_integration.py tests/foundation w01-hello-world/tests
```
