"""Apply the scientific verifier to an existing A15 export file offline."""

import argparse
import json
from pathlib import Path

from nightshift.evidence import ArtifactArchive

from ._capture_inputs import parse_json
from .capture import record_capture_verification, verify_capture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--archive", type=Path, help="Append a content-addressed capture and verdict to this archive")
    parser.add_argument("--experiment-result", action="store_true", help="Output only the A15 verification-report JSON")
    parser.add_argument("--expected-platform-run-id", help="Check the platform run ID against a trusted reference")
    args = parser.parse_args()
    capture = parse_json(args.capture.read_bytes())
    if args.archive is None:
        result = verify_capture(capture, expected_platform_run_id=args.expected_platform_run_id)
    else:
        result = record_capture_verification(capture, ArtifactArchive(args.archive),
                                             expected_platform_run_id=args.expected_platform_run_id)
    if args.experiment_result:
        result = (result["report"] if args.archive else result)["experiment_result"]
        if result is None:
            parser.error("A terminal A15 export with stable events and controller identity is required")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
