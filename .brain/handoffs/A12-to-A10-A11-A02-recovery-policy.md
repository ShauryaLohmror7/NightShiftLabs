# A12 local recovery interface

Import `RecoveryPolicy` from `nightshift.recovery`. Bind one reviewed plan revision and its current Guardian verdict per local trial. Pass the capabilities from the assigned A05 catalog. A10 supplies the SDK exception and latest event from the same invocation. A11 keeps its independent call/time budget.

```python
policy = RecoveryPolicy(
    plan, capabilities, validation,
    pre_dispatch_actions=approved_action_ids,
    cycle_requirements=action_to_authorizing_requirement_id,
    max_attempts=limits.max_attempts,
)
report = await run_stress_test(plan, cases, handler=policy.handle, limits=limits)
```

- A10/A11 can use `policy.handle(plan, action, exception, event)` as the async trial handler. The caller pins independent scenario expectations before the trial. A12 uses the event and SDK exception as evidence.
- A02 can call `policy.decide(plan, action, exception, event)` for the full decision. Persist its response, failure class, reason, evidence IDs, source references and operator prompt with the run. A stop ends command dispatch. The owning phase performs only its verified safe-state procedure. Escalation terminates the trial and asks the operator to identify the device and sample state. Preserve the checkpoint until the observation is recorded and validated.
- Both permissions default to empty. Populate them from the reviewed protocol. For maintenance, the requirement linked to the Hettich start action must authorize acknowledgement and a repeat of that refused start. The caller logs the warning, verifies balance, occupant identity, door state and other spin guards, awaits acknowledgement, then attempts the start once. An uncertain or failed acknowledgement ends the sequence. A repeated refusal stops. Other declared errors stop.
- A positive local pre-dispatch observation allows bounded retry only for the reviewed reader, shaker and Hettich operations enumerated in `policy.py` and explicitly enabled for the action. Timing, occupancy, and any other phase guards must still hold. Bind a new policy when the checkpoint or plan changes. The count includes the initial attempt. A10 owns its monotonic per-trial count and A11 owns actual dispatch. A decision by itself records neither recovery nor a completed experiment.
- Local adapter evidence is the supported input for a positive retry decision. The controller would need its own observed evidence mapping and phase gates before using recovery on the event platform. The package uses the deterministic rules exclusively. The fixtures supply no priors or likelihood evidence for a Bayesian ranking.

## Verification and delivery

The A12 unit suite passed 30 tests. The branch suite passed 60, including the organizer protected-byte check. Two additional integration tests passed against A05, A10 and A11. Their local traces cover a Hettich cycle refusal followed by acknowledgement and one completed start, operator escalation on a lost reply, stops on other declared Hettich errors, and a persistent pre-dispatch outage stopping at the second allowed attempt. Ruff check and format check passed. The status file records each exact worker command.

After combining the dependencies, run the trial file explicitly with `w01-hello-world/.venv/bin/python -m pytest -q tests/a12/integration_trial.py`. Commit and integrate through A01. The six additions are listed in `.brain/status/A12.json`. Git metadata for this worktree is outside the allowed write roots.
