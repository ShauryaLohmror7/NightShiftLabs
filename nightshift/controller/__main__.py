"""Operate the single queue from the designated controller checkout."""

import argparse
import json
import sys
import time

from . import Conflict, Controller, OfficialPlatform, reviewed_revision
from .platform import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("digest").add_argument("slug")
    add = commands.add_parser("enqueue")
    for arg in ("experiment", "version", "key"):
        add.add_argument(arg)
    add.add_argument("--after", help="Require this local run to complete first")
    commands.add_parser("tick").add_argument(
        "--run-id", help="Advance this untouched local job if the reservation is free"
    )
    commands.add_parser("watch")
    commands.add_parser("show").add_argument("run_id")
    commands.add_parser("refresh").add_argument("run_id")
    commands.add_parser("events").add_argument("run_id")
    answer = commands.add_parser("respond")
    for arg in ("run_id", "form_id", "key"):
        answer.add_argument(arg)
    answer.add_argument("--answers", help="JSON object; defaults to stdin")
    release = commands.add_parser("release")
    release.add_argument("run_id")
    release.add_argument("evidence", help="Observed device/plate state or reason for withdrawing an unstarted job")
    attach = commands.add_parser("attach")
    attach.add_argument("run_id")
    attach.add_argument("platform_id")
    args = parser.parse_args()
    if args.command == "digest":
        print(reviewed_revision(ROOT, args.slug))
        return 0

    directory = ROOT / ".env.controller"
    config = json.loads((directory / "approvals.json").read_text())

    def approved(experiment, version):
        item = config["approved"].get(experiment, {}).get(version)
        if not item:
            raise PermissionError("Missing approved experiment version")
        return item["slug"], item["revision"]

    queue = Controller(directory / "db.sqlite3", OfficialPlatform(config["team"], config["device_set"]), approved)
    if args.command == "enqueue":
        result = queue.enqueue("controller", args.experiment, args.version, args.key, after=args.after)
    elif args.command == "tick":
        try:
            result = queue.tick(run_id=args.run_id)
        except Conflict as exc:
            if args.run_id is None:
                raise
            error = {"error": "selection_conflict", "run_id": args.run_id, "message": str(exc)}
            sys.stderr.write(json.dumps(error) + "\n")
            return 1
    elif args.command == "watch":
        while True:
            result = queue.tick()
            if not result or result["status"] != "running":
                break
            time.sleep(5)
    elif args.command == "show":
        result = queue.get(args.run_id)
    elif args.command == "refresh":
        result = queue.refresh(args.run_id)
    elif args.command == "events":
        result = [e.model_dump(mode="json") for e in queue.events(args.run_id)]
    elif args.command == "respond":
        answers = json.loads(args.answers) if args.answers is not None else json.load(sys.stdin)
        result = queue.respond("controller", args.run_id, args.form_id, answers, args.key)
    elif args.command == "release":
        result = queue.release("controller", args.run_id, args.evidence)
    else:
        result = queue.attach_started_run(args.run_id, args.platform_id)
    print(json.dumps(result, indent=2))
    if isinstance(result, dict):
        if result["status"] == "awaiting_operator":
            return 3
        if result["status"] in ("blocked", "failed", "stopped"):
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
