# AGENTS.md — Workflow Authoring Rules

This document defines the rules that AI coding agents **and human developers** MUST follow
when creating or modifying workflows in this repository. It codifies the UniteLabs
three-layer workflow taxonomy.

---

## Event Rules (The Next Experiment Hackathon)

These rules apply to every team at the event. They come before the other rules in this file.

1. Use only the devices of your device set. `DEVICE_SET` in `.env` names your set, `sim-1` to
   `sim-10`. The devices of set `sim-N` are the devices whose display name on the platform ends
   with `Sim N`, for example `BioShake 3000 elm - Sim 3` for `sim-3`.
2. Call `check_device(device)` from `shared.devices` in each `_helpers.py` function, before the
   function connects to a device. It takes a service ID or a display name and returns the
   service ID. Connect with `Client().get_service(service_id)`.
3. Set `TEAM_NAME` in `.env` before you deploy. `scripts/deploy.py` stops without it.
4. Deploy only with `scripts/deploy.py`. The script adds the tag `team:<TEAM_NAME>` and puts
   `[<TEAM_NAME>]` in front of the display name. The organizers find your runs by this tag.
5. Do not change, start, or delete a workflow of another team. All teams share one tenant.
6. Get SDK and platform facts from the UniteLabs docs MCP server, `https://docs.unitelabs.io/mcp`.
   If a docs page and the installed SDK do not agree, the installed SDK is correct.
7. Do not commit `.env`. It contains your client secret. `.gitignore` already excludes it.
8. Do not change the protected files and sections below.

### Protected Files (Scoring)

The scoring uses these files and sections. Do not change, move, rename, or delete them. An agent
that works in this repository must not edit them. If a task seems to need a change to one of them,
stop and tell the team.

<!-- protected-files:start -->
- `scripts/deploy.py`
- `shared/src/shared/devices.py`
- `AGENTS.md`: the sections "Event Rules (The Next Experiment Hackathon)" and "Protected Files (Scoring)"
<!-- protected-files:end -->

You can add files next to them, and you can add sections to `AGENTS.md`.

The judges check each team's repository before they score it. The check compares the protected
files and sections with the repository as published, byte for byte. The organizers also check the
devices and the team tag of each run on the platform.

---

## Event Notes

These notes explain the event rules. They are not protected. Add your own sections after this one, not
inside "Event Rules": the judges compare that section up to this heading.

- **Your devices.** Your team has its own device set: its own devices, its own workcell, and its own robot
  arm. `DEVICE_SET` in `.env` names it, and the display names of its devices end with its suffix (`Sim 3` for
  `sim-3`). `shared/src/shared/devices.py` maps each set to its suffix. Devices of other sets
  belong to other teams. Do not use them, and do not change their state or their teach points.
- **Device reference.** [DEVICES.md](DEVICES.md) lists the commands, rules, and simulation behaviour of each
  device type.
- **Operator steps.** Use `operator_confirm()` and `ask_operator()` from `shared.utils.operator_input`, in a
  phase. Both log the prompt with the prefix `OPERATOR ACTION REQUIRED:`.
- **Deploy the level workflows without `--channel`.** `scripts/deploy.py --channel dev` adds `[DEV]` to the
  display name, and the scoring does not find a workflow with that name.
- **Local runs need the full path of `.env`:** `uv run --env-file "$PWD/.env" --directory <workflow> workflow`.
- **Protected files.** `scripts/check.py` ignores trailing white space when it compares the "Event Rules"
  section, but the judges compare the protected files and sections byte for byte. Do not touch them at all, not
  even to reformat them.
- **Phases in parallel.** Start 2 `@phase` calls at the same time from the `@workflow` with `asyncio.gather`.
  Each phase is its own node on the run timeline. This pattern ran on the platform in the level 6 reference:

  ```python
  @workflow(name="Kinetic Read")
  async def kinetic_read_flow() -> None:
      barcode = await phase_setup()
      mix, prewarm = await asyncio.gather(phase_mix(), phase_prewarm())  # both run at the same time
      await phase_settle(prewarm)
  ```

  The 2 phases must use different devices. A phase that follows a device stream (for example the Hettich
  temperature) reads it with `async with stream as sub:` and stops when the value is reached.

---

## Getting Started

### Read first

1. [README.md](README.md): the setup, and the event page with the client secret.
2. [CHALLENGE.md](CHALLENGE.md): the story, the 8 levels, and what every level needs (devices, operator steps,
   the `RESULT` line).
3. The protocol of your level in [challenges/](challenges/).
4. [DEVICES.md](DEVICES.md): the commands, rules, and simulation behaviour of each device, and the teach points.
5. [JUDGING.md](JUDGING.md): who decides, the optional benchmark, the timed run, and the handover.

This file tells you how to write the code.

### Set up once

- `.env` from `.env.example`. Add `CLIENT_SECRET` from the event page, `TEAM_NAME` and `DEVICE_SET` from your
  team's row in the team sign-up sheet (link on the event page), and `OPENAI_API_KEY`.
- `uv sync --directory w01-hello-world`, then `uv run --directory w01-hello-world workflow`.
- `uv run scripts/deploy.py w01-hello-world`, then `uv run scripts/run.py start w01-hello-world --follow`. The
  run waits 1 to 2 minutes for a worker, then completes.

### One level, step by step

1. Make a workflow `wNN-<name>/` (see "Adding a New Workflow"). Set `display_name = "Level N"` in
   `[tool.unitelabs.workflow]`: the scored run finds the workflow by this name.
2. Write phases, steps, and helpers by the rules below. Build device names from `DEVICE_SET`
   (`shared.devices`), and call `check_device()` before each connection.
3. Log the result as one line: `RESULT ` and the JSON of the protocol's "Result" section.
4. Run it locally on your devices: `uv run --env-file "$PWD/.env" --directory wNN-<name> workflow`.
5. `uv run scripts/check.py`.
6. Deploy: `uv run scripts/deploy.py wNN-<name>`. Do not add `--channel`.
7. Run it on the platform: `uv run scripts/run.py start wNN-<name> --follow`. When the run waits for an operator,
   the script prints the instruction and the form and exits with code 3. That is normal. Answer with
   `uv run scripts/run.py resume <run-id> --data '{"field": value}' --follow`. A plain confirmation needs no
   `--data`.

In a timed run, every platform run counts. Find mistakes locally first.

### Device rules that cost runs

These rules are in [DEVICES.md](DEVICES.md). The simulated devices enforce them.

- **BioShake:** secure the clamp before every shake, and release it after.
- **Reader:** extend the carrier to load or unload a plate, and retract it before the read. Read at 492 nm.
- **Liconic STX110:** the simulation does not sense the arm. Call `sync_for()` from `shared/utils/stx_sim.py`
  right before each `unload` and `load`.
- **Centrifuges:** a counterweight in the opposite position. On the Hettich, `move_to` the position before you
  open the door. On the VSpin, use the Access2 loader.
- **Robot arm:** use the teach points of your set (`SAFE → TRANSITION → APPROACH → NEST`). Do not change or
  delete them. Add your own as `<TEAM_NAME>/<name>`.
- **Start state:** the scored run starts from the state in JUDGING.md, "The scored run".

### Level 8 and timed runs

- Level 8 has no protocol in advance. At 15:15 the event page shows a plain-text request. Your system turns it
  into the workflow `Level 8` (see [challenges/level-8-unseen.md](challenges/level-8-unseen.md)).
- A timed run is a new agent conversation in a fresh clone with your system, without your level workflows
  (JUDGING.md, "The timed run"). With the Codex CLI, `scripts/codex_usage.py` writes its `usage.json`.

---

## The Three-Layer Taxonomy

Every piece of workflow code belongs to exactly one layer:

```
┌─────────────────────────────────────────────────────────────┐
│  @workflow                Workflow                          │
│  Complete lab protocol — entry point + phase orchestration  │
└──────────────────────┬──────────────────────────────────────┘
                       │ calls
                       ↓
┌─────────────────────────────────────────────────────────────┐
│  @phase                   Phase                             │
│  Distinct stage — ends in stable, checkpointed condition    │
└──────────────────────┬──────────────────────────────────────┘
                       │ calls
                       ↓
┌─────────────────────────────────────────────────────────────┐
│  @step                    Step                              │
│  Scientifically atomic action on one device                 │
└──────────────────────┬──────────────────────────────────────┘
                       │ calls
                       ↓
┌ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┐
│  plain async def           Helper                           │
│  Raw hardware command — NOT tracked by the workflow engine  │
└ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘
```

> **Note on SDK vs Prefect decorators:** The diagram shows the SDK target state.
> Due to a platform constraint (deploy-server validation), some code may use Prefect's
> `@flow` / `@task` instead. Both are functionally correct — see the "Decorator Strategy"
> section for when to use which.
>
> **Note on retries:** SDK 0.23 sets `retries=0` on `@workflow`, `@phase`, and `@step`,
> and the decorators do not accept a `retries` argument. See "Retries and Recovery".

---

## Repository Shape

Each workflow is an independent application package at the repo root. A
sibling `shared/` library carries cross-workflow code.

```
next-experiment-hackathon-2026/
├── .env.example                       # copy to .env: credentials, TEAM_NAME, DEVICE_SET
├── shared/                            # library (path dep for every workflow)
│   └── src/shared/
│       ├── devices.py                 # device sets and check_device()
│       ├── config/                    # per-instrument constants
│       ├── library/                   # custom labware, liquid classes
│       ├── steps/                     # reusable @step functions, by component
│       └── utils/                     # cross-cutting helpers
├── w01-hello-world/                   # workflow application
│   ├── pyproject.toml
│   └── src/w01_hello_world/
│       ├── __init__.py                # package marker (w01 also reads its version)
│       ├── __main__.py                # `main()` for `uv run workflow`
│       └── workflow.py                # the @workflow lives here
└── w02-<your-workflow>/               # a workflow with phases (you add it)
    └── src/w02_<your_workflow>/
        ├── __init__.py  __main__.py  workflow.py
        ├── phase_01_setup.py
        └── phase_02_<name>.py
```

There is no uv workspace. Each workflow has its own `pyproject.toml`,
`uv.lock`, and `.venv/`. `shared` is consumed via path dep.

---

## Layer Rules

### Workflow (`@workflow` or `@flow`)

- **Decorator:** `@workflow(name="Human Readable Name")`
- **Import:** `from unitelabs.sdk import workflow`
- **Platform fallback:** `from prefect import flow` with `@flow(name=..., retries=0)` — only
  if a deploy fails with HTTP 400 or 500 (see Decorator Strategy)
- **File:** `<wf>/src/<pkg>/workflow.py`
- **Function name:** `{descriptive_name}_flow`
- **Responsibilities:**
  - Import and call phases in order
  - Own high-level control flow (conditionals, loops over phases)
  - Log start/end messages
- **Must NOT:**
  - Contain step logic or make SDK calls directly
  - Call `@step` / `@task` functions directly (only phases should do that)
  - Pause for an operator (`operator_confirm()` / `pause_flow_run()`) — use a phase for operator pauses

### Phase (`@phase` subflow)

- **Decorator:** `@phase(name="{NN}: {Name}")`
- **Import:** `from unitelabs.sdk import phase`
- **File:** `<wf>/src/<pkg>/phase_{NN}_{name}.py`
- **Function name:** `phase_{descriptive_name}`
- **Responsibilities:**
  - Call steps in sequence
  - Handle phase-level error conditions, and retry a step if a retry is safe (see "Retries and Recovery")
  - Call `operator_confirm()` when operator action is required (checkpoint); use `ask_operator()` from `shared.utils.operator_input` when collecting structured input
  - Return results consumed by the workflow (dict, single object, or None)
- **Must NOT:**
  - Make raw SDK calls (use steps for that)
  - Import from another workflow's `phase_*.py` files (share via `shared/steps/` instead)
- **Key rule:** operator pauses (`operator_confirm()` / `pause_flow_run()`) MUST be called inside a phase, **never** inside a `@step` / `@task`.

### Step (`@step` / `@task`)

- **Decorator:** `@step(name="Human Readable Name")`
- **Import:** `from unitelabs.sdk import step`
- `@step` sets `log_prints=True` itself in SDK 0.23. Do not pass `log_prints`, `retries`, or
  `retry_delay_seconds`: `@step` raises `TypeError`.
- **File:** `shared/src/shared/steps/{component}/_steps.py`
- **Imported via:** `shared/src/shared/steps/{component}/__init__.py`
- **Function name:** `{verb}_{noun}` or `{verb}_{noun}_step`
- **Responsibilities:**
  - Perform a single scientifically atomic action on one device
  - Log the key action at start/end
  - Call SDK helpers via functions in `_helpers.py`
  - Use `try/finally` for hardware cleanup (e.g., always discard tips even on pipetting errors)
- **Must NOT:**
  - Call other step-decorated functions (steps must not call steps)
  - Contain business logic or multi-step orchestration
  - Pause for an operator (`operator_confirm()` / `pause_flow_run()`)
- **Retries:** the engine does not retry a step (SDK 0.23). The calling phase decides
  if a retry is safe. Never retry a liquid transfer (aspirate/dispense): it is not idempotent.
- **`cache_policy`:** Use `cache_policy=NONE` (from `prefect.cache_policies`) on any step
  with physical side effects (stage movement, liquid handling). The SDK's `@step` uses a
  `MISSING` sentinel as default, which may differ from Prefect's default caching behavior.
- **Lifecycle hooks:** `@step` supports `on_failure` and `on_completion` callbacks for
  automated cleanup or alerting. Consider `on_failure` for steps that acquire hardware
  resources.
- **Data lineage:** `@step` supports `asset_deps` for tracking data dependencies across
  steps (e.g., which plates were consumed/produced). See SDK docs for details.

### Helper (SDK wrapper)

- **File:** `shared/src/shared/steps/{component}/_helpers.py`
- **Plain `async def`** — no `@step`, `@task`, or `@flow` decorator
- Wraps SDK method calls, provides connection helpers
- NOT tracked by the workflow engine

> **Naming note:** AGENTS.md uses "Helper" for these plain functions. Do not confuse
> this with `unitelabs.sdk.Operation`, an enum that the SDK uses internally.

---

## Shared Library Categories

Every cross-workflow module under `shared/src/shared/` falls into one of these
categories. The deploy script ships `shared/src/shared/` (flattened to `shared/`)
into each bundle — there's no per-workflow subset list.

| Category   | What lives here                                                                | Example                                               |
| ---------- | ------------------------------------------------------------------------------ | ----------------------------------------------------- |
| `config/`  | Per-instrument constants — service names, timeouts, deck dimensions.           | `config/bioshake.py` exporting `INSTRUMENT_NAME` |
| `library/` | Custom labware, liquid classes, hardware definitions the SDK doesn't ship.     | `library/labware/custom_demo_plate.py`                |
| `steps/`   | `@step`-decorated reusable units of work, grouped by component.                | `steps/bioshake/_steps.py`                            |
| `utils/`   | Cross-cutting utilities: operator-input wrappers, logging helpers, validators. | `utils/operator_input.py`                             |

---

## File Structure Rules

### Adding a New Step Component

When a new hardware/service component is needed:

```
shared/src/shared/steps/{component}/
├── __init__.py    # Re-exports public step functions + defines __all__
├── _helpers.py    # Private SDK wrappers (plain async def, no decorator)
└── _steps.py      # Public @step (or @task) functions
```

1. Create the directory and all three files.
2. `__init__.py` must define `__all__` with the public step names.

### Adding a New Workflow

1. Create `w{NN}-{kebab-name}/` at the repo root.
2. Inside, create `pyproject.toml` mirroring an existing workflow:
   - Set `[project].name` (kebab-case slug), version, description,
     `dependencies` (the `unitelabs-*` libs the workflow imports, plus
     `shared`). Prefect comes transitively via `unitelabs-sdk[automate]`.
   - Set `[project.scripts] workflow = "<pkg>.__main__:main"` (snake-case package name).
   - Set `[tool.unitelabs.workflow]` with `display_name`, `entrypoint`
     (`workflow.py:<flow_function>`), and `tags`.
   - Set `[[tool.uv.index]]` for the UniteLabs package index (public, no token needed; copy it from w01),
     and `[tool.uv.sources]` mapping `shared = { path = "../shared", editable = true }`
     plus each `unitelabs-* = { index = "unitelabs" }`.
3. Inside, create `src/<pkg>/`:
   - `__init__.py` — a docstring (package marker). Copy w01's if you like.
   - `tests/` — optional: copy `w01-hello-world/tests/`, and run them with
     `uv run --directory <wf> --extra test pytest -c ../pytest.ini tests`.
   - `__main__.py` — `main()` that does `asyncio.run(<flow>())`.
   - `workflow.py` — the `@workflow` function.
   - `phase_{NN}_{name}.py` — one per phase.
4. Add new shared modules to `shared/src/shared/{config,library,steps,utils}/`
   as needed.
5. `uv sync --directory w{NN}-{kebab-name}` to create the venv and lockfile.
6. Add the new path to `workflow-template.code-workspace` (repository root).

No central registry — `scripts/deploy.py` discovers workflows by reading
every top-level `*/pyproject.toml` and keeping those that declare
`[tool.unitelabs.workflow]`.

### Releasing a Workflow

Workflows ship independently via git tags of the form `<slug>/v<X.Y.Z>`. Bump
`[project].version`, commit, then `git tag <slug>/v<X.Y.Z> && git push --tags`.
`scripts/deploy.py --git-tag` refuses to deploy if the pyproject version
doesn't match the tag — pyproject is the source of truth.


---

## Import Conventions

Two rules. Absolute imports for cross-package code, relative imports for
intra-package code:

```python
# Illustrative names: only shared.devices and shared.utils.* exist in the starter repository.
# You create shared/config/, shared/library/ and shared/steps/ modules yourself.
# Cross-package: absolute imports.
# Same import path resolves locally AND in the deployed bundle, because the
# deploy script ships `shared/` as a sibling of the workflow source.
from shared.config.bioshake import INSTRUMENT_NAME
from shared.library.labware import CustomDemoPlate
from shared.steps.bioshake import secure_bioshake_clamp, release_bioshake_clamp
from shared.utils.operator_input import operator_confirm

# Intra-workflow: relative imports for siblings of workflow.py.
from .phase_01_prepare import phase_prepare
from .phase_02_seal import phase_seal
from .constants import TUBES_PER_CARRIER

# Intra-step: relative imports for the step's own helpers.
from ._helpers import create_liquid_handler

# Never import from another workflow's phase_*.py files directly.
# Share logic via shared/steps/ (or shared/library/ / shared/utils/).
```

Either style — absolute self-reference (`from w01_hello_world.X import ...`)
or relative (`from .X import ...`) — works locally, because each workflow is
its own installable package. The bundle preserves the dev tree exactly: the
workflow source lives at `<wf-dir>/src/<pkg>/` and `shared/` is a top-level
sibling. The same import paths that resolve locally resolve on the platform,
without any rewriting.

---

## Naming Conventions

| Item                   | Pattern                                 | Example                                         |
| ---------------------- | --------------------------------------- | ----------------------------------------------- |
| Workflow directory     | `w{NN}-{kebab-case}`                    | `w02-wash-check`                           |
| Workflow package       | `w{NN}_{snake_case}`                    | `w02_wash_check`                           |
| Workflow flow function | `{name}_flow`                           | `wash_check_flow`                          |
| Phase file             | `phase_{NN}_{name}.py`                  | `phase_01_prepare.py`                           |
| Phase function         | `phase_{name}`                          | `phase_prepare`                                 |
| Step function          | `{verb}_{noun}` or `{verb}_{noun}_step` | `secure_bioshake_clamp`, `transfer_column_step`   |
| Helper function        | `{verb}_{noun}` (no `_step` suffix)     | `get_bioshake_service`, `create_liquid_handler` |

---

## Decorator Quick Reference

All three layer decorators live in `unitelabs.sdk`. The SDK adds the prefixes `Workflow: `,
`Phase: `, and `Step: ` to the names, so do not write them in `name=`. For logging, prefer the SDK's
`get_logger` over Prefect's `get_run_logger` — it delegates to Prefect internally
but keeps your code engine-agnostic.

```python
from unitelabs.sdk import workflow, phase, step, get_logger
from prefect.cache_policies import NONE

# Workflow
@workflow(name="Wash Check")
async def wash_check_flow(device_name: str = "...") -> None:

# Phase
@phase(name="01: Prepare")
async def phase_prepare(device_name: str) -> Any:

# Step — standard mechanical operation (connect, move, initialize)
@step(name="Connect to BioShake")
async def connect_to_bioshake(device_name: str):

# Step — has side effects, should not be cached
@step(name="Secure BioShake Clamp", cache_policy=NONE)
async def secure_bioshake_clamp(shaker) -> None:

# Step — liquid transfer (NOT idempotent, never retry)
@step(name="Transfer Column", cache_policy=NONE)
async def transfer_column_step(lh, tip_rack, source_plate, dest_plate, column: int) -> None:
```

### Retries and Recovery

In SDK 0.23, `@workflow`, `@phase`, and `@step` set `retries=0` and do not accept a `retries`
argument. Some pages of the UniteLabs docs still show `@step(retries=3, retry_delay_seconds=5)`.
That code raises `TypeError` with SDK 0.23.

The default is 0 retries. A retry is your choice. If you retry, put the retry and the
recovery in the phase, as code that you can read and test. This example retries a read 3 times:

```python
@phase(name="02: Read Plate")
async def phase_read_plate(device_name: str) -> dict:
    logger = get_logger()
    for attempt in range(1, 4):
        try:
            return await read_plate_step(device_name)
        except TransientDeviceError as error:  # retry only errors that are safe to retry
            logger.warning(f"Read failed (attempt {attempt} of 3): {error}")
            await asyncio.sleep(5)
    await move_to_safe_state_step(device_name)
    raise RuntimeError("Plate read failed 3 times. The device is in a safe state.")
```

`TransientDeviceError` is an example name. Catch the error types that your device raises.

---

## Decision Flowchart: Where Does This Code Belong?

```
Is it a complete lab protocol?
├─ YES → Workflow @workflow
│        in <wf>/src/<pkg>/workflow.py
└─ NO ↓

Is it a distinct stage that ends in a stable checkpoint?
├─ YES → Phase @phase
│        in <wf>/src/<pkg>/phase_{NN}_{name}.py
└─ NO ↓

Is it a scientifically atomic action on a single device?
├─ YES → Step @step
│        in shared/src/shared/steps/{component}/_steps.py
└─ NO ↓

Is it a raw SDK call or private helper?
├─ YES → Helper  plain async def
│        in shared/src/shared/steps/{component}/_helpers.py
└─ NO → Consider splitting into smaller, more atomic pieces
```

---

## Retry Policy Summary

| Layer             | Engine retries | Who retries                               |
| ----------------- | -------------- | ----------------------------------------- |
| Workflow          | 0              | A person decides after a failure          |
| Phase             | 0              | The workflow, only if the phase is safe to repeat |
| Step (mechanical) | 0              | The phase, with a loop and a delay        |
| Step (liquid)     | 0              | Nobody: aspirate/dispense are not idempotent |
| Helper            | —              | Plain async def, not tracked              |

---

## Common Mistakes to Avoid

1. **DO NOT** pause for an operator (`operator_confirm()` / `pause_flow_run()`) inside a `@step` / `@task` — it must live in a `@phase`.
2. **DO NOT** call a step-decorated function from inside another step — only call steps from phases.
3. **DO NOT** put orchestration logic (loops, conditionals between steps) in a step — that belongs in a phase.
4. **DO NOT** retry aspirate/dispense steps — liquid transfers are not idempotent.
5. **DO NOT** forget `cache_policy=NONE` on steps that have physical side effects (stage movement, liquid handling).
6. **DO NOT** import from another workflow's `phase_*.py` files — cross-workflow reuse lives in `shared/steps/`.
7. **DO NOT** embed a module-level timestamp in `workflow_run_name` / `step_run_name` — the engine generates unique names; a module-level timestamp is evaluated at import time, not run time.
8. **DO NOT** make raw SDK calls inside a workflow's `workflow.py` — the workflow orchestrates phases, phases orchestrate steps, steps call the SDK.
9. **DO NOT** pass `retries`, `retry_delay`, `retry_delay_seconds`, or `log_prints` to `@workflow`, `@phase`, or `@step` — SDK 0.23 raises `TypeError`.
10. **DO NOT** use `from prefect import flow` for new workflows or phases unless blocked by a platform constraint (see "Decorator Strategy" section). Prefer `from unitelabs.sdk import workflow, phase` — the SDK decorators wrap Prefect with the correct defaults and naming for our taxonomy.
11. **DO NOT** mix `@flow` (workflow) with `@phase` (phase) — it crashes at runtime. `@phase` calls `Context.get_or_load()` at startup, which requires `context.json` written by `@workflow`. Switch the workflow/phase pair together: either both use SDK decorators, or both use `@flow`.

---

## Hardware Safety Pattern

Steps that acquire hardware resources (e.g., pick up tips) MUST release them on
failure. Use `try/finally` to guarantee cleanup:

```python
@step(name="Transfer Column", cache_policy=NONE)
async def transfer_column_step(lh, tip_rack, source_plate, dest_plate, column: int) -> None:
    tip_spots = tip_rack.next_tips(count=8)
    await lh.pipettes.pick_up_tips(channels=CHANNELS, spots=tip_spots)

    try:
        await lh.pipettes.aspirate(source=source_wells, parameters=aspirate_params)
        await lh.pipettes.dispense(target=dest_wells, parameters=dispense_params)
    except Exception:
        logger.error("Pipetting error — discarding tips before re-raising")
        raise
    finally:
        await lh.pipettes.discard_tips(channels=CHANNELS)  # ALWAYS runs
```

This "always-cleanup" pattern prevents tips from being left on channels after
errors, which would block subsequent operations or damage the instrument.

---

## Simulation Pattern

Workflows that control hardware can accept a `simulate: bool = False` parameter for a local mock.
Read it from `context.workflow_parameters` wherever it's needed — do **not** thread it
through every phase's own signature as a call argument. `simulate` is a workflow-level
input, and `@workflow` publishes it to context automatically:

```python
# workflow.py
@workflow(name="Plate Readout")
async def plate_readout_flow(simulate: bool = False, device_name: str = INSTRUMENT_NAME) -> None:
    result = await phase_setup(device_name=device_name)

# phase_01_setup.py
from unitelabs.sdk import get_context

@phase(name="01: Setup")
async def phase_setup(device_name: str) -> dict:
    simulate = get_context().workflow_parameters["simulate"]
    reader = await connect_reader_step(simulate=simulate, device_name=device_name)
    if not simulate:
        await operator_confirm("Confirm the plate is in the reader, then resume.")

# _helpers.py (plain async def)
async def get_reader(simulate: bool, device_name: str):
    if simulate:
        return ReaderMock()  # a local mock that you write
    service, _client = await get_reader_service(device_name)  # calls check_device() first
    return service
```

At the event, the devices of your set are simulated connectors on the platform. They are
different from `simulate=True`. `simulate=True` uses a local mock and does not connect to
the platform. Use `simulate=False` to run on the devices of your set.

Key points:
- Default to `simulate=False`. The scored run starts your workflow with no parameters, so the
  defaults must run on the devices of your set. A run with the local mock scores no points.
- `phase_setup` never declares `simulate` in its own signature — it reads it from
  `get_context().workflow_parameters` instead. If a new phase two levels deeper also
  needs it, no signature between the workflow and that phase has to change to pass it
  through. See `SDK Context System → workflow_parameters` below.
- `connect_reader_step` still takes `simulate` as an ordinary argument — steps
  are the one layer where explicit arguments stay the default, since they're usually
  called with values the caller already has in hand. Reach for context when a value
  needs to cross phase boundaries it doesn't otherwise touch, not inside a single call.
- Skip operator pauses in simulation (`if not simulate: await operator_confirm(...)`).
- The mock/real decision lives in a helper, not in the step itself.

---

## Decorator Strategy: Why You May See `@flow` / `@task` Instead of SDK Decorators

### The target state

All three layer decorators come from `unitelabs.sdk`:

```python
from unitelabs.sdk import workflow, phase, step, get_logger
```

The SDK decorators wrap Prefect's `@flow` and `@task` with taxonomy-specific
defaults, parameter names (`workflow_run_name`, `phase_run_name`, `step_run_name`),
and the run context (`get_context()`, see "SDK Context System").

### Platform constraints that block full adoption

1. **Deploy-server entrypoint validation: resolved on the event tenant.**
   Tested on 2026-11-29: a bundle with a `@workflow` entrypoint and `@phase` phases deploys
   with `scripts/deploy.py` and runs on the platform. Use the full SDK stack. If a deploy
   fails with HTTP 400 or 500, switch the workflow and its phases to `@flow` together.

2. **`@step` and `log_prints`: resolved in SDK 0.23.**
   `@step` sets `log_prints=True` itself and rejects a `log_prints` argument with
   `TypeError`. Use `@step` from `unitelabs.sdk` for new steps.

3. **Operator pauses in SDK phases: work on the event tenant.**
   Tested on 2026-11-29: `operator_confirm()` and `pause_flow_run(wait_for_input=...)` inside an
   `@phase` pause the run, and `scripts/run.py resume` (the platform REST API) resumes it with the
   form data. Keep `@workflow` + `@phase`. Do not switch to `@flow` for operator pauses.

### All-or-nothing rule

`@workflow` and `@phase` are coupled through the context system. When `@phase` runs,
it calls `Context.get_or_load()` which reads `context.json`. That file is created
only by `@workflow`. If the workflow entrypoint uses `@flow` instead, `context.json`
is never written and `@phase` crashes at startup.

**The workflow/phase decorator pair must be uniform:**

| Stack | Workflow | Phase | Works? |
|-------|----------|-------|--------|
| Full SDK | `@workflow` | `@phase` | ✓ context created and consumed correctly |
| Full Prefect | `@flow` | `@flow` | ✓ no context involved |
| Mixed (invalid) | `@flow` | `@phase` | ✗ `@phase` crashes — no `context.json` |

Steps (`@task`) are **not** subject to this rule. They do not call `get_context()`
and work regardless of which stack the workflow/phase layer uses.

### What to use in practice

| Layer | If deploying to platform | If running locally only |
|-------|--------------------------|------------------------|
| Workflow | `@workflow` from `unitelabs.sdk` | `@workflow` from `unitelabs.sdk` |
| Phase | `@phase` from `unitelabs.sdk` | `@phase` from `unitelabs.sdk` |
| Step | `@step` from `unitelabs.sdk` | `@step` from `unitelabs.sdk` |
| Logger | `get_logger` from `unitelabs.sdk` (preferred) | `get_logger` from `unitelabs.sdk` |

When reading existing code you will see either the full SDK stack (`@workflow` +
`@phase`) or the full Prefect stack (`@flow` + `@flow`). Both are valid within
their own stack. Mixing — a `@flow` workflow with `@phase` phases — crashes at
runtime and is not a valid configuration.

**Do not refactor working decorators** unless specifically asked. When writing new
code, prefer SDK decorators where possible. When platform constraints require
switching to Prefect, switch the entire workflow/phase pair together — never one
without the other.

---

## SDK Context System

`@workflow` is the sole entry point that initializes the `RuntimeContext`. This
makes it load-bearing: removing or replacing it with a plain `@flow` breaks the
context lifecycle for any code that calls `get_context()`.

### Context hierarchy

```
ExecutionContext          # serializable state holder (minimal fields)
└── RuntimeContext        # subclass — available inside a running workflow
    └── Context           # static manager (provide / get_or_load / load / save)
        └── get_context() # accessor — raises LookupError outside active context
```

All four are exported from `unitelabs.sdk`:

```python
from unitelabs.sdk import Context, ExecutionContext, RuntimeContext, get_context
```

### Lifecycle

- `@workflow` creates a `RuntimeContext` at the start of each run, activates it via
  `Context.provide(ctx)`, and persists it to `context.json` on exit.
- `@phase` **consumes** the context: it calls `Context.get_or_load()` at startup,
  which reads `context.json`. If `@workflow` has not run first (e.g., the entrypoint
  uses `@flow`), `context.json` does not exist and `@phase` crashes. This is the
  mechanical reason the workflow/phase decorator choice is all-or-nothing.
- `@step` / `@task` do **not** call `get_context()` and are unaffected by which
  decorator the workflow/phase layer uses.
- `Context.get_or_load()` loads from `context.json` when no context is active (useful
  in helpers or at resume after a Prefect flow-boundary restart).

### Accessing context in phases and steps

```python
from unitelabs.sdk import get_context

@step(name="...")
async def my_step(device_name: str):
    ctx = get_context()           # returns the active RuntimeContext
    # ctx.workflow_parameters holds the arguments of the @workflow
```

If there is no active context (e.g., the workflow was started with a raw `@flow`
instead of `@workflow`), `get_context()` raises `LookupError`. `@phase` hits this
indirectly: it calls `Context.get_or_load()` at entry, which attempts to load
`context.json` and fails if the file does not exist. The correct response is to
switch the entire workflow/phase pair to `@flow` (see Decorator Strategy →
all-or-nothing rule), not to remove the `@phase` decorator in isolation.

### `workflow_parameters`: read workflow inputs without threading them through

`@workflow` binds the arguments it's called with and publishes them, read-only, to
`ctx.workflow_parameters`. Any phase or step, at any depth, can read them via
`get_context().workflow_parameters` instead of accepting them as its own parameter:

```python
@workflow(name="Wash Check")
async def wash_check_flow(simulate: bool = False, device_name: str = INSTRUMENT_NAME) -> None:
    ...  # simulate and device_name are now in ctx.workflow_parameters

@phase(name="03: Cleanup")
async def phase_cleanup() -> None:
    simulate = get_context().workflow_parameters["simulate"]
    ...
```

Use this for run-wide settings — `simulate`, a run mode, a feature flag — that many
phases or steps need but don't otherwise transform: put it on the workflow's own
signature once, read it from context wherever it's needed. Adding a new workflow
parameter, or reading an existing one from a phase that didn't need it before, never
requires editing an intermediate phase's or step's signature (see `Simulation Pattern`
above for a worked example). Only the **top-level `@workflow` function's** own
arguments are published this way — a phase's or step's own parameters are ordinary
arguments and are not added to `workflow_parameters`, even if that phase happens to be
called directly from the workflow.

`workflow_parameters` is a read-only mapping (`types.MappingProxyType`); treat values
read from it as immutable, and don't rely on mutating it to pass new state onward —
return values and explicit arguments still own the data flow for the workflow's own
outputs.

---

## Logger Rules

**Always use `get_logger` from `unitelabs.sdk`, never `get_run_logger` from `prefect`.**

```python
from unitelabs.sdk import get_logger

logger = get_logger()
logger.info("Starting Phase 01: Setup")
```

### Why

| Function | Source | Behaviour |
|----------|--------|-----------|
| `get_logger()` | `unitelabs.sdk` | Delegates to `prefect.logging.get_run_logger()` when inside a flow/task run; falls back to `stdlib logging` otherwise. Safe to call anywhere. |
| `get_run_logger()` | `prefect` | Only valid inside a Prefect flow or task context. Raises `RuntimeError` if called outside one (e.g., in tests, scripts, or helpers). |

`get_logger` is the engine-agnostic wrapper. `get_run_logger` is a Prefect primitive
that leaks the underlying engine into your code.

---

## Client Pattern

`Client` from `unitelabs.sdk` is the only way to discover hardware services by name.
It belongs exclusively in `_helpers.py` files — never in steps or phases directly.

```python
# shared/src/shared/steps/{component}/_helpers.py
from unitelabs.sdk import Client

async def get_bioshake_service(device: str):
    service_id = check_device(device)  # event rule: only devices of your set
    client = Client()
    service = await client.get_service(service_id)
    if service is None:
        raise ValueError(
            f"Service '{device}' not found. "
            "Check the device name and that it is connected to the platform."
        )
    return service, client
```

The step then calls the helper:

```python
# shared/src/shared/steps/{component}/_steps.py
from ._helpers import get_bioshake_service

@step(name="Connect to BioShake")
async def connect_to_bioshake(device_name: str):
    bioshake, client = await get_bioshake_service(device_name)
    return bioshake, client
```

### Rules

- `Client()` is instantiated fresh per helper call — it is stateless.
- Return both `service` and `client` from the helper so the caller can close the
  connection if needed.
- `AsyncApiClient` and `SyncApiClient` are lower-level primitives exported by the
  SDK; use `Client` unless you have a specific reason to bypass the higher-level API.

---

## Deploy Mechanism

### Entrypoint

The deploy server imports the entrypoint file and looks for the workflow function. A
`@workflow` entrypoint works (tested 2026-11-29, see Decorator Strategy). The
`[tool.unitelabs.workflow].entrypoint` in `pyproject.toml` points to that function.

### Deploy script mechanics

`scripts/deploy.py` is a self-contained PEP 723 single-file script. It requires no
install and no virtualenv of its own:

```bash
uv run scripts/deploy.py --all               # deploy every discovered workflow
uv run scripts/deploy.py w01-hello-world      # deploy one workflow by slug
uv run scripts/deploy.py --git-tag w01-hello-world/v1.2.0  # release mode
```

**Discovery:** the script reads every `*/pyproject.toml` at the repo root and keeps
those that declare `[tool.unitelabs.workflow]`. There is no central registry.

**Create vs update:** the script queries the platform API for an existing workflow
with the same display name (`[<TEAM_NAME>] <display_name>`). If found, it issues a `PATCH` (update); if not, a `POST`
(create).

**Release mode (`--git-tag`):** the script refuses to deploy if `[project].version`
in `pyproject.toml` does not match the version component of the tag. `pyproject.toml`
is the version source of truth.

**Bundle structure:** `shared/src/shared/` is flattened to `shared/` in the deploy
ZIP, placed as a sibling of the workflow source directory. This preserves the same
import paths that work locally (`from shared.config.bioshake import ...`).

**Tags:** pass `--tag <label>` to attach a label to the deployed version on the
platform.

**Team and device set (event):** the script reads `TEAM_NAME` and `DEVICE_SET` from `.env`
and stops if one of them is missing or not valid. It adds the tag `team:<TEAM_NAME>` and
puts `[<TEAM_NAME>]` in front of the display name. It adds the tag `device-set:<DEVICE_SET>`, and
it stops if your code names a device of another set (a display name that ends with another set's
suffix). It writes `DEVICE_SET` into the bundle as `shared/_event.py`, because the platform worker
does not get `.env`.

---

## Local Testing

Each workflow exposes a `workflow` console script:

```bash
# W01: Hello World (no hardware, no credentials)
uv run --directory w01-hello-world workflow

# Your workflow on the devices of your set (needs .env with credentials and DEVICE_SET)
uv run --env-file "$PWD/.env" --directory w02-<your-workflow> workflow

# Tests of one workflow
uv run --directory w01-hello-world --extra test pytest -c ../pytest.ini tests
```

---

## Project Commands

```bash
# Install one workflow's deps
uv sync --directory w01-hello-world

# Run any workflow from its own venv
uv run --directory w01-hello-world workflow

# Deploy every workflow to the UniteLabs platform
# scripts/deploy.py is a PEP 723 single-file script — runs from the repo root.
uv run scripts/deploy.py --all

# Deploy a single workflow by slug
uv run scripts/deploy.py w01-hello-world
```
