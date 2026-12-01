"""Command-line entrypoint for the local workflow composition."""

import argparse
import json
import sys
from pathlib import Path

from nightshift.orchestration import Limits

from .pipeline import run_protocol


def main(argv=None, *, create_response=None, archive=None):
    parser = argparse.ArgumentParser(description="Prepare and run a workflow against an attributed local fixture.")
    parser.add_argument("protocol", type=Path)
    parser.add_argument(
        "--state", type=Path, required=True, help="Local v1 LabState JSON, including duration estimates"
    )
    parser.add_argument("--device-set", required=True, help="Catalog scope used for this local run")
    parser.add_argument("--output-dir", type=Path, required=True, help="New or empty workflow package directory")
    parser.add_argument("--archive-root", type=Path, required=True)
    parser.add_argument("--experiment-id")
    parser.add_argument("--model")
    parser.add_argument("--use-openai", action="store_true", help="Opt in to A05's server-side Responses client")
    parser.add_argument("--max-plans", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=120)
    parser.add_argument("--max-tokens", type=int)
    args = parser.parse_args(argv)
    try:
        limits = Limits(max_plans=args.max_plans, max_seconds=args.seconds, max_tokens=args.max_tokens)
    except ValueError:
        parser.error("Budget values must be finite and positive.")
    result = run_protocol(
        args.protocol,
        state_path=args.state,
        output_dir=args.output_dir,
        archive_root=args.archive_root,
        device_set=args.device_set,
        experiment_id=args.experiment_id,
        model=args.model,
        use_openai=args.use_openai,
        limits=limits,
        create_response=create_response,
        archive=archive,
    )
    sys.stdout.write(json.dumps(result.summary(), ensure_ascii=False) + "\n")
    if result.checkpoint.stage != "REPORT":
        return 2
    return 0 if result.checkpoint.report.verification == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
