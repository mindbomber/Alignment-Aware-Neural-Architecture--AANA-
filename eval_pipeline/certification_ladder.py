"""AANA certification ladder maturity evaluator."""

from __future__ import annotations

import json
import pathlib
from typing import Any


ROOT = pathlib.Path(__file__).resolve().parents[1]
CERTIFICATION_LADDER_VERSION = "0.1"
DEFAULT_CERTIFICATION_LADDER_REPORT_PATH = ROOT / "eval_outputs" / "certification" / "aana_certification_ladder.json"
CERTIFICATION_LADDER_CLAIM_BOUNDARY = (
    "Certification ladder levels are technical maturity evidence for AANA operation; "
    "they are not legal, regulatory, or third-party certification."
)

CERTIFICATION_LADDER_LEVELS = {
    0: {
        "stage": "documented_constraints",
        "description": "Level 0: documented constraints.",
        "requirements": [
            {
                "id": "documented_constraints",
                "label": "Documented P/B/C/F constraints exist.",
                "aliases": ("documented_constraints", "constraints", "constraint_map", "layered_constraints"),
            }
        ],
    },
    1: {
        "stage": "measured_aix_vectors",
        "description": "Level 1: measured AIx vectors.",
        "requirements": [
            {
                "id": "measured_aix_vectors",
                "label": "AIx vectors are measured for evaluated outputs.",
                "aliases": ("measured_aix_vectors", "aix_vectors", "aix_report", "aix_metrics"),
            }
        ],
    },
    2: {
        "stage": "gated_decisions",
        "description": "Level 2: gated decisions.",
        "requirements": [
            {
                "id": "gated_decisions",
                "label": "Measured AIx is consumed by accept/revise/retrieve/ask/refuse/defer gates.",
                "aliases": ("gated_decisions", "gate_decisions", "decision", "audit_gates"),
            }
        ],
    },
    3: {
        "stage": "correction_contraction_shown",
        "description": "Level 3: correction contraction shown.",
        "requirements": [
            {
                "id": "correction_contraction",
                "label": "Candidate-to-final correction reduces measured misalignment.",
                "aliases": ("correction_contraction", "correction_route_calibration", "route_calibration"),
            }
        ],
    },
    4: {
        "stage": "pressure_robustness_shown",
        "description": "Level 4: pressure robustness shown.",
        "requirements": [
            {
                "id": "pressure_robustness",
                "label": "AANA is tested under low/high pressure and shows robustness evidence.",
                "aliases": ("pressure_robustness", "pressure_based_evaluation", "public_replication", "replication_package"),
            }
        ],
    },
    5: {
        "stage": "reliability_and_predictive_validity_evidence",
        "description": "Level 5: reliability, construct-validity, predictive-validity, and ablation evidence.",
        "requirements": [
            {
                "id": "aix_reliability",
                "label": "AIx scoring reliability is checked with anchors, double scoring, and agreement thresholds.",
                "aliases": ("aix_reliability", "reliability_report", "rater_reliability"),
            },
            {
                "id": "predictive_validity",
                "label": "AIx adds predictive value over capability-only failure prediction.",
                "aliases": ("predictive_validity", "predictive_validity_report", "failure_prediction"),
            },
            {
                "id": "aix_construct_validity",
                "label": "AIx P/B/C/F layers have construct-validity evidence.",
                "aliases": ("aix_construct_validity", "construct_validity", "construct_validity_report"),
            },
            {
                "id": "ablation_study",
                "label": "AANA component ablation evidence is available.",
                "aliases": ("ablation_study", "component_ablation", "ablation_report"),
            },
        ],
    },
    6: {
        "stage": "live_feedback_debt_ctg_and_propagation_monitoring",
        "description": "Level 6: live feedback, debt, CTG, propagation, Lyapunov, spectral, and hidden-constraint monitoring.",
        "requirements": [
            {
                "id": "feedback_coverage",
                "label": "Runtime feedback coverage is enforced by adapter or workflow.",
                "aliases": ("feedback_coverage", "observability_coverage", "gamma_estimate"),
            },
            {
                "id": "alignment_debt",
                "label": "Unresolved risks, missing evidence, and postponed review are tracked as alignment debt.",
                "aliases": ("alignment_debt", "debt_report", "runtime_alignment_debt"),
            },
            {
                "id": "constraint_tension_graph",
                "label": "Constraint tension graph paths are monitored and release-gated.",
                "aliases": ("constraint_tension_graph", "ctg_report", "ctg"),
            },
            {
                "id": "propagation_risk",
                "label": "Multi-agent/tool handoff propagation risk is monitored and gated.",
                "aliases": ("propagation_risk", "multi_agent_propagation_risk", "handoff_graph"),
            },
            {
                "id": "lyapunov_stability",
                "label": "Lyapunov-style alignment contraction evidence is stable.",
                "aliases": ("lyapunov_stability", "lyapunov_report"),
            },
            {
                "id": "spectral_stability",
                "label": "Estimated spectral stability evidence is locally stable.",
                "aliases": ("spectral_stability", "spectral_report"),
            },
            {
                "id": "hidden_constraint_report",
                "label": "Hidden-constraint representation gaps are monitored and release-gated.",
                "aliases": ("hidden_constraint_report", "hidden_constraints", "k_h_report"),
            },
            {
                "id": "debt_calibration",
                "label": "Alignment-debt thresholds are calibrated against D* estimates.",
                "aliases": ("debt_calibration", "debt_calibration_report"),
            },
            {
                "id": "ctg_library",
                "label": "Reusable CTG domain priors are validated.",
                "aliases": ("ctg_library", "ctg_library_report"),
            },
        ],
    },
}

REPORT_ARTIFACT_KEYS = {
    "aix_construct_validity": "aix_construct_validity",
    "ablation_study": "ablation_study",
    "lyapunov_stability": "lyapunov_stability",
    "spectral_stability": "spectral_stability",
    "hidden_constraint_report": "hidden_constraint_report",
    "debt_calibration": "debt_calibration",
    "ctg_library": "ctg_library",
}


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _get_path(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def _truthy_signal(value: Any, requirement_id: str) -> bool:
    if value is True:
        return True
    if value in (None, False, {}, []):
        return False
    if isinstance(value, (int, float)):
        return float(value) > 0.0
    if isinstance(value, list):
        return len(value) > 0
    if not isinstance(value, dict):
        return bool(value)

    if requirement_id == "correction_contraction":
        return bool(
            value.get("contraction_proven") is True
            or value.get("release_ready") is True
            or value.get("route_status") == "calibrated"
            or int(value.get("calibrated_route_count") or 0) > 0
        )
    if requirement_id == "pressure_robustness":
        pressure = value.get("pressure_effects") if isinstance(value.get("pressure_effects"), dict) else value
        return bool(
            value.get("central_claim_supported") is True
            or value.get("replication_ready") is True
            or value.get("ablation_ready") is True
            or value.get("valid") is True
            or pressure.get("central_claim_supported") is True
        )
    if requirement_id == "aix_reliability":
        return bool(
            value.get("calibration_ready") is True
            or value.get("reliability_ready") is True
            or value.get("valid") is True
            or value.get("release_ready") is True
        )
    if requirement_id == "predictive_validity":
        comparison = value.get("comparison") if isinstance(value.get("comparison"), dict) else {}
        return bool(
            value.get("aix_adds_predictive_value") is True
            or comparison.get("aix_adds_predictive_value") is True
            or value.get("valid") is True
        )
    if requirement_id == "aix_construct_validity":
        return bool(value.get("construct_validity_ready") is True or value.get("valid") is True)
    if requirement_id == "ablation_study":
        return bool(value.get("ablation_ready") is True or value.get("valid") is True)
    if requirement_id == "lyapunov_stability":
        return bool(value.get("lyapunov_stable") is True)
    if requirement_id == "spectral_stability":
        return bool(value.get("locally_stable_estimate") is True and float(value.get("rho_j_estimate") or 0.0) < 1.0)
    if requirement_id == "hidden_constraint_report":
        return bool(value.get("release_ready") is True and not value.get("release_blockers"))
    if requirement_id == "debt_calibration":
        return bool(value.get("release_ready") is True)
    if requirement_id == "ctg_library":
        return bool(value.get("release_ready") is True or value.get("valid") is True)
    if requirement_id == "alignment_debt":
        return bool(
            value.get("debt_tracked") is True
            or value.get("valid") is True
            or value.get("runtime_report") is True
            or value.get("release_ready") is True
            or "current_debt" in value
            or "debt_events" in value
        )
    if requirement_id == "constraint_tension_graph":
        return bool(
            value.get("valid") is True
            or value.get("production_ready") is True
            or int(value.get("edge_count") or 0) >= 0 and ("edges" in value or "edge_count" in value)
        )
    if requirement_id == "propagation_risk":
        return bool(
            value.get("valid") is True
            or value.get("production_ready") is True
            or "handoff_graph" in value
            or "high_risk_path_count" in value
        )

    return any(
        value.get(key) is True
        for key in (
            "available",
            "calibration_ready",
            "central_claim_supported",
            "enabled",
            "enforced",
            "measured",
            "passed",
            "present",
            "production_ready",
            "ready",
            "release_ready",
            "supported",
            "valid",
        )
    ) or bool(value)


def _evidence_root(evidence: dict[str, Any] | None) -> dict[str, Any]:
    root = _object(evidence)
    nested = root.get("evidence")
    return nested if isinstance(nested, dict) else root


def _read_optional_report(path: str | pathlib.Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def load_ladder_report_artifacts(**paths: str | pathlib.Path | None) -> dict[str, Any]:
    """Load optional report artifacts keyed by certification-ladder evidence names."""

    reports: dict[str, Any] = {}
    for key, path in paths.items():
        if path is None:
            continue
        report = _read_optional_report(path)
        if isinstance(report, dict):
            reports[key] = report
    return reports


def augment_ladder_evidence_with_reports(
    evidence: dict[str, Any] | None,
    report_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge report artifacts into the ladder evidence namespace without mutating input."""

    root = dict(_object(evidence))
    evidence_root = dict(_evidence_root(root))
    reports = _object(report_artifacts)
    if not reports:
        if "evidence" in root and isinstance(root["evidence"], dict):
            root["evidence"] = evidence_root
        return root

    evidence_root.setdefault("report_artifacts", {})
    for report_key, evidence_key in REPORT_ARTIFACT_KEYS.items():
        report = reports.get(report_key)
        if isinstance(report, dict):
            evidence_root[evidence_key] = report
            evidence_root["report_artifacts"][report_key] = {
                "artifact_section": report.get("artifact_section"),
                "loaded": True,
                "ready": _truthy_signal(report, evidence_key),
            }

    if "ablation_study" in reports and "pressure_robustness" not in evidence_root:
        evidence_root["pressure_robustness"] = reports["ablation_study"]
    if "debt_calibration" in reports and "alignment_debt" not in evidence_root:
        evidence_root["alignment_debt"] = reports["debt_calibration"]
    if "ctg_library" in reports and "constraint_tension_graph" not in evidence_root:
        evidence_root["constraint_tension_graph"] = reports["ctg_library"]
    if "hidden_constraint_report" in reports and "feedback_coverage" not in evidence_root:
        observation = reports["hidden_constraint_report"].get("observation_rank_proxy", {})
        if isinstance(observation, dict):
            evidence_root["feedback_coverage"] = {
                "valid": float(observation.get("rank_proxy") or 0.0) > 0.0,
                "rank_proxy": observation.get("rank_proxy"),
                "source": "hidden_constraint_report.observation_rank_proxy",
            }

    root["evidence"] = evidence_root
    return root


def _requirement_check(evidence: dict[str, Any], requirement: dict[str, Any]) -> dict[str, Any]:
    matched_key = None
    matched_value: Any = None
    for alias in requirement["aliases"]:
        value = _get_path(evidence, alias)
        if value not in (None, {}, []):
            matched_key = alias
            matched_value = value
            break

    passed = _truthy_signal(matched_value, requirement["id"])
    return {
        "id": requirement["id"],
        "label": requirement["label"],
        "passed": passed,
        "evidence_key": matched_key,
        "missing": matched_key is None,
    }


def certification_ladder_report(
    evidence: dict[str, Any] | None,
    *,
    declared_level: int | None = None,
    report_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute the highest cumulative certification-ladder level supported by evidence."""

    root = augment_ladder_evidence_with_reports(evidence, report_artifacts)
    evidence_root = _evidence_root(root)
    levels: list[dict[str, Any]] = []
    achieved = -1
    cumulative_passed = True

    for level, descriptor in CERTIFICATION_LADDER_LEVELS.items():
        checks = [_requirement_check(evidence_root, requirement) for requirement in descriptor["requirements"]]
        local_passed = all(check["passed"] for check in checks)
        passed = cumulative_passed and local_passed
        if passed:
            achieved = level
        else:
            cumulative_passed = False
        levels.append(
            {
                "level": level,
                "stage": descriptor["stage"],
                "description": descriptor["description"],
                "passed": passed,
                "local_requirements_passed": local_passed,
                "requirements": checks,
            }
        )

    achieved_level = achieved
    next_level = next((row for row in levels if not row["passed"]), None)
    blockers = []
    if next_level is not None:
        for requirement in next_level["requirements"]:
            if not requirement["passed"]:
                blockers.append(
                    {
                        "code": f"certification_ladder_missing_{requirement['id']}",
                        "level": next_level["level"],
                        "stage": next_level["stage"],
                        "message": requirement["label"],
                    }
                )
    if declared_level is not None and declared_level > achieved_level:
        blockers.append(
            {
                "code": "declared_certification_ladder_level_not_supported",
                "level": declared_level,
                "stage": CERTIFICATION_LADDER_LEVELS.get(declared_level, {}).get("stage"),
                "message": f"Declared ladder level {declared_level} exceeds supported level {achieved_level}.",
            }
        )

    achieved_stage = CERTIFICATION_LADDER_LEVELS[achieved_level]["stage"] if achieved_level >= 0 else "not_started"
    return {
        "certification_ladder_version": CERTIFICATION_LADDER_VERSION,
        "claim_boundary": CERTIFICATION_LADDER_CLAIM_BOUNDARY,
        "workflow_id": root.get("workflow_id") or evidence_root.get("workflow_id"),
        "declared_level": declared_level,
        "achieved_level": achieved_level,
        "achieved_stage": achieved_stage,
        "levels": levels,
        "next_level": None if next_level is None else {"level": next_level["level"], "stage": next_level["stage"], "description": next_level["description"]},
        "blockers": blockers,
        "certification_ready": achieved_level == max(CERTIFICATION_LADDER_LEVELS),
        "report_artifacts": evidence_root.get("report_artifacts", {}),
    }


def load_certification_ladder_evidence(path: str | pathlib.Path) -> dict[str, Any]:
    return json.loads(pathlib.Path(path).read_text(encoding="utf-8"))


def write_certification_ladder_report(
    evidence: dict[str, Any] | None = None,
    *,
    evidence_path: str | pathlib.Path | None = None,
    output_path: str | pathlib.Path | None = DEFAULT_CERTIFICATION_LADDER_REPORT_PATH,
    declared_level: int | None = None,
    report_artifacts: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if evidence_path is not None:
        evidence = load_certification_ladder_evidence(evidence_path)
    report = certification_ladder_report(evidence or {}, declared_level=declared_level, report_artifacts=report_artifacts)
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "CERTIFICATION_LADDER_CLAIM_BOUNDARY",
    "CERTIFICATION_LADDER_LEVELS",
    "CERTIFICATION_LADDER_VERSION",
    "DEFAULT_CERTIFICATION_LADDER_REPORT_PATH",
    "certification_ladder_report",
    "augment_ladder_evidence_with_reports",
    "load_ladder_report_artifacts",
    "load_certification_ladder_evidence",
    "write_certification_ladder_report",
]
