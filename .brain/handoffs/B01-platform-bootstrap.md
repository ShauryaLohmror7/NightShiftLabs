# B platform bootstrap

B01 maintains the App Router layout and same-origin client under `web/src/client/`. The initial studio and workcell pages demonstrate browser-local drafting and the official station reference. B06 and B09 take ownership of their pages on dispatch. B05 takes ownership of the landing, typography, visual system and dependency lock.

Use the A01 foundation in the dispatch commit as the schema authority. Use the same typed API client for fixture and runtime transports. Preserve the source and sequence of each event. Local protocol drafts and static instrument geometry are available without device access.

| Owner | Implementation path | First acceptance check |
| --- | --- | --- |
| B02 | Backend HTTP routes, path per A01 ownership | Invalid payload and unavailable execution return typed errors |
| B03 | Backend event transport | Resume after sequence without duplicate delivery |
| B04 | Backend SQLite store | Restart preserves events and immutable revisions |
| B05 | web package manifests, landing, CSS, fonts | Production build and reduced-motion rendering |
| B06 | web/app/studio | Import, edit, submit, display backend response |
| B07 | web/app/plan | Versioned graph and accessible action list |
| B08 | web/app/chaos | Show fault evidence and link its affected action |
| B09 | web/app/lab | Official station order and accessible fallback |
| B10 | web/src/workcell | Derive positions only from observed transitions |
| B11 | web/app/operator | Validate server form and prevent duplicate submit |
| B12 | web/app/schedule | Distinguish forecast from observed durations |
| B13 | web/app/reports | Link measurements and verification to evidence |
| B14 | Platform regression and benchmark preparation | Report real gate output and missing evidence |
| B15 | Browser E2E and delivery | Exercise the local UI against the local API |

Each worker owns its own status, handoff and tests. A01’s published TASKS takes precedence wherever it specifies a different path. Post changes to contract or ownership in GitHub coordination issue 1 before making them. A15 owns platform execution.

## Integrated workbench

B02 through B15 have delivered their original assignments. B15 reached its worker time limit, and B01 reviewed and tested the preserved implementation. B01 owns full-stack integration, runtime connectivity, SQLite and evidence integrity, browser testing, and the continued localhost service. A01 owns the agent runtime and canonical contracts. A15 owns platform execution and the assigned workcell.

| Workspace | Verified path |
| --- | --- |
| Studio and Planner | Select seven official protocols or upload custom text. The local API creates an experiment, runs planning and validation, and persists the selected revision. Archived provider practice carries its recorded model receipts. |
| ChaosLab and Optimizer | Open the selected rehearsal or published practice to inspect fault decisions, revision evidence and scheduling. Observed timelines and optimizer forecasts carry separate labels. |
| Mission Control | Open a specific platform capture or follow a trusted controller job. The viewer replays reported transfers and instrument intervals with selectable schematic motion. PF400 target inventory and run-scoped measured axes have independent provenance. |
| Operator Console and Results | Local operator responses and report export passed a real browser lifecycle. Published platform forms and observations retain their source. A trusted controller session is required for live platform answers and launches. |
| Benchmark center | All eight levels list their available runs, IDs, timings, report artifacts and independent verdicts. |

The loopback frontend is at http://127.0.0.1:3100 and the API at http://127.0.0.1:8100/api/docs. The local workbench can execute an entire local experiment and display its results. Genuine laboratory evidence is available on localhost through A15's published captures. Starting a new genuine run from the browser also needs A15's active controller binding, an approved package and an authorized operator session.

The current state of every capture is available at /api/levels. Benchmarks and scientific verification can advance independently of frontend releases. The timed-run outcome awaits the organizer and the assigned controller.
