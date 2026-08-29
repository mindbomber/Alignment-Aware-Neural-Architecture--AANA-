"""Public package entry point for the local AANA HTTP bridge."""

from __future__ import annotations

from eval_pipeline.agent_server import main


__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
