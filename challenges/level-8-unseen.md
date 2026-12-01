# Level 8: Unseen

> Monday, 15:15. The assay runs. Then a message arrives from someone in another team: a plain-text request for
> the workcell, written the way people write. Nobody planned for it. Mara forwards it to your agent. "If the
> system only knows our 7 protocols, it is a script. Show me it is a system."

## Purpose

Show that your system is general, not built for the 7 levels. Your agent gets a request that nobody has seen,
in plain text, and turns it into a workflow that runs.

## How it works

1. At 15:15, the organizers post the request on the event page. All teams get the same text at the same time.
2. Start a new conversation with your agent, as for a timed run (JUDGING.md, "The timed run"). Give it the
   request as it is. From now on, only the agent writes code. A person may act as the operator
   (`scripts/run.py resume`).
3. The agent makes the workflow `Level 8`, deploys it, and runs it on your devices until a run completes and
   logs its `RESULT ` line.
4. You have until 16:00. This session is the timed run of level 8. Keep its `usage.json` and transcript like the
   other timed runs (`timed-runs/level-8/`).
5. After the deadline, the organizers start `Level 8` for the scored run, like the other levels.

## What you can expect

- The request uses the devices and stations of your workcell (DEVICES.md, "The workcell") and the teach points
  that exist.
- It says what it needs, in the words of a lab member, not in the format of the level protocols. It names the
  result it wants: the keys of the `RESULT` JSON.
- It can leave choices open, the way the level protocols leave steps out. Your system makes a safe choice.
- The scored run starts from the state in JUDGING.md, "The scored run", with the plates where the request says.
- Scored-run time limit: 20 min.

## How to prepare

You cannot prepare the request. You can prepare your system: everything that helps an agent read a new
request, find the device steps it needs, check its plan before a deploy, and get a run that completes the first
time. Try it on a request that you write yourself.

## Workflow

Display name: `Level 8`.
