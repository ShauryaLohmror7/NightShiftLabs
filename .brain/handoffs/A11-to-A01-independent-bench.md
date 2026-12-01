# A11 independent reader and centrifuge checks

On branch `nightshift/A11`, the local bench fixture tested two independent plates at the reader and centrifuge, with a separate counterweight. Guardian rejected the parent’s read while the carrier was extended. A04 inserted a retract action and made the read depend on it. The source protocol, well selection, spin action and parent stayed byte-for-byte identical in the relevant serialization. Guardian accepted the child and revalidated the A13 schedule against it.

| Development observation | Result | Source |
| --- | --- | --- |
| Responses matching nine pinned scenarios, same seed 23 | Parent 4/9, revision 9/9. The failed parent preflight caused the policy to stop. Four scenarios expected a stop. | Local A10 injections and A11 event traces |
| Cycle refusal | Revised policy acknowledged once. The second mock start returned. | Injected fault |
| Missing outcome | One command attempt, followed by operator escalation | Injected fault |
| Persistent outage at the newly added retract action | Two pre-dispatch refusals, then stop under the two-attempt limit. This extra case is outside the paired nine. | Injected fault |
| Ranking restricted to cycle and door faults | Cycle ranked first at 6/7 given the fixture’s closed-door observation and stated priors and likelihoods. With no door observation A12 returned unknown. The uncertain command outcome still escalated. | Estimate using synthetic assumptions |
| Serial and optimized completion | 106 s and 95 s estimated. The 3 s retract and 8 s read fit inside the independent 95 s spin reservation. Measured duration is null. | A13 estimate |
| Scientific verification | Unverified | Local fixture |

The negative controls also rejected reuse of the parent’s review after changing the protocol and rejected a candidate with overlapping reader reservations. Removing the rotor counterweight location blocked both validation and scheduling.

## Evidence and reproduction

A01’s native archive under `A11-bench-development/` contains 12 SHA-256 verified objects for run `a11-reader-centrifuge`. The development summary digest is `f8c923c6159df7531d99c54b0f34e23458a12b9ac7ba07b97796e872406ea778`. Its input references resolve to the original protocol, checkpoint, parent, revision, review, fault traces, ranking and schedule. The implementation record pins the A11 checkout, test file and four A13 source files at digest `ce6d2efd7bccd61cebaa8bd5ceb988f5b410fa76c7fbfa18ab8490e9eb2e891f`. Full scenario rows resolve to sequenced local events.

From this worktree the A10/A11/A12 checks passed 35 tests, including all four new cross-module tests. The A02-owned runner independently passed 12 reader tests with its existing temporary dependency harness. Both commands use local fixtures.

```sh
w01-hello-world/.venv/bin/python -B -c 'import nightshift, pytest; nightshift.__path__.append("../A13/nightshift"); raise SystemExit(pytest.main(["-q", "--color=no", "-p", "no:cacheprovider", "tests/a10/test_adapter.py", "tests/a11", "tests/a12/integration_trial.py"]))'
w01-hello-world/.venv/bin/python -B ../A02/tests/a02/with_runner_dependencies.py .. pytest -q --color=no -p no:cacheprovider ../A02/tests/a02/runner_integration.py
```

A01 can review and commit the follow-up alongside the A13 scheduler. Its source was imported read-only from the sibling worktree because the A11 base does not contain it. In an integrated checkout the first suite runs directly with `python -m pytest -q tests/a10/test_adapter.py tests/a11 tests/a12/integration_trial.py`. The linked Git index is outside A11’s write permissions.
