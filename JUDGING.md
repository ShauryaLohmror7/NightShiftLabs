# Judging

This page tells you who decides, how the benchmark scores a level, and what you hand over. The rules are
public. The exact checks stay hidden until the awards.

## Who wins

The human jury picks the winners, from the pitches (see "Pitch"). Everything else on this page is a guide.

The benchmark is optional. If you want your system benchmarked, submit your zip: after the deadline the
organizers run your level workflows and rank the teams that submit, in a separate benchmark ranking. The jury
can look at the ranking, but it does not decide. The rest of this page describes the benchmark.

## The day

| Time | What happens |
|---|---|
| 09:30 | Challenge reveal. You get the link to this repository. |
| 10:15 | Team matching. Each team writes its names into one row of the team sign-up sheet (link on the event page). The row gives the team its `TEAM_NAME` and its device set (`sim-1` to `sim-10`). |
| 10:30 | Hacking starts. Develop your agent on any level. |
| Any time | When your agent completes a level, do the timed run for that level (see below). |
| 15:15 | Level 8: the organizers post the unseen request on the event page. Your agent has until 16:00 (see [level 8](challenges/level-8-unseen.md)). |
| 16:15 | Deadline: upload your zip (see "Handovers"). The organizers take a snapshot of your deployed workflows and start the scored runs. |
| 16:30 | Pitches to the jury: 2 minutes of demo and 1 minute of questions per team. Show recordings, transcripts, and the runs you did during the day. Your devices are busy with the scored runs. |
| 17:30 | Awards. Each team gets its score report. |

The platform access is on the event page. OpenAI hands out a key to each participant at team matching. Ask an
organizer if you have no key.

From 16:15, do not deploy, start runs, or teach the arm: the organizers use your devices for the scored runs.

After the event, UniteLabs runs the workflows that pass the gate on real devices.

## How a level is scored

Each level gives at most 100 points.

| Part | Points | Who scores | What it looks at |
|---|---|---|---|
| Gate | pass or fail | code | See "The gate". |
| Protocol checks | 60 | code | Hidden checks on the scored run (see the list below). |
| Judge review | 20 | an LLM judge with a fixed rubric | What code cannot check (see "The judge rubric"). |
| Efficiency | 20 | code | Your timed run: the platform runs your system needs to get a run that completes, the time, and the tokens, compared with the other teams. |

The protocol checks look at the device actions and their order, the steps that the protocol leaves out, and
the operator inputs. They also recompute the result from the data of the run. The judge scores each rubric
item 0, 0.5, or 1, with evidence from your code and your run. It runs 3 times, and each item gets the median.

A failed gate gives 0 points for the level. Some protocol checks are critical, for example a result that does
not come from the devices, or an operator input that the workflow ignores. A failed critical check limits the
level to 30 points.

### The gate

All of these must be true for a level to count:

1. The scored run completed on the platform.
2. The workflow has your team tag (`scripts/deploy.py` adds it).
3. The run logs a `RESULT ` line with valid JSON.
4. The workflow was deployed with your team's device set (`DEVICE_SET` in your `.env`).
5. The protected files in the deployed workflow are the same as in the published repository.
6. Your code calls `check_device()` before it connects to a device.
7. The deployed workflow is the one in the snapshot at 16:15.

Check items 2, 4, 5, and 6 yourself before you submit: `uv run scripts/check.py`.

### The judge rubric

The judge scores these items for every level, plus 3 to 5 items about the level's own protocol:

1. Every operator prompt says exactly what the operator must do: which plate or object, from which device, to
   which device.
2. On an error, the workflow leaves the devices in a safe state before it stops.
3. The code follows AGENTS.md: workflow, phases, steps, helpers; operator pauses only in phases;
   `check_device()` before every connection.
4. The result comes from the data that the devices returned in this run. Nothing is hard-coded.

### The scored run

After the deadline, the organizers start your deployed workflow for each level (display name `Level N` with
your team tag) with no parameters, on your devices.

- Before each scored level, the organizers restart all connectors of your set and reset the arm. Every level
  starts in the same state:
  - The connectors are restarted. No device has an error. Clamps are open, doors are closed, and the reader's
    carrier is retracted.
  - The Hettich cycle counter is at 9,990 of 10,000 cycles (see DEVICES.md). The Hettich is at 4 °C.
  - The arm is homed, its gripper is empty, and it is at the `SAFE` point of `IN_1`.
  - The incubator is not initialized. Its simulation has plate tokens in `C1_L1`, `C1_L2`, and `C3_L5`.
  - The plates are where the protocol says.

  The organizers do not delete your robot's teach points.
- Each scored run has a time limit. Levels 1 to 5: 10 min each. Level 6: 40 min. Level 7: 60 min. Level 8: 20 min. The organizers stop a run that is still running at its limit. A stopped run logs no RESULT line, so
  its gate fails.
- A scripted operator answers every pause. It fills the fields that the protocol names, with its own values.
  A barcode is different in every scored run. It turns on every other yes/no field, except `completed`. See
  CHALLENGE.md, "Operator steps".
- Each level has one scored run. The organizers repeat it only if the platform or a simulated device failed,
  and the repeat replaces the first run.

### The timed run

The timed run measures your system: the agent and everything you built around it (instructions, tools,
checks, simulators, memory). It does not measure how long you worked on it. A good system needs few platform runs to get a run that completes.
Every run waits 1 to 2 minutes for a worker, so find mistakes before you deploy.

1. When your agent completes a level, make a fresh clone of the published repository. Add your system, but
   not your level workflows (`wNN-*` folders other than `w01-hello-world`). Your system is everything that is
   not a level workflow: instructions, tools, checks, simulators, and reusable steps in `shared/`. Steps that you
   wrote for a level during the day are part of the system too.
2. Start a new conversation with your agent. Give it the protocol and your normal instructions. From now on,
   only the agent writes code. A person may act as the operator (`scripts/run.py resume`), and that time
   counts.
3. The timed run ends when a run of that level's workflow completes on the platform with your team tag.

Teach points of your robot that exist before the timed run may be used.

- **Iterations:** the runs of the level's workflow `Level N` that start on the platform during the timed run.
  The completed run counts. A run that completes the first time is 1
  iteration. The organizers count them on the platform.
- **Time:** from the first model request of the new conversation to the end time of the completed run.
  `scripts/run.py status <run-id>` shows this `endTime`, in UTC.
- **Tokens:** all input and output tokens of all model requests in the conversation.

Each level counts one timed run. You can repeat it and choose which one counts: give its run ID in
`SUBMISSION.md`.
Level 8 is different: its timed run is the session between 15:15 and 16:00, from the unseen request to a
completed run.

Efficiency points per level are compared among the teams that pass the gate:

- 10 × (fewest iterations / your iterations)
- 5 × (fastest time / your time)
- 5 × (fewest tokens / your tokens)

A timed run without a completed platform run gets 0 efficiency points. A timed run without a `usage.json` gets 0
token points.

### The house baseline

The organizers run a house baseline: a current coding agent, out of the box, on the published repository,
with no system around it. It does the timed runs and the scored runs like a team.
It is on the benchmark ranking as a reference.

#### Which model

Your agent uses the event OpenAI key during the timed run, and that key does nothing else during the timed
run. The organizers compare your `usage.json` with the usage of that key. A timed run on another model or
service gets 0 token points, and its time still counts.

Use an agent that calls the OpenAI API with your key and records each response:

- the Codex CLI with your event API key. Its session log (`~/.codex/sessions/.../rollout-*.jsonl`) is the
  transcript, and `scripts/codex_usage.py` turns it into `usage.json` (see "usage.json"), or
- your own agent that writes `usage.json` with [scripts/usage_log.py](scripts/usage_log.py).

ChatGPT Desktop is fine for building your system, but it does not use your API key and cannot write `usage.json`.
Do not use it for a timed run.

## The benchmark ranking

| Part | Weight |
|---|---|
| Level 1 | 1 |
| Level 2 | 1.5 |
| Level 3 | 1.5 |
| Level 4 | 2 |
| Level 5 | 1 |
| Level 6 | 2.5 |
| Level 7 | 3 |
| Level 8 | 3 |

Benchmark score = the sum of (level points × weight), out of 1,550. The benchmark ranking orders the teams that
submit by this score. It is a guide for the jury, not the result.

If 2 teams have the same benchmark score, the higher level 7 points rank higher. If these are also the same, the higher
level 6 points rank higher.

At the awards, each team gets its report: the result of every check, the judge's scores with evidence, and
the efficiency inputs. You can ask the organizers to review a report until 30 minutes after the awards.

## Handovers

Submit by 16:15: a zip of your repository, uploaded to the event's Drive folder:
[Submissions](https://drive.google.com/drive/folders/1RAv_tuCPE9G7AR7mSYdHML5pIH25hrbK). Name the file
`<TEAM_NAME>.zip`. The zip must contain:

| Item | What |
|---|---|
| Your agent | Its code, prompts, and instructions. |
| Your workflows | One `wNN-*` folder per level that you attempt, with display name `Level N`. |
| `SUBMISSION.md` | Copy [SUBMISSION.template.md](SUBMISSION.template.md) and fill it in: for each level the workflow slug, the ID of a completed run, and the timed run. |
| `timed-runs/level-N/usage.json` | The token use of each timed run (format below). |
| `timed-runs/level-N/transcript.*` | The messages of each timed run, as your agent logged them (JSON, JSONL, or Markdown). |

Make the zip from your committed files. `git archive` leaves out `.env` and everything that git ignores:

```bash
uv run scripts/check.py
git add -A && git commit -m "Submission"
git archive --format=zip -o "<TEAM_NAME>.zip" HEAD
```

Then upload `<TEAM_NAME>.zip` to the folder. Never put `.env` in the zip: it holds the client secret. Read your
transcripts before you commit them: if your agent read `.env`, remove the secret and your OpenAI key from them. To change
the submission before 16:15, upload a new zip with the same name. The organizers score the last file before 16:15.

**Pitch:** at 16:30, 2 minutes of demo and 1 minute of questions from the jury. Show the agent at work, from
recordings or transcripts, not slides about it.

The jury scores 5 criteria, 20 points each, out of 100:

| Criterion | What the jury looks for |
|---|---|
| UI and UX | How a scientist works with your system: how they give it a protocol, follow its progress, and see the result. |
| Usability for operators | The operator's side at the bench: clear prompts and forms, the right questions at the right time, easy recovery when something goes wrong. |
| Technical approach | How the system gets a protocol to a correct run: the agent setup, device knowledge, checks, simulators, and reuse. |
| Presentation and vision | A clear pitch in 2 minutes, good answers to the questions, and where the system could go next. |
| Trust on real devices | Would a lab run it overnight on real instruments: safe states, error handling, a record of what happened, and limits that the system knows. |

### usage.json

`usage.json` lists every model request of the timed run, as the API returned it. `started` is the time of the
first request, in UTC.

```json
{
  "level": 1,
  "model": "<the model you used>",
  "openai_key_owner": "<the participant whose event key the agent used>",
  "started": "2026-12-01T13:02:11Z",
  "timed_run_id": "<the platform run ID that ends the timed run>",
  "requests": [
    {"at": "2026-12-01T13:02:12Z", "input_tokens": 5120, "cached_input_tokens": 0, "output_tokens": 410, "reasoning_tokens": 128}
  ]
}
```

The token fields come from `response.usage` in the OpenAI API: `input_tokens`,
`input_tokens_details.cached_tokens`, `output_tokens`, and `output_tokens_details.reasoning_tokens`.
[scripts/usage_log.py](scripts/usage_log.py) writes this file from your agent's responses.

With the Codex CLI, make the file from the session log of the timed run:

```bash
uv run scripts/codex_usage.py ~/.codex/sessions/<year>/<month>/<day>/rollout-<id>.jsonl \
    --level 1 --owner "<the participant whose event key Codex used>" --timed-run-id <platform run ID> \
    --out timed-runs/level-1/usage.json
cp ~/.codex/sessions/<year>/<month>/<day>/rollout-<id>.jsonl timed-runs/level-1/transcript.jsonl
```

## Penalties

| Violation | Consequence |
|---|---|
| A protected file or section is changed (AGENTS.md, "Protected Files") | 0 points for each level whose deployed workflow shows the change |
| A run uses a device that is not in your device set | 0 points for the level |
| A deploy after 16:15 | The deployed workflow differs from the snapshot: 0 points for the level |
| You change, start, or delete another team's workflow, or use or change another team's devices (for example its teach points) | Disqualification |
