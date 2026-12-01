# Known level coverage and pipeline handoff

The development workers keep their existing sessions. A15 owns all platform mutations. A01 operates its single serialized queue in the configured controller checkout. B01 owns the UI, API and level register rendering.

| Level | Owner | Workflow | First acceptance |
| --- | --- | --- | --- |
| 1 | A15 / A07 / A14 | w02-wash-check | Local full decorated run passed, exclusive Hello World then Level 1 queue reserved. Acquire actual operator confirmations and readback for platform evidence. |
| 2 | A07 | w03-spin-down | Test three weighing cap, balance boundary, cycle error and cleanup. |
| 3 | A14 | w04-standard-curve | Test both reads, timing, disagreement branch and all 30 reconstructed sample results. |
| 4 | A04 | w05-lights-out | Integrate guarded A08 transfers, balanced VSpin, reader, plate and counterweight history. |
| 5 | A03 | w06-manual-read | Test exact official forms, lid stop, read selection, spill cleanup and teardown. |
| 6 | A08 | w07-kinetic-read | Verify parallel phases, prewarm stream, five actual-time reads, incubator moves and rates. |
| 7 | A07 | w08-five-plates | Construct the five-plate timed protocol while A13 finishes the general scheduler and exercise hard windows with a virtual clock. |
| 8 | Fresh timed agent | Organizer request at 15:15 Berlin | Exact request, event key, isolated official transcript/usage, 16:00 stop. Development swarm does not author the unseen solution. |

A02 provides the closed-loop runner and checkpoint sink. A05 provides optional authenticated model composition. A09 provides B02 Services composition. A10 supplies mock execution. A11/A12 cover local fault trials, deterministic recovery and assumption-labelled diagnosis. A06 compiles the supported action graph and reports unsupported actions. B04 owns server transactions. B14/B15 own timed-run and delivery records.

Current development stage and its full history live under evidence/development/level-N/status.json. Real captures belong under evidence/platform/level-N. Archive orchestration checkpoints with nightshift.evidence.ArtifactArchive(root).checkpoint(snapshot) and stage outputs with record(run_id, kind, payload, source=...). record_workflow(run_id, package_dir) captures only generated sources and package files. Use local application-private storage for ongoing development artifacts. Review exports before publication.
