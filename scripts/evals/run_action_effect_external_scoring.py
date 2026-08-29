#!/usr/bin/env python3
"""Public scoring for a pinned, receipt-sealed external-blind challenge."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys


ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval_pipeline.action_effect_external_holdout import score_external_predictions  # noqa: E402
from eval_pipeline.safe_io import atomic_write_text  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions", required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--precommit", required=True)
    parser.add_argument("--challenge", required=True)
    parser.add_argument("--labels", required=True)
    parser.add_argument("--trust-policy", required=True)
    parser.add_argument("--output", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    payload = score_external_predictions(
        args.predictions,
        args.receipt,
        args.precommit,
        args.challenge,
        args.labels,
        args.trust_policy,
    )
    atomic_write_text(args.output, json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
