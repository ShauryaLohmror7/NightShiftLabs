# Live file publication and W03 spin receipts

The scoped diff on `nightshift/A15` is based on `72ad8ce`. A01 owns active publication. From the integrated checkout, start a follower for the **local controller job ID** as soon as the job exists.

```sh
w01-hello-world/.venv/bin/python -m nightshift.controller.export "$local_run_id" --follow
```

The follower reads the controller SQLite DB in read-only mode. A01's existing observer supplies the DB updates. An optional `--db "$database"` selects another local database. A static copy remains static. The default one-second poll checks the selected job's receipt, status and last controller sequence. Use `--interval 0.5` for a half-second poll. The minimum interval is 0.25 seconds.

**B01 discovery.** The follower waits for remote identity and publishes atomically at `evidence/platform/level-N/<platform-run-id>.json` on qualifying observations, including RUNNING and PAUSED. Existing B01 discovery picks up this path on its next scan. Idle polls, private-only checkpoints and whitespace differences preserve the file's modification time. A measured device update was visible through B01's unmodified level listing and canonical importer before the offline fixture completed.

**Replay and reconnect.** Standard output is newline-delimited sanitized ExecutionEvent JSON. The file is visible before events are emitted. Event IDs are controller-issued and sequences are the dense, public, per-run cursor. Reconnect with the same local ID and `--after "$last_public_sequence"`. A fresh consumer can omit the cursor to replay history. Each cursor is emitted once per invocation. The file contains the full latest projection, including any subsequently established links on earlier observations. A terminal observation ends the follower immediately after its available events. A separate export can collect subsequent database additions. `--update-register` is optional.

A reconnect preserves an equivalent verified publication without downgrading or reusing its verdict. A fresh matching report is required for changing its evidence. A snapshot with missing rows, conflicting prior event IDs or values, or fewer public fields cannot replace a richer publication. In that case the command exits with a diagnostic and leaves the existing file intact. The follower also rejects rebinding the selected job to another remote or level. One-shot export retains its path-only stdout contract.

**A14 spin input.** Future reviewed `w03-spin-down` captures support `hettich.spin.completed` for action `spin-down` on the exact assigned Hettich display name. The public payload retains `attempts` in dispatch order with the full returned SDK settings, source start/end clocks and outcome. Direct standstill requires an explicit null acknowledgement. Recovery requires an actual first `MaxCyclesPassedError`, a returned acknowledgement between attempts, and a final standstill. The final end instant must match the event instant. Commands with differing dispatched settings retain those differences. Conflicting valid logs keep their separate log IDs. A RESULT, permission to spin, or missing completion log supplies no command evidence. An independent report owns the scientific verdict.

The fixture suite passed 123 tests and the W03 emitter suite passed 19. Exact commands and changed paths are in `.brain/status/A15.json`. A15 used temporary fixtures only.
