# A15 collector and A14 verifier handoff

For future runs of `w03-spin-down`, phase 03 emits one structured completion receipt after the successful Hettich step returns at standstill, before the first unload. Collect the line from that platform run using its log ID. The prefix is `NIGHTSHIFT_EVENT `. Join the receipt to the platform run using the collector's run identity. The action ID is stable within that run.

| JSON field | Source and meaning |
| --- | --- |
| `kind` | `hettich.spin.completed` |
| `action_id` | `spin-down` |
| `device_id` | Assigned Hettich display name |
| `timestamp` | Same UTC instant as the final attempt's `ended_at` |
| `payload.attempts[]` | Dispatch order. Each object has exactly `started_at`, `ended_at`, `settings`, `outcome`. Timestamps bracket `rotor.start()`. |
| `settings` on each attempt | Actual keyword arguments used by the preceding successful `rotor.update(**settings)`: `rcf_mode`, `target_rcf`, `target_speed`, `radius`, `runtime`, `ramp`, `brake`, `brake_cutoff_speed`, `time_at_speed`. Types and SDK field names are preserved. |
| `payload.acknowledgement` | JSON null on direct success. After maintenance recovery, an object with `outcome` equal to `returned` and `at` equal to the UTC time immediately after the acknowledgement step returned. |

Direct success has one attempt with outcome `standstill`. Recovered success has two attempts with outcomes `MaxCyclesPassedError`, then `standstill`. The first refusal ends before the acknowledgement return, which precedes the second start. Preserve timestamp precision. The official RESULT field `spin.max_cycles_acknowledged` can be checked against this branch; compare the settings to the successful attempt's actual arguments, including the `runtime` to `runtime_s` and `target_rcf` to `rcf` mappings.

An absent receipt supplies no evidence of standstill or settings. Balance stops and interrupted spins produce no completion receipt. This addition applies to a new run using the reviewed source. The controller's capture and the independent verifier require their respective owner's integration.
