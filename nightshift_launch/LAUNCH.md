# START NOW — NIGHTSHIFT launch kit

This kit is a planning/coordination package, not the finished app. Two interactive coordinators + 28 CLI workers = 30 sessions total. It does not launch anything until run locally. Commands target macOS/Linux. Use the existing official starter repo; do not overwrite its protected AGENTS.md or other files. The kit lives under `nightshift_launch/` in the repo root. Keep repo private; do not commit secrets. No development swarm on the official Level 8 timed run.

## 0. Both laptops: preflight (now)

In the team's already cloned private repo:

```bash
git status --short
git remote -v
codex --version
codex exec --help
uv --version
node --version
npm --version
python3 --version
```

If Codex CLI missing, install using current official instructions https://developers.openai.com/codex/ ; `npm install -g @openai/codex` if compatible. Authenticate once (`codex login` or event API authentication according to official rules). Test a tiny read-only Codex request. Keep event API keys in local env, never pasted into prompts or frontend. For benchmark timed runs use event API key and usage scripts as required, not subscription-only auth. Add docs MCP once on both laptops:

```bash
codex mcp add unitelabs --url https://docs.unitelabs.io/mcp
codex mcp list
```

If the MCP name already exists, just verify. If sandbox/network/quotas prevent a call, use docs/manual read and report blocker; don't switch to blanket unsafe execution. Check dependency versions in starter. Use a private shared Git remote, confirm `origin` points to your private team repo; preserve official GitLab remote separately. Verify `.env`, `.env.*` excluded (except safe `.env.example`); retain official timed runs, lockfiles, protected files. On A only, one human creates the organizer's .env in designated controller workspace, with assigned team/device set and credentials, following starter instructions. Do not copy it to all worktrees. Never share credentials in chat/brain status. All other workers use local mocks.

## 1. Put the kit in repository, publish once

Download ZIP, extract into repo root so `nightshift_launch/NIGHTSHIFT_CONTEXT.md` exists. If previous root context exists, V2 in this kit supersedes it. Optional: put the reference palette screenshots (without private content) under `nightshift_launch/design-references/`, and the old second-brain skill under `nightshift_launch/reference/` (review scripts before execution). A01 commits only the kit and reviewed references, pushes to private team repo. B01 pulls the same commit. Check branch first; use team's actual integration branch, not blindly `main`.

```bash
git add nightshift_launch/
git diff --cached --stat
git commit -m "Add NIGHTSHIFT V2 launch kit"
git push
```

If there are already staged unrelated changes, do not commit them; isolate kit commit. If first push needs upstream, use `git push -u origin <current-branch>` after verifying remote. B01 `git pull --ff-only` from same branch. No forced pushes.

## 2. Open two master Codex chats now

Laptop A paste `nightshift_launch/agent-prompts/A01.md` into Codex chat, then the prompt in MASTER_A.md. Laptop B paste `nightshift_launch/agent-prompts/B01.md` and MASTER_B.md. Or paste master file alone (it instructs reading role). A01 is sole canonical contract publisher; B01 works on separate platform paths and reviews, does not independently create competing contracts. Both read starter AGENTS.md etc. First 10–15 minutes: A01 publishes committed .brain/CONTRACTS.md + TASKS.md + minimal shared schema/fixtures and ownership. B01 publishes compatible web scaffolding/typed client, installs dependencies once and verifies. Run official Hello World as soon as assigned controller ready. Never modify official protected files. Do not wait for all documentation or all agents to complete before first vertical slice.

## 3. Start workers (separate terminal on each laptop)

After common foundation is committed and both laptops have pulled the same SHA, run from root of the clean integration checkout. Dry-run verifies foundation exists and prints assignments; no Codex starts. Start 5–6 at once initially, then increase to 14 if machine, auth, API quota and network handle it. Default command queues all 14 workers, running at most the specified count. Start high-priority independent work first using `--ids` if desired.

Laptop A:
```bash
python3 nightshift_launch/launch_agents.py A --base HEAD --dry-run
python3 nightshift_launch/launch_agents.py A --base HEAD --max-workers 6 --ids A15 A02 A03 A05 A09 A10 A04 A06 A07 A08 A11 A12 A13 A14
```
Laptop B:
```bash
python3 nightshift_launch/launch_agents.py B --base HEAD --dry-run
python3 nightshift_launch/launch_agents.py B --base HEAD --max-workers 6 --ids B05 B02 B03 B04 B06 B14 B07 B08 B09 B10 B11 B12 B13 B15
```
To run all 14 workers simultaneously from the start, replace `6` with `14` in either command (only after capacity confirmed). No duplicate native subagents for these same roles. Native Codex parallel feature can replace launcher if installed version supports isolated worktrees, but do not assume concurrency or shared file safety. Script launches actual CLI subprocesses via `codex exec --sandbox workspace-write -`, with separate worktrees, branch per agent, logs outside repo, per-agent 45-minute timeout adjustable via `--timeout-min`. No dangerous permissions. A15 uses local ignored config only after explicit team assignment and credential setup by human; launcher does not propagate device creds. If needed, prepare A15 worktree first or run A15 interactively on its own branch (then exclude it from launcher). Process exits do not prove work complete. Worktree names are sibling directory `<repo>-nightshift-workers/A02` etc. View logs there. A01/B01 can inspect/commit scoped diffs if worker sandbox cannot write git metadata. `--reuse` is explicit follow-up mode on stopped workers; it retains all existing edits and does not update base automatically. Do not start same worktree twice. If a batch fails quota, reduce max workers; don't spawn another competing batch. For live progress, inspect each worker's log or status JSON in sibling `logs/` directory.

## 4. Integration + autonomous follow-up (coordinators)

The launcher is deliberately not a permanent supervisor or a distributed message server. Worker status/handoffs are repo files. Leads must actively inspect local worktrees and logs, review test results and changed paths, commit reviewed branches, then push individual branches to private origin (never worker direct pushes to main). Example after reviewing a worker's commit: `git push origin nightshift/A02`. Other laptop lead `git fetch origin`; inspect `git show origin/nightshift/A02` and handoffs/status. Leads sequentially merge approved branches into one agreed integration branch, run gates, and push reviewed integration updates. Do not merge simultaneously from both leads. At every integration batch, check protected-file diff against starter; no secrets or fake metrics. Review status every 5–10 minutes, integration every 15–25 minutes. Workers use fixtures to avoid waiting on other modules. Leads send follow-up task with exact contract/ref and `--reuse` or interactive Codex in worker worktree. If update from integration needed, merge reviewed integration ref into clean worker branch only; never reset WIP. One A15 serial queue for platform runs. All workers other than controller run local tests. Use fresh independent timed clone per competition rules; do not reuse development sessions for official timed benchmark.

## 5. Human focus / deadlines

Humans: product decisions, demo storytelling, pitch video using Claude/HyperFrames, organizer questions. Leads: engineering, integration, status, automated gates and corrective loops. Check progress at least every 15–25 minutes; resolve permission/rate limit/device problems. It is not safe to leave 30 agents unmonitored for the entire event; the kit enables bounded automation, not guaranteed completion. Keep working vertical slice, record actual Level 1 + Chaos repair evidence early. Prioritize a verified runtime + event-connected premium UI, then robotics and scheduling. Long Level 6/7 runs need early queue time. 15:00 freeze; 15:15 fresh Level 8 session exact prompt, agent only writes code, finish by 16:00; 16:15 submission; 16:30 pitch. Follow official repo rules and usage logging. Use official `uv run scripts/check.py` and submission instructions, preserve required timed-runs/transcripts after redaction. Avoid fabricated metrics, unsafe recovery, extra features at cost of integration.

## Known limitations

Kit and launcher are not integrated with the actual starter repository (not available in this environment). The launcher assumes a compatible Codex CLI on PATH and committed `.brain` contracts; it does not install dependencies, implement runtime or automatically publish/merge branches. Local coordinator must adapt names/paths and verify actual SDK, local mock and Git workflow. The Python launcher was syntax/dry-run tested with a temporary local repo and fake worker command, not actual Codex authentication or real platform. No promise of all 30 running successfully at once. Preserve safety and competition rules over automation.
