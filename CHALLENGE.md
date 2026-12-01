# The UniteLabs Challenge: Lab 4 After Dark

Build an AI agent that reads a lab protocol and turns it into a workflow that runs on lab devices.

## The story

Lab 4 develops an ELISA for a new antibody candidate. The assay validation is due on Monday. The automation
engineer who built the lab's workflows is on leave, and the protocols are on paper.

You have the lab's devices, connected to the UniteLabs platform, and an AI agent. Your agent reads each
protocol, writes the workflow, deploys it, and runs it. The devices are simulations that behave like the real ones. They keep their state, they take time, and they refuse a command that the real device would refuse.

The protocols are written for people who know a lab. They say what to do, not every step a device needs. A
reader needs its plate carrier extended before a plate goes on it. A centrifuge needs a counterweight. A robot arm needs to
know where things are. Your agent must find these steps, and add a human in the loop where the hardware
needs one.

After the event, UniteLabs runs the workflows that pass the gate on real devices.

## The 8 levels

The levels build on each other. Start at level 1. Level 8 has no protocol in advance: the request comes at 15:15. Level 5 needs only the reader, so a team can also do it early. Each level is a protocol in [challenges/](challenges/).

| Level | Protocol | Devices | What it tests |
|---|---|---|---|
| 1 | [Wash check](challenges/level-1-wash-check.md) | BioShake, Infinite 200 Pro reader | The full path: protocol, workflow, deploy, run, result. Steps that the protocol leaves out. |
| 2 | [Spin down](challenges/level-2-spin-down.md) | BioShake, Hettich SBS 300 Robotic, Infinite 200 Pro reader | Device rules and interlocks, and operator input that changes the next step. |
| 3 | [Standard curve](challenges/level-3-standard-curve.md) | BioShake, Infinite 200 Pro reader | A plate map, 2 reads that must agree, data processing into a result that a scientist accepts. |
| 4 | [Lights out](challenges/level-4-lights-out.md) | PF400 robot arm on a rail, BioShake, VSpin with Access2 loader, Infinite 200 Pro reader | A workcell without an operator at each step: use the arm's teach points, move plates, know where every plate is. |
| 5 | [Manual read](challenges/level-5-manual-read.md) | Infinite 200 Pro reader | Human in the loop: typed operator forms, answers that change the next step, tear down and clean up. |
| 6 | [Kinetic read](challenges/level-6-kinetic-read.md) | The arm, the plate stand, and all 5 instruments: BioShake, Hettich, VSpin, Liconic STX110, Infinite | 1 plate, 5 timed reads with incubation, and 2 devices that work in parallel phases. |
| 7 | [Five plates](challenges/level-7-five-plates.md) | The arm, the plate stand, and all instruments except the BioShake | 5 plates with the same protocol: scheduling, balanced centrifuges, interleaving, total time. |
| 8 | [Unseen](challenges/level-8-unseen.md) | Any devices of the workcell | A plain-text request that nobody has seen, given at 15:15. Your system, not your level workflows: is it general? |

## Or go wild: your own challenge

The 8 levels are a benchmark. They give the benchmark score, and they show where your system stands against
the others. They can also be your side quest.

The workcell, the API, and the SDK are yours for the day. If your team has a better idea, build it:

- A protocol of your own: an assay you know from your lab, written for people, and run end to end.
- A scheduler that runs many plates through the cell and keeps every device busy.
- A tool for the operator at the bench: a voice or chat interface, a checklist that adapts, a recovery
  assistant.
- An agent that teaches the arm new stations, or checks a workflow against the device rules before it runs.
- A digital twin, a run viewer, or a lab notebook that writes itself from the run history.

The human jury picks the winners from what you show in the pitch. The level benchmark is only a guide. Its criteria: UI and UX,
usability for operators, technical approach, presentation and vision, and trust on real devices. A strong own challenge can win.
Put it in your submission zip with a short README, and say in `SUBMISSION.md` what it is.

## What every level needs

### Devices

Your team has its own device set: its own devices, its own workcell, and its own robot arm, on a platform
that all teams share. `DEVICE_SET` in `.env` names your set, `sim-1` to `sim-10`. The devices of set `sim-N` are the
devices whose display name ends with `Sim N`. Use only the devices of your set. This is fair play: the deploy
script refuses code that names a device of another set, and the organizers check the devices of each run.

The protocols name devices by type ("the BioShake"). Your workflow uses the device of that type in your set.
Each set has one device of each type. DEVICES.md gives the display name of each type, with `Sim <N>` for your set
number. Build the names in your code from `DEVICE_SET`, for example `f"Infinite 200 Pro - Sim {n}"`. The deploy
script refuses a string that names a device of another set, such as a copied `... - Sim 1` in a `sim-2` team.

[DEVICES.md](DEVICES.md) lists, per device type, the commands, the rules the device enforces, and how the
simulation behaves. The UniteLabs docs give the SDK side.

### The workflow

Each level is one workflow package in this repository. Its display name (`[tool.unitelabs.workflow].display_name`
in its `pyproject.toml`) is `Level 1` to `Level 7`. The scoring finds your workflow by
this name and your team tag. Follow [AGENTS.md](AGENTS.md).

The scored run starts your workflow with no parameters. Give every parameter a default that runs on the devices of your set.
A `simulate` parameter, if you have one, defaults to `False`.

### Operator steps

An operator does what the workflow asks, and nothing else.

- Ask with `operator_confirm("...")`, in a phase. If you need data from the operator, use
  `ask_operator("...", Form)` with a `RunInput` form. Both are in `shared.utils.operator_input`, and both log
  the prompt with the prefix `OPERATOR ACTION REQUIRED:`.
- Use the field names that the protocol gives under "Operator inputs".
- Write the prompt for a person: which plate or object, from which device, to which device, and how it is
  oriented when that matters.

In the scored run, a scripted operator answers every pause. It does not read your text: the physical action
that a prompt asks for counts as done. It fills the fields that the protocol names, by name, with its own values
(a protocol can say which values, as level 5 does). It turns on every other yes/no field, except `completed`.

- `completed` stays off. The SDK asks for `completed` after a device command whose outcome is unknown, and the
  scripted operator never claims that a command completed.
- It leaves every other field empty. Do not add a required text or number field that the protocol does not
  name: the scored run then waits until it times out.

The judge reads your prompts and scores them (see [JUDGING.md](JUDGING.md)).

When you test, you are the operator: `uv run scripts/run.py resume <run-id> [--data '{...}'] --follow`. A plain
confirmation (`operator_confirm`) needs no `--data`: `resume` sends its yes/no field `confirmed` as true. `follow`
stops with exit code 3 when the run waits for an operator. That is normal, not an error.

### The result

At the end, the workflow logs one line that starts with `RESULT ` followed by a JSON object on the same line.
Each protocol gives the fields. Compute every value from the data that the devices returned in this run.

- **Optical density** is the value that the Infinite 200 Pro returns. Read with these parameters:
  `wavelength=492`, `reference_wavelength=0` (no reference), `bandwidth=10`, `flashes=10`, `settle_time=0`,
  `plate_layout="96"`. Report the value as the reader returns it.
- **Numbers:** do not round any value. The checks compare with a relative tolerance of 1e-4.
- **Lists:** the order of a list of wells or flags does not matter, unless the protocol gives an order.
- **Keys:** the checks ignore extra keys. Use the key names of the protocol. The same setting has the same key in
  all levels, for example `rcf` and `runtime_s` for a Hettich spin.
- **Wells** are named `A1` to `H12`. Readings are a JSON object from well name to optical density.
- **`plate`** at the top of a result (levels 1 to 6) is the barcode that the operator entered. In a `history`
  entry and in level 7, `plate` is the name of the plate in the protocol (`P1`, `CW`).
- **`history[].at`** is the time when the move ended (the plate is at its new place).
- **Times** are ISO 8601 in UTC, for example `2026-12-01T13:02:11Z`. Fractions of a second are allowed
  (`2026-12-01T13:02:11.250Z`).
- **Size:** the RESULT line can be long. A line with 5 reads of 96 wells (about 30 KB) works on the platform.

## Tools

| Task | Command |
|---|---|
| Deploy a workflow | `uv run scripts/deploy.py <slug>` |
| Start a run and follow it | `uv run scripts/run.py start <slug> --follow` |
| Act as the operator: resume a paused run and follow it | `uv run scripts/run.py resume <run-id> [--data '{"field": value}'] --follow` |
| Read the log of a run | `uv run scripts/run.py logs <run-id>` |
| See the state of a run | `uv run scripts/run.py status <run-id>` |
| Follow a run again, for example after a resume | `uv run scripts/run.py follow <run-id>` |

A run waits about 1 to 2 minutes for a worker before it starts. `run.py follow` stops when the run waits for
an operator and prints the prompt and the input fields.

## How you are judged

The human jury picks the winners. The level benchmark is optional and only a guide. [JUDGING.md](JUDGING.md) gives
the details, the timed run, and what you hand over at the end.
