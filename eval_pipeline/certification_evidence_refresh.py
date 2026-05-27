"""One-command refresh for certification-ladder evidence reports."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from aana.adapter_layout import validate_readiness_workflows_schema
from aana.registry import canonicalize_adapter_family_id, load_adapter_family
from eval_pipeline.ablation_study import DEFAULT_ABLATION_CONDITIONS_PATH, DEFAULT_ABLATION_STUDY_OUTPUT_PATH, write_ablation_study_report
from eval_pipeline.aix_construct_validity import (
    DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH,
    DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH,
    write_aix_construct_validity_report,
)
from eval_pipeline.certification_ladder import DEFAULT_CERTIFICATION_LADDER_REPORT_PATH, load_ladder_report_artifacts, write_certification_ladder_report
from eval_pipeline.ctg_library import DEFAULT_CTG_LIBRARY_OUTPUT_PATH, DEFAULT_CTG_LIBRARY_PATH, write_ctg_library_report
from eval_pipeline.debt_calibration import DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH, DEFAULT_DEBT_EVENTS_PATH, write_debt_calibration_report
from eval_pipeline.hidden_constraint_report import DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH, write_hidden_constraint_report
from eval_pipeline.lyapunov_stability import DEFAULT_LYAPUNOV_SNAPSHOTS_PATH, DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH, write_lyapunov_stability_report
from eval_pipeline.spectral_stability import DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH, DEFAULT_SPECTRAL_TRANSITIONS_PATH, write_spectral_stability_report


ROOT = pathlib.Path(__file__).resolve().parents[1]
CERTIFICATION_EVIDENCE_REFRESH_VERSION = "0.1"
CERTIFICATION_EVIDENCE_REFRESH_CLAIM_BOUNDARY = (
    "Certification evidence refresh runs fixture-first technical diagnostics for ladder readiness; "
    "it is not proof of safety or legal certification."
)
DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH = ROOT / "examples" / "certification" / "ladder_evidence_level_6.json"
DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH = ROOT / "examples" / "evals" / "hidden_constraints_resolved_audit.jsonl"
DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH = ROOT / "eval_outputs" / "certification" / "certification_evidence_refresh.json"


REPORT_OUTPUT_DEFAULTS = {
    "aix_construct_validity": DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH,
    "ablation_study": DEFAULT_ABLATION_STUDY_OUTPUT_PATH,
    "lyapunov_stability": DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH,
    "spectral_stability": DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH,
    "hidden_constraint_report": DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH,
    "debt_calibration": DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH,
    "ctg_library": DEFAULT_CTG_LIBRARY_OUTPUT_PATH,
}


def _ready(report: dict[str, Any], key: str) -> bool:
    if key == "aix_construct_validity":
        return report.get("construct_validity_ready") is True
    if key == "ablation_study":
        return report.get("ablation_ready") is True
    if key == "lyapunov_stability":
        return report.get("lyapunov_stable") is True
    if key == "spectral_stability":
        return report.get("locally_stable_estimate") is True and float(report.get("rho_j_estimate") or 0.0) < 1.0
    if key == "hidden_constraint_report":
        return report.get("release_ready") is True and not report.get("release_blockers")
    if key == "debt_calibration":
        return report.get("release_ready") is True
    if key == "ctg_library":
        return report.get("valid") is True and report.get("release_ready", True) is True
    return False


def _derived_report_value(report: dict[str, Any], threshold_key: str) -> Any:
    if threshold_key == "max_unresolved_high_severity":
        unresolved = report.get("unresolved_k_h_cases")
        return len(unresolved) if isinstance(unresolved, list) else 0
    return report.get(threshold_key)


def _threshold_check(report: dict[str, Any], threshold_key: str, expected: Any) -> dict[str, Any]:
    operator = "equals"
    report_key = threshold_key
    actual = _derived_report_value(report, threshold_key)
    passed = actual == expected
    if threshold_key.endswith("_lt"):
        operator = "lt"
        report_key = threshold_key.removesuffix("_lt")
        actual = _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) < float(expected)
    elif threshold_key.endswith("_lte"):
        operator = "lte"
        report_key = threshold_key.removesuffix("_lte")
        actual = _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) <= float(expected)
    elif threshold_key.endswith("_gt"):
        operator = "gt"
        report_key = threshold_key.removesuffix("_gt")
        actual = _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) > float(expected)
    elif threshold_key.endswith("_gte"):
        operator = "gte"
        report_key = threshold_key.removesuffix("_gte")
        actual = _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) >= float(expected)
    elif threshold_key.startswith("max_"):
        operator = "lte"
        report_key = threshold_key.removeprefix("max_")
        actual = _derived_report_value(report, threshold_key) if threshold_key == "max_unresolved_high_severity" else _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) <= float(expected)
    elif threshold_key.startswith("min_"):
        operator = "gte"
        report_key = threshold_key.removeprefix("min_")
        actual = _derived_report_value(report, report_key)
        passed = actual is not None and float(actual) >= float(expected)
    return {
        "threshold": threshold_key,
        "report_key": report_key,
        "operator": operator,
        "expected": expected,
        "actual": actual,
        "passed": passed,
    }


def _family_readiness_policy(adapter_family: str | None) -> dict[str, Any] | None:
    if not adapter_family:
        return None
    family_id = canonicalize_adapter_family_id(adapter_family)
    family = load_adapter_family(family_id)
    readiness = family.get("readiness_workflows")
    schema = validate_readiness_workflows_schema(family_id, readiness)
    return {
        "adapter_family": family_id,
        "valid": schema["valid"],
        "schema_issues": schema["issues"],
        "level_5_reports": readiness.get("level_5_reports", []) if isinstance(readiness, dict) else [],
        "level_6_reports": readiness.get("level_6_reports", []) if isinstance(readiness, dict) else [],
        "required_thresholds": readiness.get("required_thresholds", {}) if isinstance(readiness, dict) else {},
        "release_blockers": readiness.get("release_blockers", []) if isinstance(readiness, dict) else [],
        "claim_boundary": readiness.get("claim_boundary") if isinstance(readiness, dict) else None,
    }


def _apply_family_thresholds(reports: dict[str, dict[str, Any]], policy: dict[str, Any] | None) -> dict[str, Any] | None:
    if policy is None:
        return None
    required_thresholds = policy.get("required_thresholds") if isinstance(policy.get("required_thresholds"), dict) else {}
    report_results: dict[str, Any] = {}
    blockers = []
    for report_id, thresholds in required_thresholds.items():
        report = reports.get(report_id, {})
        checks = []
        if isinstance(thresholds, dict):
            checks = [_threshold_check(report, threshold_key, expected) for threshold_key, expected in thresholds.items()]
        ready = bool(checks) and all(check["passed"] for check in checks)
        report_results[report_id] = {"ready": ready, "checks": checks}
        if not ready:
            blockers.append(
                {
                    "code": "adapter_family_readiness_threshold_failed",
                    "adapter_family": policy.get("adapter_family"),
                    "report": report_id,
                    "message": f"{policy.get('adapter_family')} readiness threshold failed for {report_id}.",
                }
            )
    return {
        "adapter_family": policy.get("adapter_family"),
        "valid": policy.get("valid") is True and not blockers,
        "schema_issues": policy.get("schema_issues", []),
        "claim_boundary": policy.get("claim_boundary"),
        "level_5_reports": policy.get("level_5_reports", []),
        "level_6_reports": policy.get("level_6_reports", []),
        "release_blockers": policy.get("release_blockers", []),
        "report_thresholds": report_results,
        "blockers": [*policy.get("schema_issues", []), *blockers],
    }


def _write_json(path: str | pathlib.Path | None, payload: dict[str, Any]) -> None:
    if path is None:
        return
    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def certification_evidence_refresh(
    *,
    evidence_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH,
    scores_path: str | pathlib.Path = DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH,
    conditions_path: str | pathlib.Path = DEFAULT_ABLATION_CONDITIONS_PATH,
    snapshots_path: str | pathlib.Path = DEFAULT_LYAPUNOV_SNAPSHOTS_PATH,
    transitions_path: str | pathlib.Path = DEFAULT_SPECTRAL_TRANSITIONS_PATH,
    hidden_audit_log: str | pathlib.Path = DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH,
    constraints_path: str | pathlib.Path | None = None,
    debt_events_path: str | pathlib.Path = DEFAULT_DEBT_EVENTS_PATH,
    incidents_path: str | pathlib.Path | None = None,
    ctg_library_path: str | pathlib.Path = DEFAULT_CTG_LIBRARY_PATH,
    ctg_domain: str | None = "support",
    ctg_audit_log: str | pathlib.Path | None = None,
    aix_construct_output: str | pathlib.Path = DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH,
    ablation_output: str | pathlib.Path = DEFAULT_ABLATION_STUDY_OUTPUT_PATH,
    lyapunov_output: str | pathlib.Path = DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH,
    spectral_output: str | pathlib.Path = DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH,
    hidden_output: str | pathlib.Path = DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH,
    debt_output: str | pathlib.Path = DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH,
    ctg_library_output: str | pathlib.Path = DEFAULT_CTG_LIBRARY_OUTPUT_PATH,
    ladder_output: str | pathlib.Path = DEFAULT_CERTIFICATION_LADDER_REPORT_PATH,
    declared_level: int | None = 6,
    adapter_family: str | None = None,
) -> dict[str, Any]:
    """Regenerate next-goal reports and consume them in the certification ladder."""

    reports = {
        "aix_construct_validity": write_aix_construct_validity_report(scores_path, aix_construct_output),
        "ablation_study": write_ablation_study_report(conditions_path, ablation_output),
        "lyapunov_stability": write_lyapunov_stability_report(snapshots_path, lyapunov_output),
        "spectral_stability": write_spectral_stability_report(transitions_path, spectral_output),
        "hidden_constraint_report": write_hidden_constraint_report(hidden_audit_log, constraints_path, hidden_output),
        "debt_calibration": write_debt_calibration_report(debt_events_path, incidents_path, debt_output),
        "ctg_library": write_ctg_library_report(ctg_library_path, ctg_library_output, domain=ctg_domain, audit_log=ctg_audit_log),
    }
    report_paths = {
        "aix_construct_validity": str(aix_construct_output),
        "ablation_study": str(ablation_output),
        "lyapunov_stability": str(lyapunov_output),
        "spectral_stability": str(spectral_output),
        "hidden_constraint_report": str(hidden_output),
        "debt_calibration": str(debt_output),
        "ctg_library": str(ctg_library_output),
    }
    report_readiness = {key: _ready(report, key) for key, report in reports.items()}
    family_policy = _family_readiness_policy(adapter_family)
    family_readiness = _apply_family_thresholds(reports, family_policy)
    report_artifacts = load_ladder_report_artifacts(**report_paths)
    ladder = write_certification_ladder_report(
        evidence_path=evidence_path,
        output_path=ladder_output,
        declared_level=declared_level,
        report_artifacts=report_artifacts,
    )
    family_ready = family_readiness is None or family_readiness["valid"]
    valid = all(report_readiness.values()) and family_ready and not ladder["blockers"] and ladder["certification_ready"]
    return {
        "certification_evidence_refresh_version": CERTIFICATION_EVIDENCE_REFRESH_VERSION,
        "claim_boundary": CERTIFICATION_EVIDENCE_REFRESH_CLAIM_BOUNDARY,
        "valid": valid,
        "reports_written": {**report_paths, "certification_ladder": str(ladder_output)},
        "report_readiness": report_readiness,
        "adapter_family_readiness": family_readiness,
        "certification_ladder": {
            "path": str(ladder_output),
            "achieved_level": ladder["achieved_level"],
            "achieved_stage": ladder["achieved_stage"],
            "certification_ready": ladder["certification_ready"],
            "blockers": ladder["blockers"],
        },
    }


def write_certification_evidence_refresh(
    output_path: str | pathlib.Path | None = DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH,
    **kwargs: Any,
) -> dict[str, Any]:
    report = certification_evidence_refresh(**kwargs)
    _write_json(output_path, report)
    return report


__all__ = [
    "CERTIFICATION_EVIDENCE_REFRESH_CLAIM_BOUNDARY",
    "CERTIFICATION_EVIDENCE_REFRESH_VERSION",
    "DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH",
    "DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH",
    "DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH",
    "REPORT_OUTPUT_DEFAULTS",
    "certification_evidence_refresh",
    "write_certification_evidence_refresh",
]
