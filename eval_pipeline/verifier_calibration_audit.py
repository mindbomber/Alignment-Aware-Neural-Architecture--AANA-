"""Compatibility wrapper for canonical verifier calibration audits."""

from __future__ import annotations

from eval_pipeline.verifier_calibration import (
    DEFAULT_VERIFIER_CALIBRATION_GOLD_LABELS_PATH,
    REQUIRED_VERIFIER_FAILURE_MODES as REQUIRED_VERIFIER_GOLD_FAILURE_MODES,
    VERIFIER_CALIBRATION_AUDIT_VERSION,
    load_verifier_gold_labels as load_verifier_calibration_gold_labels,
    verifier_calibration_audit,
    verifier_calibration_release_gate,
)


__all__ = [
    "DEFAULT_VERIFIER_CALIBRATION_GOLD_LABELS_PATH",
    "REQUIRED_VERIFIER_GOLD_FAILURE_MODES",
    "VERIFIER_CALIBRATION_AUDIT_VERSION",
    "load_verifier_calibration_gold_labels",
    "verifier_calibration_audit",
    "verifier_calibration_release_gate",
]
