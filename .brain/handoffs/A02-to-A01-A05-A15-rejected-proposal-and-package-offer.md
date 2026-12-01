# Rejected graphs and approved platform offers

Branch `nightshift/A02`, base `20ac779`. Changes cover the runner, A02 tests and role notes. The worker Git index, object store and refs are outside the writable roots. A01 can commit the scoped diff after review.

## A04 and A05

The original completed planning response and A04 rejection consume the first plan attempt. Only A05's planning-stage `planning.graph` error with a completed planning receipt can request an independent A04 source lowering. The existing orchestrator admits it against the remaining wall, token, plan and repair budgets. No additional Responses call is made. A03’s source spans must cover the whole input, and A04 must lower every clause to the supported unconditional single-read mean. Guardian validates this candidate before any execution. Explicit questions reach intake, and A05 grounding, capability and accounting failures retain their blocks. The runner archives A05’s response IDs, usage, grounding corrections and rejection envelope. It records the origin and version of every valid graph. A05 owns the raw provider exchange. The runner never constructs a fictitious version for a rejected response.

With the injected malformed proposal for the supplied practice input, the CLI and importable runner reported three plan attempts, two repairs, two provider requests and 99 fixture-reported tokens. The local execution returned A2 = 0.0002, H11 = 0.0095, verified mean = 0.00485. One archived example is at `/private/tmp/a02-rejection.JWAmJD/cases/test_rejected_graph_lowers_sou0/evidence`, preparation ID `8a155580-79b4-4d6e-b924-7f063fb4f44e`. A separate request adding an interlock bypass blocked at planning before any package or receipt. Provider calls in this worker used injected responses.

## A15

The controller-host entry point is `nightshift.runner.handoff.PlatformHandoff.offer(queue, actor=..., approval=...)`. See `nightshift/runner/README.md` for the callback signatures and integration example. Install the adapter as the existing canonical controller's approved-version resolver at startup. Its underlying A15 registry remains authoritative. Its additional host callbacks load the independently reviewed platform package, retrieve a current scoped observation, and authorize the authenticated operator for the complete approval. The review must identify the verified platform compilation and per-action dispatch guards for the exact digest. The local runner has no queue reference and does not create these authorizations.

The adapter requires the same team, device set, experiment, version, slug and canonical checkout digest as the operator's approval. It revalidates the reviewed schedule with A09 against current platform evidence. A context-local pin checks the A15 registry again inside its enqueue transaction before insertion. The returned receipt must match the queued event's slug and digest, including idempotent replays. A15 owns all worker operations and preflight checks. The present A06 reader practice package has a local binding. A separate verified platform artifact and controller-owner integration are prerequisites for an actual offer. No controller database, platform credentials or device endpoints were used by the offer tests.

## Reproduction

The dependency helper uses the complete integrated revision `9972997`, including A05's grounded composition and B04 storage. Run from the A02 worktree with the locked interpreter.

```sh
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest -q --color=no \
  tests/a02/test_runtime.py tests/a02/test_platform_offer.py tests/a02/runner_integration.py tests/foundation w01-hello-world/tests
```

114 passed, including 19 runner integration cases and 19 queue-offer cases. The queue spy has no platform mutation methods. The tests exercise a registry change inside enqueue, a changed shared-package digest, stale or mismatched approval, missing bound guards, local observations and local compiler binding, A09 rejection and mismatched idempotency receipt.

```sh
qa=$(mktemp -d /private/tmp/a02-grounding.XXXXXX)
git archive 9972997 tests/a05/test_model_grounding.py nightshift/model_api/examples | tar -xf - -C "$qa"
w01-hello-world/.venv/bin/python -B tests/a02/with_runner_dependencies.py pytest -q --color=no -p no:cacheprovider \
  "$qa/tests/a05/test_model_grounding.py" tests/a15/test_queue.py::test_concurrent_idempotency_and_stable_receipt \
  tests/a15/test_queue.py::test_reviewed_revision_covers_bundle_inputs
```

20 passed. A first extraction of the upstream A05 test omitted its example input. The command above includes that fixture.

```sh
ruff_bin=/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff
"$ruff_bin" check --no-cache nightshift/runner tests/a02/{test_platform_offer,runner_integration,with_runner_dependencies}.py
"$ruff_bin" format --check --no-cache nightshift/runner tests/a02/{test_platform_offer,runner_integration,with_runner_dependencies}.py
git diff --check
git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py
```

Lint and formatting passed. Both Git checks returned an empty diff or diagnostic stream.
