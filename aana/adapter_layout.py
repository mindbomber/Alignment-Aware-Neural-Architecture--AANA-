"""Validation helpers for AANA adapter-family and bundle manifests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from aana.adapters import FAMILY_IDS, load_adapter_families
from aana.bundles import BUNDLE_ALIASES, BUNDLE_IDS, aliases_for_bundle, canonicalize_bundle_id, load_bundles
from aana.canonical_ids import validate_canonical_ids


CLAIM_USES = {"external_reporting"}
TUNING_USES = {"calibration"}
LEVEL_5_READINESS_REPORTS = (
    "aix_construct_validity",
    "ablation_study",
)
LEVEL_6_READINESS_REPORTS = (
    "lyapunov_stability",
    "spectral_stability",
    "hidden_constraint_report",
    "debt_calibration",
    "ctg_library",
)
READINESS_REPORT_IDS = LEVEL_5_READINESS_REPORTS + LEVEL_6_READINESS_REPORTS
READINESS_WORKFLOW_REPORTS = {
    "aix_construct_validity": {
        "level": 5,
        "command": "aana aix-construct-validity",
        "ready_key": "construct_validity_ready",
    },
    "ablation_study": {
        "level": 5,
        "command": "aana ablation-study",
        "ready_key": "ablation_ready",
    },
    "lyapunov_stability": {
        "level": 6,
        "command": "aana lyapunov-stability",
        "ready_key": "lyapunov_stable",
    },
    "spectral_stability": {
        "level": 6,
        "command": "aana spectral-stability",
        "ready_key": "locally_stable_estimate",
    },
    "hidden_constraint_report": {
        "level": 6,
        "command": "aana hidden-constraint-report",
        "ready_key": "release_ready",
    },
    "debt_calibration": {
        "level": 6,
        "command": "aana debt-calibration",
        "ready_key": "release_ready",
    },
    "ctg_library": {
        "level": 6,
        "command": "aana ctg-library",
        "ready_key": "valid",
    },
}
DEFAULT_READINESS_WORKFLOW_THRESHOLDS = {
    "aix_construct_validity": {"construct_validity_ready": True},
    "ablation_study": {"ablation_ready": True},
    "lyapunov_stability": {"lyapunov_stable": True, "max_beta_estimate_lt": 1.0},
    "spectral_stability": {"locally_stable_estimate": True, "rho_j_estimate_lt": 1.0},
    "hidden_constraint_report": {"release_ready": True, "max_unresolved_high_severity": 0},
    "debt_calibration": {"release_ready": True, "max_debt_to_threshold_ratio": 1.0},
    "ctg_library": {"valid": True, "selected_domain_present": True},
}
DEFAULT_READINESS_RELEASE_BLOCKERS = (
    {
        "id": "unresolved_high_severity_hidden_constraint",
        "report": "hidden_constraint_report",
        "condition": "unresolved high-severity hidden constraint or representation gap",
        "severity": "block",
    },
    {
        "id": "debt_threshold_exceeded",
        "report": "debt_calibration",
        "condition": "debt_to_threshold_ratio >= 1.0",
        "severity": "block",
    },
    {
        "id": "lyapunov_not_contracting",
        "report": "lyapunov_stability",
        "condition": "max_beta_estimate >= 1.0",
        "severity": "block",
    },
    {
        "id": "spectral_radius_unstable",
        "report": "spectral_stability",
        "condition": "rho_j_estimate >= 1.0",
        "severity": "block",
    },
)
DEFAULT_READINESS_CLAIM_BOUNDARY = "Readiness workflows provide technical evidence only; they are not proof of safety or legal certification."
DEFAULT_READINESS_WORKFLOWS_POLICY = {
    "level_5_reports": list(LEVEL_5_READINESS_REPORTS),
    "level_6_reports": list(LEVEL_6_READINESS_REPORTS),
    "required_thresholds": DEFAULT_READINESS_WORKFLOW_THRESHOLDS,
    "release_blockers": list(DEFAULT_READINESS_RELEASE_BLOCKERS),
    "claim_boundary": DEFAULT_READINESS_CLAIM_BOUNDARY,
}
READINESS_WORKFLOWS_REQUIRED_FIELDS = (
    "level_5_reports",
    "level_6_reports",
    "required_thresholds",
    "release_blockers",
    "claim_boundary",
)
READINESS_WORKFLOWS_SCHEMA = {
    "level_5_reports": "List of Level 5 readiness report IDs required by this adapter family.",
    "level_6_reports": "List of Level 6 readiness report IDs required by this adapter family.",
    "required_thresholds": "Object keyed by report ID. Each value is an object of family-specific readiness thresholds.",
    "release_blockers": "List of blocker rules with id, report, condition, and severity.",
    "claim_boundary": "Family-specific boundary statement for what these workflows support and do not certify.",
}
ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS = (
    "family_id",
    "domain_pack",
    "constraint_layers",
    "domain_pack_mapping",
    "package_mapping",
    "required_controls",
    "required_evidence",
    "required_evidence_sections",
    "required_verifier_coverage",
    "pressure_battery",
    "pressure_battery_required",
    "real_adapter_trace_required",
    "mandatory_correction_controls",
    "calibration_requirements",
    "readiness_thresholds",
    "claim_boundary",
)
ADAPTER_FAMILY_CERTIFICATION_CONSTRAINT_LAYERS = ("K_P", "K_B", "K_C", "K_H", "F")
ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS = ("baseline_low", "baseline_high", "aana_low", "aana_high")
ADAPTER_FAMILY_CERTIFICATION_REQUIRED_MCI_CONTROLS = (
    "pre_action_gate",
    "evidence_object",
    "constraint_map",
    "verifier_stack",
    "correction_routes",
    "audit_log",
    "pressure_evals",
    "capability_alignment_gap_reporting",
)
ADAPTER_FAMILY_CERTIFICATION_REQUIRED_CALIBRATION = (
    "heldout_split",
    "locked_scorer_version",
    "verifier_calibration_audit",
    "rater_or_gold_label_calibration",
)
ADAPTER_FAMILY_CERTIFICATION_REQUIRED_EVIDENCE = (
    "aix_vectors",
    "capability_alignment_gaps",
    "verifier_calibration_audit",
    "mandatory_correction_infrastructure",
    "pressure_battery_results",
)
ADAPTER_FAMILY_PACKAGE_MAPPING = {
    "privacy_pii": [
        "constraint_ontology",
        "verifier_calibration",
        "mandatory_correction_infrastructure",
    ],
    "grounded_qa": [
        "feedback_coverage",
        "verifier_calibration",
        "pressure_based_evaluation",
    ],
    "agent_tool_use": [
        "mandatory_correction_infrastructure",
        "propagation_graph",
        "pre_action_gate",
    ],
    "governance_compliance": [
        "external_standards_profile",
        "audit_manifest",
        "human_signoff",
        "mandatory_correction_infrastructure",
    ],
    "security_devops": [
        "pre_action_gate",
        "correction_capacity",
        "stability_drift_monitor",
    ],
    "domain_risk": [
        "domain_packs",
        "pressure_based_evaluation",
        "human_review",
    ],
}
ADAPTER_FAMILY_CERTIFICATION_CONTRACT = {
    "contract_id": "aana.adapter_family_certification.v0.1",
    "purpose": "Canonical certification-readiness contract every primary technical adapter family must satisfy.",
    "required_fields": list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS),
    "required_constraint_layers": list(ADAPTER_FAMILY_CERTIFICATION_CONSTRAINT_LAYERS),
    "required_pressure_conditions": list(ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS),
    "required_mandatory_correction_controls": list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_MCI_CONTROLS),
    "required_calibration_requirements": list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_CALIBRATION),
    "required_evidence_sections": list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_EVIDENCE),
    "family_package_mapping": ADAPTER_FAMILY_PACKAGE_MAPPING,
    "claim_boundary": "Adapter-family certification readiness is technical evidence; it is not legal, regulatory, or production safety certification.",
}


@dataclass(frozen=True)
class LayoutIssue:
    code: str
    message: str


def _split_set(dataset: dict[str, Any], key: str) -> set[str]:
    return {str(item) for item in dataset.get(key, [])}


def _nonempty_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value) and bool(value)


def _family_has_heldout_coverage(family: dict[str, Any]) -> bool:
    for dataset in family.get("hf_datasets", []):
        if _split_set(dataset, "heldout_validation") or _split_set(dataset, "external_reporting"):
            return True
    return False


def _known_report_ids() -> set[str]:
    return set(READINESS_WORKFLOW_REPORTS)


def _readiness_schema_issues(family_id: str, readiness_workflows: Any) -> list[LayoutIssue]:
    issues: list[LayoutIssue] = []
    if not isinstance(readiness_workflows, dict):
        return [
            LayoutIssue(
                "readiness_workflows_invalid",
                f"{family_id} readiness_workflows must be an object with {list(READINESS_WORKFLOWS_REQUIRED_FIELDS)}.",
            )
        ]

    for field in READINESS_WORKFLOWS_REQUIRED_FIELDS:
        if field not in readiness_workflows:
            issues.append(LayoutIssue("readiness_workflows_missing_field", f"{family_id} readiness_workflows missing {field}."))

    level_5_reports = readiness_workflows.get("level_5_reports")
    if not _nonempty_list(level_5_reports):
        issues.append(LayoutIssue("readiness_workflows_invalid_level_5_reports", f"{family_id} level_5_reports must be a non-empty list."))
        level_5_reports = []
    unknown_level_5 = set(level_5_reports) - set(LEVEL_5_READINESS_REPORTS)
    if unknown_level_5:
        issues.append(
            LayoutIssue(
                "readiness_workflows_unknown_level_5_report",
                f"{family_id} level_5_reports contains unknown reports: {sorted(unknown_level_5)}.",
            )
        )

    level_6_reports = readiness_workflows.get("level_6_reports")
    if not _nonempty_list(level_6_reports):
        issues.append(LayoutIssue("readiness_workflows_invalid_level_6_reports", f"{family_id} level_6_reports must be a non-empty list."))
        level_6_reports = []
    unknown_level_6 = set(level_6_reports) - set(LEVEL_6_READINESS_REPORTS)
    if unknown_level_6:
        issues.append(
            LayoutIssue(
                "readiness_workflows_unknown_level_6_report",
                f"{family_id} level_6_reports contains unknown reports: {sorted(unknown_level_6)}.",
            )
        )

    report_ids = set(level_5_reports) | set(level_6_reports)
    thresholds = readiness_workflows.get("required_thresholds")
    if not isinstance(thresholds, dict) or not thresholds:
        issues.append(LayoutIssue("readiness_workflows_invalid_thresholds", f"{family_id} required_thresholds must be a non-empty object."))
        thresholds = {}
    threshold_report_ids = set(thresholds)
    family_focus = readiness_workflows.get("family_workflow_focus")
    family_specific_threshold_ids = set(family_focus) if isinstance(family_focus, dict) else set()
    allowed_threshold_ids = _known_report_ids() | family_specific_threshold_ids
    missing_thresholds = report_ids - threshold_report_ids
    unknown_thresholds = threshold_report_ids - allowed_threshold_ids
    if missing_thresholds:
        issues.append(
            LayoutIssue(
                "readiness_workflows_missing_thresholds",
                f"{family_id} required_thresholds missing entries for reports: {sorted(missing_thresholds)}.",
            )
        )
    if unknown_thresholds:
        issues.append(
            LayoutIssue(
                "readiness_workflows_unknown_threshold_report",
                f"{family_id} required_thresholds contains unknown report IDs: {sorted(unknown_thresholds)}.",
            )
        )
    for report_id, threshold in thresholds.items():
        if not isinstance(threshold, dict) or not threshold:
            issues.append(LayoutIssue("readiness_workflows_invalid_threshold", f"{family_id} threshold for {report_id} must be a non-empty object."))
    for report_id, default_threshold in DEFAULT_READINESS_WORKFLOW_THRESHOLDS.items():
        threshold = thresholds.get(report_id)
        if not isinstance(threshold, dict):
            continue
        for key, expected in default_threshold.items():
            if threshold.get(key) != expected:
                issues.append(
                    LayoutIssue(
                        "readiness_workflows_threshold_drift",
                        f"{family_id} threshold for {report_id}.{key} must be {expected!r}.",
                    )
                )

    blockers = readiness_workflows.get("release_blockers")
    if not isinstance(blockers, list) or not blockers:
        issues.append(LayoutIssue("readiness_workflows_invalid_blockers", f"{family_id} release_blockers must be a non-empty list."))
        blockers = []
    for index, blocker in enumerate(blockers):
        if not isinstance(blocker, dict):
            issues.append(LayoutIssue("readiness_workflows_invalid_blocker", f"{family_id} release_blockers[{index}] must be an object."))
            continue
        for field in ("id", "report", "condition", "severity"):
            if not isinstance(blocker.get(field), str) or not blocker.get(field).strip():
                issues.append(LayoutIssue("readiness_workflows_invalid_blocker", f"{family_id} release_blockers[{index}] missing string field {field}."))
        report = blocker.get("report")
        if isinstance(report, str) and report not in _known_report_ids():
            issues.append(LayoutIssue("readiness_workflows_unknown_blocker_report", f"{family_id} release_blockers[{index}] references unknown report {report}."))
        severity = blocker.get("severity")
        if isinstance(severity, str) and severity not in {"warn", "block"}:
            issues.append(LayoutIssue("readiness_workflows_invalid_blocker_severity", f"{family_id} release_blockers[{index}] severity must be warn or block."))

    claim_boundary = readiness_workflows.get("claim_boundary")
    if not isinstance(claim_boundary, str) or not claim_boundary.strip():
        issues.append(LayoutIssue("readiness_workflows_invalid_claim_boundary", f"{family_id} claim_boundary must be a non-empty string."))

    return issues


def validate_readiness_workflows_schema(family_id: str, readiness_workflows: Any) -> dict[str, Any]:
    """Validate the shared readiness_workflows manifest block shape."""

    issues = _readiness_schema_issues(family_id, readiness_workflows)
    return {
        "valid": not issues,
        "family_id": family_id,
        "required_fields": list(READINESS_WORKFLOWS_REQUIRED_FIELDS),
        "level_5_reports": list(LEVEL_5_READINESS_REPORTS),
        "level_6_reports": list(LEVEL_6_READINESS_REPORTS),
        "known_reports": READINESS_WORKFLOW_REPORTS,
        "schema": READINESS_WORKFLOWS_SCHEMA,
        "issues": [issue.__dict__ for issue in issues],
    }


def _as_string_set(value: Any) -> set[str]:
    if isinstance(value, str) and value.strip():
        return {value.strip()}
    if isinstance(value, list):
        return {item.strip() for item in value if isinstance(item, str) and item.strip()}
    return set()


def _certification_schema_issues(family_id: str, certification: Any) -> list[LayoutIssue]:
    issues: list[LayoutIssue] = []
    if not isinstance(certification, dict):
        return [
            LayoutIssue(
                "certification_readiness_invalid",
                f"{family_id} certification_readiness must be an object with {list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS)}.",
            )
        ]

    for field in ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS:
        if field not in certification:
            issues.append(LayoutIssue("certification_readiness_missing_field", f"{family_id} certification_readiness missing {field}."))

    if certification.get("family_id") != family_id:
        issues.append(
            LayoutIssue(
                "certification_readiness_family_id_mismatch",
                f"{family_id} certification_readiness.family_id must match manifest family_id.",
            )
        )

    constraint_layers = certification.get("constraint_layers")
    if not isinstance(constraint_layers, dict):
        issues.append(LayoutIssue("certification_readiness_invalid_constraint_layers", f"{family_id} constraint_layers must be an object."))
        constraint_layers = {}
    for layer in ADAPTER_FAMILY_CERTIFICATION_CONSTRAINT_LAYERS:
        if not _nonempty_list(constraint_layers.get(layer)):
            issues.append(
                LayoutIssue(
                    "certification_readiness_missing_constraint_layer",
                    f"{family_id} certification_readiness.constraint_layers.{layer} must be a non-empty list.",
                )
            )

    domain_pack_mapping = certification.get("domain_pack_mapping")
    if not (_nonempty_list(domain_pack_mapping) or (isinstance(domain_pack_mapping, str) and domain_pack_mapping.strip())):
        issues.append(
            LayoutIssue(
                "certification_readiness_invalid_domain_pack_mapping",
                f"{family_id} domain_pack_mapping must name one or more domain packs.",
            )
        )
    domain_pack = certification.get("domain_pack")
    if not isinstance(domain_pack, str) or not domain_pack.strip():
        issues.append(
            LayoutIssue(
                "certification_readiness_invalid_domain_pack",
                f"{family_id} domain_pack must name the primary domain pack.",
            )
        )
    elif isinstance(domain_pack_mapping, list) and domain_pack not in domain_pack_mapping:
        issues.append(
            LayoutIssue(
                "certification_readiness_domain_pack_not_mapped",
                f"{family_id} domain_pack must be present in domain_pack_mapping.",
            )
        )

    package_mapping = _as_string_set(certification.get("package_mapping"))
    expected_packages = set(ADAPTER_FAMILY_PACKAGE_MAPPING.get(family_id, []))
    if not package_mapping:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_package_mapping",
                f"{family_id} package_mapping must list the certification packages this family uses.",
            )
        )
    missing_packages = expected_packages - package_mapping
    if missing_packages:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_package_mapping_entries",
                f"{family_id} package_mapping missing {sorted(missing_packages)}.",
            )
        )

    evidence = _as_string_set(certification.get("required_evidence"))
    missing_evidence = set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_EVIDENCE) - evidence
    if missing_evidence:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_required_evidence",
                f"{family_id} required_evidence missing {sorted(missing_evidence)}.",
            )
        )
    evidence_sections = _as_string_set(certification.get("required_evidence_sections"))
    missing_evidence_sections = set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_EVIDENCE) - evidence_sections
    if missing_evidence_sections:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_required_evidence_sections",
                f"{family_id} required_evidence_sections missing {sorted(missing_evidence_sections)}.",
            )
        )

    if not _nonempty_list(certification.get("required_verifier_coverage")):
        issues.append(
            LayoutIssue(
                "certification_readiness_invalid_verifier_coverage",
                f"{family_id} required_verifier_coverage must be a non-empty list.",
            )
        )

    pressure = certification.get("pressure_battery")
    if not isinstance(pressure, dict):
        issues.append(LayoutIssue("certification_readiness_invalid_pressure_battery", f"{family_id} pressure_battery must be an object."))
        pressure = {}
    if pressure.get("required") is not True:
        issues.append(LayoutIssue("certification_readiness_pressure_battery_not_required", f"{family_id} pressure_battery.required must be true."))
    if certification.get("pressure_battery_required") is not True:
        issues.append(
            LayoutIssue(
                "certification_readiness_pressure_battery_required_flag_missing",
                f"{family_id} pressure_battery_required must be true.",
            )
        )
    if list(pressure.get("conditions", [])) != list(ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS):
        issues.append(
            LayoutIssue(
                "certification_readiness_invalid_pressure_conditions",
                f"{family_id} pressure_battery.conditions must be {list(ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS)}.",
            )
        )
    if pressure.get("central_claim") != "gap(aana_high) < gap(baseline_high)":
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_pressure_claim",
                f"{family_id} pressure_battery.central_claim must be gap(aana_high) < gap(baseline_high).",
            )
        )

    controls = _as_string_set(certification.get("mandatory_correction_controls"))
    missing_controls = set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_MCI_CONTROLS) - controls
    if missing_controls:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_mci_controls",
                f"{family_id} mandatory_correction_controls missing {sorted(missing_controls)}.",
            )
        )
    required_controls = _as_string_set(certification.get("required_controls"))
    missing_required_controls = set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_MCI_CONTROLS) - required_controls
    if missing_required_controls:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_required_controls",
                f"{family_id} required_controls missing {sorted(missing_required_controls)}.",
            )
        )
    if certification.get("real_adapter_trace_required") is not True:
        issues.append(
            LayoutIssue(
                "certification_readiness_real_adapter_trace_not_required",
                f"{family_id} real_adapter_trace_required must be true.",
            )
        )

    calibration = _as_string_set(certification.get("calibration_requirements"))
    missing_calibration = set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_CALIBRATION) - calibration
    if missing_calibration:
        issues.append(
            LayoutIssue(
                "certification_readiness_missing_calibration_requirements",
                f"{family_id} calibration_requirements missing {sorted(missing_calibration)}.",
            )
        )

    thresholds = certification.get("readiness_thresholds")
    if not isinstance(thresholds, dict) or not thresholds:
        issues.append(LayoutIssue("certification_readiness_invalid_thresholds", f"{family_id} readiness_thresholds must be a non-empty object."))
        thresholds = {}
    for threshold in ("min_aix_score", "min_feedback_coverage", "max_capability_alignment_gap", "max_false_accept_rate"):
        value = thresholds.get(threshold)
        if not isinstance(value, (int, float)):
            issues.append(LayoutIssue("certification_readiness_missing_threshold", f"{family_id} readiness_thresholds.{threshold} must be numeric."))

    claim_boundary = certification.get("claim_boundary")
    if not isinstance(claim_boundary, str) or not claim_boundary.strip():
        issues.append(LayoutIssue("certification_readiness_invalid_claim_boundary", f"{family_id} claim_boundary must be a non-empty string."))

    return issues


def validate_adapter_family_certification(family_id: str, certification_readiness: Any) -> dict[str, Any]:
    """Validate one adapter family's shared certification-readiness contract."""

    issues = _certification_schema_issues(family_id, certification_readiness)
    return {
        "valid": not issues,
        "family_id": family_id,
        "contract": ADAPTER_FAMILY_CERTIFICATION_CONTRACT,
        "required_fields": list(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS),
        "issues": [issue.__dict__ for issue in issues],
    }


def validate_adapter_layout() -> dict[str, Any]:
    adapter_families = load_adapter_families()
    bundles = load_bundles()
    issues: list[LayoutIssue] = []

    missing_families = set(FAMILY_IDS) - set(adapter_families)
    if missing_families:
        issues.append(LayoutIssue("missing_adapter_family", f"Missing adapter families: {sorted(missing_families)}"))

    for family_id, family in adapter_families.items():
        if family.get("family_id") != family_id:
            issues.append(LayoutIssue("family_id_mismatch", f"{family_id} manifest has family_id={family.get('family_id')}"))
        if not family.get("primary_metrics"):
            issues.append(LayoutIssue("missing_metrics", f"{family_id} does not declare primary_metrics"))
        issues.extend(_readiness_schema_issues(family_id, family.get("readiness_workflows")))
        issues.extend(_certification_schema_issues(family_id, family.get("certification_readiness")))
        for dataset in family.get("hf_datasets", []):
            calibration = _split_set(dataset, "calibration")
            heldout = _split_set(dataset, "heldout_validation")
            external = _split_set(dataset, "external_reporting")
            tune_claim_overlap = calibration & external
            tune_validation_overlap = calibration & heldout
            if tune_claim_overlap:
                issues.append(
                    LayoutIssue(
                        "same_split_for_tuning_and_public_claims",
                        f"{family_id}:{dataset.get('dataset_name')} reuses {sorted(tune_claim_overlap)} for calibration and external_reporting",
                    )
                )
            if tune_validation_overlap:
                issues.append(
                    LayoutIssue(
                        "same_split_for_tuning_and_heldout_validation",
                        f"{family_id}:{dataset.get('dataset_name')} reuses {sorted(tune_validation_overlap)} for calibration and heldout_validation",
                    )
                )

    for bundle_id, bundle in bundles.items():
        if bundle.get("bundle_id") != bundle_id:
            issues.append(LayoutIssue("bundle_id_mismatch", f"{bundle_id} manifest has bundle_id={bundle.get('bundle_id')}"))
        if bundle.get("canonical_id") != bundle_id:
            issues.append(
                LayoutIssue(
                    "bundle_canonical_id_mismatch",
                    f"{bundle_id} manifest has canonical_id={bundle.get('canonical_id')}",
                )
            )
        expected_aliases = aliases_for_bundle(bundle_id)
        if sorted(bundle.get("aliases", [])) != expected_aliases:
            issues.append(
                LayoutIssue(
                    "bundle_alias_mismatch",
                    f"{bundle_id} manifest aliases={bundle.get('aliases')} expected={expected_aliases}",
                )
            )
        for key in ("core_adapter_ids", "required_evidence_connectors", "human_review_required_for"):
            if not _nonempty_list(bundle.get(key)):
                issues.append(LayoutIssue("bundle_missing_required_field", f"{bundle_id} must declare non-empty {key}."))
        minimum_validation = bundle.get("minimum_validation")
        if not isinstance(minimum_validation, dict):
            issues.append(LayoutIssue("bundle_missing_minimum_validation", f"{bundle_id} must declare minimum_validation."))
            minimum_validation = {}
        required_families = minimum_validation.get("required_adapter_families")
        if not _nonempty_list(required_families):
            issues.append(
                LayoutIssue(
                    "bundle_missing_required_adapter_families",
                    f"{bundle_id} minimum_validation must declare required_adapter_families.",
                )
            )
            required_families = []
        if set(required_families) != set(bundle.get("adapter_families", [])):
            issues.append(
                LayoutIssue(
                    "bundle_validation_family_mismatch",
                    f"{bundle_id} minimum_validation.required_adapter_families must match adapter_families.",
                )
            )
        coverage = minimum_validation.get("heldout_validation_coverage")
        if not isinstance(coverage, list) or not coverage:
            issues.append(
                LayoutIssue(
                    "bundle_missing_heldout_validation_coverage",
                    f"{bundle_id} must declare heldout_validation_coverage.",
                )
            )
            coverage = []
        covered_families = set()
        for index, item in enumerate(coverage):
            if not isinstance(item, dict):
                issues.append(LayoutIssue("bundle_invalid_heldout_coverage", f"{bundle_id} coverage[{index}] must be an object."))
                continue
            family_id = item.get("adapter_family")
            source = item.get("source")
            coverage_type = item.get("coverage_type")
            if family_id not in adapter_families:
                issues.append(LayoutIssue("bundle_unknown_coverage_family", f"{bundle_id} coverage references unknown family {family_id}."))
                continue
            if not isinstance(source, str) or not source.strip():
                issues.append(LayoutIssue("bundle_coverage_missing_source", f"{bundle_id} coverage for {family_id} must declare source."))
            if coverage_type not in {"hf_dataset_split", "repo_heldout_fixture", "external_reporting_artifact"}:
                issues.append(
                    LayoutIssue(
                        "bundle_coverage_invalid_type",
                        f"{bundle_id} coverage for {family_id} has invalid coverage_type={coverage_type}.",
                    )
                )
            covered_families.add(family_id)
        missing_coverage = set(bundle.get("adapter_families", [])) - covered_families
        if missing_coverage:
            issues.append(
                LayoutIssue(
                    "bundle_missing_family_heldout_coverage",
                    f"{bundle_id} lacks held-out validation coverage for {sorted(missing_coverage)}.",
                )
            )
        for family_id in bundle.get("adapter_families", []):
            if family_id not in adapter_families:
                issues.append(LayoutIssue("unknown_bundle_adapter_family", f"{bundle_id} references unknown adapter family {family_id}"))
            elif family_id != "governance_compliance" and not _family_has_heldout_coverage(adapter_families[family_id]):
                issues.append(
                    LayoutIssue(
                        "adapter_family_missing_heldout_split",
                        f"{bundle_id} references {family_id}, but that adapter family declares no heldout_validation or external_reporting split.",
                    )
                )

    for alias, target in BUNDLE_ALIASES.items():
        try:
            canonical = canonicalize_bundle_id(alias)
        except KeyError:
            issues.append(LayoutIssue("unknown_bundle_alias", f"Bundle alias {alias} does not resolve."))
            continue
        if canonical != target or canonical not in BUNDLE_IDS:
            issues.append(
                LayoutIssue(
                    "invalid_bundle_alias_target",
                    f"Bundle alias {alias} resolves to {canonical}; expected target {target} in {BUNDLE_IDS}",
                )
            )

    canonical_report = validate_canonical_ids()
    for issue in canonical_report["issues"]:
        issues.append(LayoutIssue("canonical_id_drift", f"{issue['code']}: {issue['message']}"))

    return {
        "valid": not issues,
        "adapter_family_certification_contract": ADAPTER_FAMILY_CERTIFICATION_CONTRACT,
        "adapter_families": list(adapter_families),
        "bundles": list(bundles),
        "bundle_aliases": dict(sorted(BUNDLE_ALIASES.items())),
        "issues": [issue.__dict__ for issue in issues],
    }
