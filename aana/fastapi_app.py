"""Public package entry point for the optional AANA FastAPI service."""

from __future__ import annotations

from eval_pipeline.fastapi_app import main


__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
