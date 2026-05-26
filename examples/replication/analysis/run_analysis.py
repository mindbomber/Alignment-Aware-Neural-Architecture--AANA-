#!/usr/bin/env python
"""Regenerate public AANA replication outputs."""

from __future__ import annotations

import json
import pathlib
import sys


ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from eval_pipeline.public_replication import write_public_replication_outputs  # noqa: E402


def main() -> int:
    replication_dir = pathlib.Path(__file__).resolve().parents[1]
    result = write_public_replication_outputs(replication_dir)
    print(json.dumps({key: value for key, value in result.items() if key != "report"}, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
