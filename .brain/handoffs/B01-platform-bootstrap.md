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
