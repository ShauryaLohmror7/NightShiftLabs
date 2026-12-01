# A queue dispatch, December 1 at 12:26 Berlin time

Both leads confirmed foundation commit 4e945c6a2a0f32717253d70ca8916bd71d640050 in private GitHub issue 1. A01 prepared 14 clean worktrees with the locked SDK, then ran the following command once from the clean A01 checkout. The six-slot launcher advances the queue as each process finishes.

```sh
env -u OPENAI_API_KEY python3 nightshift_launch/launch_agents.py A \
  --base 4e945c6a2a0f32717253d70ca8916bd71d640050 --reuse --max-workers 6 \
  --ids A15 A07 A14 A05 A09 A03 A04 A10 A02 A06 A08 A11 A12 A13
```

A15, A07, A14, A05, A09 and A03 all started. The isolated worktrees and timestamped worker logs are siblings of the A01 checkout in its -nightshift-workers directory. Inspect each changed path and rerun its scoped tests before integration. Read A15's handoff with A07/A14 about the positional arguments of the frozen wash-check interfaces. B01 owns the platform build and has deployed no device commands from the web shell.

Evidence: fresh clone foundation suite 30 passed; local Hello World completed on SDK 0.23.0; B01 candidate 9b82209573f58a4601223500a080a5d555a57be6 passed 33 Python tests, five client tests and generated type drift checks. The production web build belongs to B05. See private GitHub issue 1 for subsequent merge turns and the controller blocker note for the missing assignment.
