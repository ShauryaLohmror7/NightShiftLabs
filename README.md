# The Next Experiment Hackathon: UniteLabs Challenge

Build an AI agent that turns a lab protocol into a workflow and runs it on lab devices through the UniteLabs
platform.

Your code and your agent work against an API. The UniteLabs SDK (Python) connects to the event platform at
`https://e3f8769a-5fbc-4064-a262-cc61aa974a11.academic.unitelabs.io/`: it lists the devices, sends them commands,
and deploys and runs your workflows there. The devices are simulated connectors on that platform. Nothing
runs on a device on your laptop. The same address in a browser shows the platform's web app with your runs.

- The event page (setup, client secret, team sign-up, schedule):
  [unitelabs.notion.site](https://unitelabs.notion.site/Next-Experiment-Hackathon-UniteLabs-Challenge-42703b686b5f80939f7fed4f16bb6c06)
- The challenge, the story, and the 8 levels: [CHALLENGE.md](CHALLENGE.md)
- The protocols: [challenges/](challenges/)
- How you are judged, and what you hand over: [JUDGING.md](JUDGING.md)
- The devices: [DEVICES.md](DEVICES.md)
- The rules for workflow code and the event rules: [AGENTS.md](AGENTS.md)
- The UniteLabs docs: [docs.unitelabs.io](https://docs.unitelabs.io). Agents can read them through the docs MCP
  server, `https://docs.unitelabs.io/mcp`.

## Prerequisites

- git, and an account on a git host (GitHub or GitLab) for your team's repository
- [uv](https://docs.astral.sh/uv/). uv installs Python 3.12 or later if you do not have it. The UniteLabs
  packages come from a public package index: you need no token.
- Your coding tools and your agent
- After team matching: your device set, from the team sign-up sheet. The client secret is on the event page. OpenAI
  hands out a key to each participant at team matching. Ask an organizer if you have no key.

## Set up

1. One person of the team gets the repository and pushes it to a new repository of the team. Keep the tag
   `event-v1`: `scripts/check.py` compares the protected files with it.

   ```bash
   git clone <repository URL from the reveal> lab4-<team>
   cd lab4-<team>
   git remote rename origin event
   git remote add origin <URL of your team's new repository>
   git push -u origin HEAD --tags
   ```

   The others clone the team's repository. To get a later fix from the organizers: `git pull event main`.

2. Create `.env`: `cp .env.example .env`. It already has the address of the event platform's API
   (`BASE_URL`), the login (`AUTH_URL`, the address of the login's discovery document; the realm's
   `.../protocol/openid-connect` address also works), and `CLIENT_ID`. Add `CLIENT_SECRET` from the event page,
   your `TEAM_NAME` and `DEVICE_SET` from your row in the team sign-up sheet (link on the event page), and your
   `OPENAI_API_KEY`.
   Do not commit it (`.gitignore` excludes it).
3. Install the example workflow and run it locally:

   ```bash
   uv sync --directory w01-hello-world
   uv run --directory w01-hello-world workflow
   ```

4. Deploy it and run it on the platform:

   ```bash
   uv run scripts/deploy.py w01-hello-world
   uv run scripts/run.py start w01-hello-world --follow
   ```

   The run waits about 1 to 2 minutes for a worker, then completes in a few seconds. The platform shows it as
   `[<your team>] Hello World`.

5. Find your devices: the devices of set `sim-N` are the devices whose display name ends with `Sim N`, for
   example `BioShake 3000-T elm - Sim 3` for `sim-3`. Build the names from `DEVICE_SET` in your code: the deploy
   script refuses a string that names a device of another set. `check_device()` in `shared/src/shared/devices.py` turns a
   display name into a service ID and refuses a device of another set. [DEVICES.md](DEVICES.md) tells you what
   each device type can do.
6. Open the platform in your browser to see your runs and devices: the address is `BASE_URL`.

## Repository

```
├── CHALLENGE.md  JUDGING.md  AGENTS.md  DEVICES.md
├── SUBMISSION.template.md       # copy to SUBMISSION.md for the handover
├── challenges/                  # the 7 level protocols
├── scripts/
│   ├── deploy.py                # deploy a workflow (adds your team tag)
│   ├── run.py                   # start, follow, and resume runs; act as the operator
│   ├── check.py                 # check your repository before you submit
│   └── usage_log.py             # write usage.json for a timed run
├── shared/src/shared/           # code for all workflows
│   ├── devices.py               # device sets and check_device()
│   ├── config/                  # constants per device type
│   ├── library/                 # custom labware and liquid classes
│   ├── steps/                   # your reusable steps, one folder per device type
│   └── utils/                   # operator_confirm(), ask_operator(), stx_sim.sync_for()
└── w01-hello-world/             # an example workflow: copy its layout for each level
```

Each workflow is a separate package with its own `pyproject.toml` and `uv.lock`. AGENTS.md tells you, and
your agent, how to add a workflow, a phase, and a step.

## Commands

| Task | Command |
|---|---|
| Install a workflow | `uv sync --directory <workflow>` |
| Run a workflow locally | `uv run --env-file "$PWD/.env" --directory <workflow> workflow` |
| Deploy a workflow | `uv run scripts/deploy.py <slug>` |
| Start a run on the platform and follow it | `uv run scripts/run.py start <slug> --follow` |
| Resume a run that waits for an operator, and follow it again | `uv run scripts/run.py resume <run-id> [--data '{"field": value}'] --follow` |
| Read the log of a run | `uv run scripts/run.py logs <run-id>` |
| Follow a run again, for example after a resume | `uv run scripts/run.py follow <run-id>` |
| Make `usage.json` from a Codex CLI session log | `uv run scripts/codex_usage.py <log> --level N --owner <name> --timed-run-id <id> --out timed-runs/level-N/usage.json` |
| Run the tests of a workflow | `uv run --directory <workflow> --extra test pytest -c ../pytest.ini tests` |
| Check your repository before you submit | `uv run scripts/check.py` |

`<slug>` is `[project].name` in the workflow's `pyproject.toml`.

## Submit

Before 16:15: fill in `SUBMISSION.md` (copy [SUBMISSION.template.md](SUBMISSION.template.md)), run
`uv run scripts/check.py`, commit, make a zip with `git archive --format=zip -o <TEAM_NAME>.zip HEAD`, and upload
it to the [Submissions folder](https://drive.google.com/drive/folders/1RAv_tuCPE9G7AR7mSYdHML5pIH25hrbK).
JUDGING.md, "Handovers", gives the details.

## Terms

| Term | Meaning |
|---|---|
| Platform | The UniteLabs platform. It runs your deployed workflows and connects the devices. All teams share one tenant (one installation). |
| Device | A lab instrument on the platform. At the event, every device is a simulation that behaves like the real one. |
| Connector | The software that connects one device to the platform. The SDK calls it a service. |
| Service ID | The ID of a connector. `check_device()` returns it, and `Client().get_service(service_id)` connects to it. |
| Device set | The devices of your team: `DEVICE_SET` in `.env`. Each team has its own set, with its own robot arm. |
| Workflow | Your Python program for one protocol: workflow, phases, steps, helpers (AGENTS.md). |
| Slug | `[project].name` in a workflow's `pyproject.toml`. The scripts take it as the workflow's name. |
| Bundle | The zip of your workflow and `shared/` that `scripts/deploy.py` uploads. The platform runs the bundle, not your local files. |
| Worker | The platform process that runs your bundle. It does not get your `.env`. |
| Run | One execution of a deployed workflow on the platform. It has a run ID. |
| Teach point | A stored position of the robot arm, by name. See DEVICES.md, "The workcell". |
| Nest | A place where the arm puts or picks a plate, for example a position on the plate stand. |
| HITL | Human in the loop: the run pauses, an operator acts or answers a form, and the run continues. |

Lab terms:

| Term | Meaning |
|---|---|
| SBS plate | A plastic plate in the standard size, 127.8 × 85.5 mm. It has 96 wells: rows A to H, columns 1 to 12. |
| OD (optical density) | How much light the liquid in a well absorbs at one wavelength. The reader returns it. Higher means more color. |
| ELISA | An assay that measures an antibody or protein. A color develops in each well, and the reader measures it. |
| OPD | A substrate of the ELISA. It turns orange, and after an acid stop it is read at 492 nm. |
| XTT | A dye that living cells turn orange. The speed of the change shows how active the cells are. |
| Standard curve | Wells with known concentrations. A straight line through them converts the OD of a sample to a concentration. |
| CV | Coefficient of variation: standard deviation / mean × 100, in percent. It shows how well duplicates agree. |
| × g (RCF) | Relative centrifugal force, in multiples of gravity. It depends on the speed (rpm) and the rotor radius. |
| Counterweight | A plate of the same weight as the sample plate, in the opposite rotor position, so the centrifuge stays balanced. |
| Swing-out rotor | A centrifuge rotor whose buckets swing out horizontally when it spins. |
| Quick spin | A short spin (here 20 s in the VSpin) that brings drops from the walls and the lid down into the wells. |
