# A11 resilience runner handoff

The local Hettich fixture exercises six scenarios against two direct plan revisions. With seed 7 the baseline met five expectations. It stopped on the cycle refusal. The revision met all six after its bound policy acknowledged the documented refusal and a second mock start returned. The lost observation escalated after one invocation in both versions. Scientific verification is unverified throughout. The captured plans, fixture permissions, outcomes, and all 28 local events are in the adjacent A11-comparison-evidence.json file.

## Integration

Use the following calls in the local stress-test service. A05 supplies the capability catalog for the caller's device set. A10 supplies fresh in-memory command adapters. Bind A12's RecoveryPolicy to each reviewed plan and its validation result. The sample is an action-level fault trial. It exercises the response to a fault at the selected site. Full-plan path reachability, physical cleanup, and scientific verification have their own integration gates.

```python
from nightshift.resilience import Limits, compare_revisions, discover_scenarios, run_stress_test

limits = Limits(max_attempts=3)
cases = discover_scenarios(plan, capabilities, expectations=protocol_expectations)
report = await run_stress_test(plan, cases, handler=policy.handle, limits=limits, seed=7)
before, after = await compare_revisions(
    plan, revision, cases, handler=policy.handle, candidate_handler=revision_policy.handle,
    limits=limits, seed=7,
)
```

- Supply expectations keyed by `(action_id, error)` for protocol-specific behavior. Defaults exercise a stop on a declared fault, escalation on lost state, and recovery from a known pre-dispatch outage. The cycle fixture pins recovery explicitly. Supply a stop expectation for a sustained outage when testing retry exhaustion.
- B02 can persist `report.events` and return `report.response.model_dump(mode="json")` from the frozen stress-test route. Each case has an independent run ID, ordered sequence and evidence references. A missing handler or changed site blocks the trial. A requested blind retry fails the scenario before a second invocation. Discovery raises ValueError on an ambiguous or absent target, unmatched expectation, or empty/oversized suite. Surface the input error to the caller.
- The limits default to three calls and two seconds per case. Handlers are trusted, cooperative async functions. The caller must pass the reviewed policy binding for each revision. A12's handle method exposes the decision. Its decide method also exposes the diagnostic reason and operator prompt for orchestration.
- A01 can integrate the seven paths in .brain/status/A11.json with A05 catalog 4945bba, A10 injector 571a003 and A12 policy 8c48bbf, then run the test suites in a unified checkout. The linked Git index and refs are outside A11's writable roots. Changes are available in the worktree for lead review and commit.

## Verification

The exact completed test and lint commands are in .brain/status/A11.json. A11 passed 14 tests. The combined run passed 155 tests, including the foundation protected-file check, Hello World, A05, A10, A11, A12 and both explicit A12 integration trials. In this isolated checkout the commands import sibling dependencies read-only. The broader A05 test collection also uses A04 planning. An initial run without that import path had 15 dependency failures, resolved in the recorded combined command.
