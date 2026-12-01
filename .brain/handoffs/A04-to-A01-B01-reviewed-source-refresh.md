# Level 2 and Level 7 source checkpoint repair

Branch `nightshift/A04`, base `72ad8ce`. The two reviewed package pins, source extractor and scoped tests are ready for A01 integration. The default local `POST /api/experiments/{id}/plan` returned 201 for all seven official texts. Stored versions reconstructed through `plan_checkpoint(spec, plan)`. The dedicated review verdict blocked device execution for every version.

## Digests for immutable republication

The package hashes were independently measured with `ArtifactArchive.record_workflow` in a temporary directory. The manifest is the canonical JSON object from `reviewed_manifest(spec)`. The plan and checkpoint hashes below use the original archive experiment IDs `level-2` and `level-7` and the archive's compact UTF-8 JSON representation.

| Object | Level 2 SHA-256 | Level 7 SHA-256 |
| --- | --- | --- |
| Package | `d385bfc71240146592be19977fc2d81220c2d4fa23cfb6581aa85336a0e49f1b` | `ef3b929d34f072c016d3fa4d8991508cd6ee5184abaa8e697cea00e81884e272` |
| Source manifest | `560f86f35946834445ea4270ebcf01e5db5ef50f5198644d677e66a46ca1292a` | `3422a6597c16ab3072730f9b19b0b6156a5a3331196a08aef3d5c545e1bc8077` |
| Plan | `71ee81b2cdfb18f534a3e490ae82228438d25aaceb996dc47e3da7c71544bb52` | `657d24edb0a934b02a3c303354cd139fb6d6a7af18e660c48e303f171d69d9d9` |
| Reviewed checkpoint | `4443b6ec1dee367a341b92639a23c9eb2ca7c9a567da94abd0ee9df96ef782c4` | `da1b17aa3d26b7868f6f05802360b99c1213ece890aa57bceff7a1d3ebfa019f` |

Level 2 phase 03 emits `hettich.spin.completed` at `w03-spin-down/src/w03_spin_down/phase_03_spin.py:57` after the successful spin returns. Its timestamp comes from the successful attempt's `ended_at`. A returned cycle-limit acknowledgement and the refused first attempt are included on the recovery path. Local instrument-double tests cover direct success, recovered success and interrupted spins. Source checkpoints supply the phase file hash. Actual run receipts come from the run log.

Level 7 declares the Prefect entrypoint at `w08-five-plates/src/w08_five_plates/workflow.py:7`. Its lazy sibling import at line 8 and awaited `.fn()` call at line 11 reach the native SDK definition in `protocol.py:16`. The checkpoint's `protocol_delegate` records all three references. The five phase calls retain their locations and enclosing pair loop in `protocol.py`, their zero-retry Prefect definitions, and the RESULT log reference at line 38.

All seven official paths are supported. The fallback is scoped to the pinned Level 7 package and its declared delegate. A changed package digest blocks rebuilding. Absolute or parent imports, replacement modules, other dispatch expressions, unresolved phase calls and unsupported fallback decorators also fail source inspection. The tests exercise that second check using temporary copies. Normal reconstruction reads source without importing the workflow.

A read-only comparison with `evidence/development` reproduced the archived plans and checkpoints for Levels 1 and 3–6 exactly. The existing Level 2 and 7 versions return a blocked lineage verdict against the new source. A01 owns the new immutable archive entries. The shared Git metadata is outside A04's writable roots, so A01 also owns the commit.

## Verification

```sh
w01-hello-world/.venv/bin/python -B -m pytest --import-mode=importlib -q -rs --color=no tests/a04
# 79 passed, including all seven default /plan requests and nine replacement cases

PYTHONPATH=shared/src:w03-spin-down/src:w08-five-plates/src w01-hello-world/.venv/bin/python -B -m pytest --import-mode=importlib -q --color=no w03-spin-down/tests/test_spin_down.py w08-five-plates/tests/test_five_plates.py
# 42 passed with local device doubles

w01-hello-world/.venv/bin/python -B -m pytest --import-mode=importlib -q -rs --color=no tests/foundation tests/a09
# 103 passed, 2 skipped (optional Responses transport dependency and scheduler-absent case)

/Users/shaur/.cache/uv/archive-v0/RCncUkqVU_WT2gsT/ruff-0.16.7.data/scripts/ruff check --no-cache nightshift/planning tests/a04
git diff --check
# Both passed
```
