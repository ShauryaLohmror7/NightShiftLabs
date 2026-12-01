# Selective advancement on the canonical A15 queue

Branch `nightshift/A02` at `8d954cb`. A01 explicitly assigned `nightshift/controller/queue.py` and `nightshift/controller/__main__.py` for this change. The other scoped paths are `tests/a02/test_selective_tick.py` and this handoff. The shared Git metadata is outside the worker’s writable roots. A01 can review and commit these four files. The queue hunk is confined to `Controller.tick`.

## Operator use

On the designated controller, pass the exact **local run ID** from the approved enqueue receipt.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller tick --run-id "$local_run_id"
```

This advances one queued, unstarted job when every other outstanding job is untouched. A foreign, unknown, finished or already-started ID cannot start a job. A selection conflict exits 1 with a JSON diagnostic on stderr. A second targeted tick on the same started job reports its held reservation. Continue with ordinary `tick` or `watch`. After a normal completion, ordinary ticks resume FIFO among untouched jobs.

Selection runs under the existing cross-process worker lock. The queue reads its persisted reservation first, the selected ID second, and enqueue order third. An untouched job has queued status and checkpoint and has neither a remote ID nor an operator form. The existing deploy/start intent commits, approval lookup, both digest preflights and dependency check apply to the selected job. If its prerequisite is still queued, both jobs stay queued. A terminal unsuccessful prerequisite follows the existing stopped-job rule. Lost mutation receipts, operator pauses and unreleased failures retain their reservation. Use A15’s existing attach, respond or release procedures as appropriate.

## Verification

```sh
w01-hello-world/.venv/bin/python -B -m pytest -q --color=no \
  tests/a02/test_selective_tick.py tests/a15/test_queue.py tests/a15/test_export.py \
  tests/a15/test_receipted_identity.py tests/a02/test_platform_offer.py
```

80 passed, including 17 new selective-tick cases. Tests used temporary SQLite databases and fake platforms. They cover later-job selection, restart, FIFO recovery, pending intents, failed and paused reservations, held operator forms, unknown and foreign IDs, dependency outcomes, approval changes, repeat requests, concurrent workers, CLI conflicts and watch behavior.

```sh
for trial in {1..10}; do
  w01-hello-world/.venv/bin/python -B -m pytest -q --color=no -p no:cacheprovider \
    tests/a02/test_selective_tick.py -k 'competing or concurrent' || exit 1
done
```

Both race tests passed on all ten runs. One races two different selected IDs. The other starts an ordinary tick before the selected worker finishes deploying and confirms only the selected run starts.

```sh
w01-hello-world/.venv/bin/python -B -m nightshift.controller tick --help
git diff --check
git diff --exit-code event-v1 -- AGENTS.md scripts/deploy.py shared/src/shared/devices.py
```

CLI help lists the optional argument and exits 0. Both Git checks passed. Only fixture commands were exercised. An actual queue advancement is an operator action on the designated controller.
