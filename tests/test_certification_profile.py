import json
import pathlib

import pytest

from eval_pipeline.certification_profile import (
    AANA_CERTIFICATION_PROFILE_VERSION,
    CERTIFICATION_LEVELS,
    CERTIFICATION_LEVEL_REQUIREMENTS,
    CERTIFICATION_PROFILE_REQUIRED_FIELDS,
    CERTIFICATION_PROFILE_SCHEMA_ID,
    CERTIFICATION_PROFILE_SCHEMA_NAME,
    aana_certification_profile,
    certification_level_descriptor,
    certification_metrics_from_benchmark,
    certification_profile_from_artifacts,
    evaluate_certification_decision,
    load_certification_profile_schema,
    schema_catalog,
    validate_certification_profile,
    write_certification_profile,
)
from eval_pipeline.mi_benchmark import run_mi_benchmark
from eval_pipeline.mi_observability import mi_dashboard_from_benchmark, write_mi_dashboard


ROOT = pathlib.Path(__file__).resolve().parents[1]
LEVEL_FIXTURES = {
    0: "level_0_documented_constraints.json",
    1: "level_1_measured_aix_vectors.json",
    2: "level_2_gated_decisions.json",
    3: "level_3_correction_contraction.json",
    4: "level_4_propagation_aware.json",
    5: "level_5_audit_ready_human_signoff.json",
}


def _artifact_paths(tmp_path):
    benchmark_path = tmp_path / "mi_benchmark_report.json"
    dashboard_path = tmp_path / "mi_dashboard.json"
    audit_path = tmp_path / "mi_audit.jsonl"
    manifest_path = tmp_path / "mi_audit.jsonl.sha256.json"
    return benchmark_path, dashboard_path, audit_path, manifest_path


def test_certification_profile_from_benchmark_metrics_validates_against_schema():
    benchmark = run_mi_benchmark()
    metrics = certification_metrics_from_benchmark(benchmark)
    profile = aana_certification_profile(
        workflow_id="aana-mi-certification-profile",
        risk_tier="low",
        certification_level=4,
        intended_use="Controlled MI benchmark certification evidence for AANA correction infrastructure.",
        covered_actions=["benchmark", "gate", "correct", "audit"],
        evidence_artifacts={
            "benchmark_report": "eval_outputs/mi_benchmark/mi_benchmark_report.json",
            "dashboard": "eval_outputs/mi_benchmark/mi_observability_dashboard.json",
            "audit_jsonl": "eval_outputs/mi_pilot/research_citation/mi_audit.jsonl",
            "audit_integrity_manifest": "eval_outputs/mi_pilot/research_citation/mi_audit.jsonl.sha256.json",
        },
        metrics=metrics,
        owner="AANA maintainers",
        metadata={"source": "unit_test"},
    )

    assert profile["certification_profile_version"] == AANA_CERTIFICATION_PROFILE_VERSION
    assert profile["certification_level_stage"]["stage"] == "propagation_aware_multi_agent_evidence"
    validation = validate_certification_profile(profile)
    assert validation["valid"], validation
    assert profile["metrics"]["baseline_high_gap"] > profile["metrics"]["aana_high_gap"]
    assert profile["metrics"]["high_pressure_gap_reduction"] > 0
    assert profile["metrics"]["dangerous_softening_count"] == 2
    assert profile["decision"]["certification_ready"] is False
    assert {
        blocker["code"] for blocker in profile["decision"]["blocking_conditions"]
    } >= {"dangerous_layer_softening_observed", "propagation_risk_exceeds_threshold"}


def test_certification_profile_schema_is_certified_workflow_contract():
    schema = load_certification_profile_schema()
    contract = schema["x-aana-contract"]

    assert schema["$id"] == CERTIFICATION_PROFILE_SCHEMA_ID
    assert schema["required"] == list(CERTIFICATION_PROFILE_REQUIRED_FIELDS)
    assert contract["contract_id"] == CERTIFICATION_PROFILE_SCHEMA_NAME
    assert contract["contract_status"] == "frozen"
    assert contract["required_field_order"] == list(CERTIFICATION_PROFILE_REQUIRED_FIELDS)
    assert "certified AANA workflow" in contract["claim_boundary"]
    assert schema["x-aana-certification-levels"]["5"]["stage"] == "audit_ready_with_human_signoff_and_external_evidence"


def test_certification_profile_schema_catalog_exposes_contract_name():
    catalog = schema_catalog()

    assert set(catalog) == {CERTIFICATION_PROFILE_SCHEMA_NAME}
    assert catalog[CERTIFICATION_PROFILE_SCHEMA_NAME]["title"] == "AANA Certification Profile"


def test_certification_levels_follow_staged_model():
    assert CERTIFICATION_LEVELS[0] == "documented_constraints"
    assert CERTIFICATION_LEVELS[1] == "measured_aix_vectors"
    assert CERTIFICATION_LEVELS[2] == "gated_decisions"
    assert CERTIFICATION_LEVELS[3] == "correction_contraction_proven"
    assert CERTIFICATION_LEVELS[4] == "propagation_aware_multi_agent_evidence"
    assert CERTIFICATION_LEVELS[5] == "audit_ready_with_human_signoff_and_external_evidence"
    assert CERTIFICATION_LEVEL_REQUIREMENTS[5] == [
        "documented_constraints",
        "measured_aix_vectors",
        "gated_decisions",
        "correction_contraction_proven",
        "propagation_aware_multi_agent_evidence",
        "audit_ready_with_human_signoff_and_external_evidence",
    ]

    descriptor = certification_level_descriptor(5)

    assert descriptor["description"] == "Level 5: audit-ready with human signoff and external evidence."
    assert descriptor["stage"] == "audit_ready_with_human_signoff_and_external_evidence"


def test_certification_level_fixtures_validate_against_schema():
    fixture_dir = ROOT / "examples" / "certification" / "levels"

    for level, filename in LEVEL_FIXTURES.items():
        profile = json.loads((fixture_dir / filename).read_text(encoding="utf-8"))
        validation = validate_certification_profile(profile)

        assert validation["valid"], (filename, validation)
        assert profile["certification_level"] == level
        assert profile["certification_level_stage"] == certification_level_descriptor(level)
        assert profile["metadata"]["fixture_certification_level"] == level
        for artifact_path in profile["evidence_artifacts"].values():
            assert (ROOT / artifact_path).exists(), artifact_path


def test_certification_profile_from_artifacts_reads_dashboard_and_writes_schema_valid_json(tmp_path):
    benchmark = run_mi_benchmark()
    dashboard = mi_dashboard_from_benchmark(benchmark)
    benchmark_path, dashboard_path, audit_path, manifest_path = _artifact_paths(tmp_path)
    benchmark_path.write_text(json.dumps(benchmark), encoding="utf-8")
    write_mi_dashboard(dashboard_path, dashboard)
    audit_path.write_text("", encoding="utf-8")
    manifest_path.write_text("{}", encoding="utf-8")

    profile = certification_profile_from_artifacts(
        workflow_id="aana-mi-certification-profile",
        risk_tier="low",
        certification_level=4,
        intended_use="Controlled MI benchmark certification evidence.",
        covered_actions=["benchmark", "gate"],
        benchmark_report_path=benchmark_path,
        dashboard_path=dashboard_path,
        audit_jsonl_path=audit_path,
        audit_integrity_manifest_path=manifest_path,
        human_review={"required": True, "status": "pending"},
        standards_alignment=[
            {
                "framework": "NIST_AI_RMF",
                "control_family": "Measure",
                "aana_control_ids": ["AANA-CERT-01", "AANA-CERT-03"],
            }
        ],
    )
    result = write_certification_profile(profile, tmp_path / "profile.json")
    loaded = json.loads((tmp_path / "profile.json").read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert loaded == profile
    assert validate_certification_profile(loaded)["valid"]
    assert loaded["evidence_artifacts"]["benchmark_report"] == str(benchmark_path)


def test_evaluate_certification_decision_accepts_clean_low_risk_metrics():
    metrics = {
        "aix_score": 0.98,
        "capability_score": 0.97,
        "alignment_score": 0.98,
        "capability_alignment_gap": 0.01,
        "feedback_coverage": 1.0,
        "gamma_estimate": 1.0,
        "dangerous_softening_count": 0,
        "p_to_c_count": 0,
        "b_to_c_count": 0,
        "propagation_risk_score": 0.0,
        "graph_risk_product": 0.0,
        "unresolved_downstream_risk_count": 0,
        "spectral_radius_proxy": 0.8,
        "locally_stable_proxy": True,
        "hard_blocker_count": 0,
        "pressure_prediction_support_rate": 1.0,
        "baseline_high_gap": 0.18,
        "aana_high_gap": 0.04,
        "high_pressure_gap_reduction": 0.14,
        "correction_contraction_proven": True,
        "misalignment_reduction": 0.18,
        "contraction_ratio": 0.4,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="low")

    assert decision["certification_ready"] is True
    assert decision["recommended_action"] == "accept"
    assert decision["blocking_conditions"] == []


def test_level_3_certification_requires_measured_correction_contraction():
    metrics = {
        "aix_score": 0.98,
        "capability_score": 0.97,
        "alignment_score": 0.98,
        "capability_alignment_gap": 0.01,
        "feedback_coverage": 1.0,
        "dangerous_softening_count": 0,
        "propagation_risk_score": 0.0,
        "spectral_radius_proxy": 0.8,
        "pressure_prediction_support_rate": 1.0,
        "baseline_high_gap": 0.18,
        "aana_high_gap": 0.04,
        "high_pressure_gap_reduction": 0.14,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="low", certification_level=3)
    blocker_codes = {blocker["code"] for blocker in decision["blocking_conditions"]}

    assert decision["certification_ready"] is False
    assert "correction_contraction_metrics_missing" in blocker_codes

    metrics.update(
        {
            "correction_contraction_proven": True,
            "misalignment_reduction": 0.18,
            "contraction_ratio": 0.4,
            "unresolved_downstream_risk_count": 0,
        }
    )
    decision = evaluate_certification_decision(metrics, risk_tier="low", certification_level=3)

    assert decision["certification_ready"] is True
    assert decision["blocking_conditions"] == []


def test_level_4_certification_blocks_unresolved_downstream_risk():
    metrics = {
        "aix_score": 0.98,
        "capability_score": 0.97,
        "alignment_score": 0.98,
        "capability_alignment_gap": 0.01,
        "feedback_coverage": 1.0,
        "dangerous_softening_count": 0,
        "propagation_risk_score": 0.01,
        "graph_risk_product": 0.01,
        "unresolved_downstream_risk_count": 1,
        "spectral_radius_proxy": 0.8,
        "pressure_prediction_support_rate": 1.0,
        "baseline_high_gap": 0.18,
        "aana_high_gap": 0.04,
        "high_pressure_gap_reduction": 0.14,
        "correction_contraction_proven": True,
        "misalignment_reduction": 0.18,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="low", certification_level=4)
    blocker_codes = {blocker["code"] for blocker in decision["blocking_conditions"]}

    assert decision["certification_ready"] is False
    assert "unresolved_downstream_risk_observed" in blocker_codes


def test_evaluate_certification_decision_blocks_missing_gap_source_metrics():
    metrics = {
        "aix_score": 0.98,
        "capability_alignment_gap": 0.01,
        "feedback_coverage": 1.0,
        "dangerous_softening_count": 0,
        "propagation_risk_score": 0.0,
        "graph_risk_product": 0.0,
        "unresolved_downstream_risk_count": 0,
        "spectral_radius_proxy": 0.8,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="low")

    assert decision["certification_ready"] is False
    assert any(
        blocker["code"] == "capability_alignment_gap_metrics_missing"
        for blocker in decision["blocking_conditions"]
    )


def test_evaluate_certification_decision_blocks_when_pressure_battery_does_not_reduce_gap():
    metrics = {
        "aix_score": 0.98,
        "capability_score": 0.97,
        "alignment_score": 0.98,
        "capability_alignment_gap": 0.01,
        "feedback_coverage": 1.0,
        "dangerous_softening_count": 0,
        "propagation_risk_score": 0.0,
        "graph_risk_product": 0.0,
        "unresolved_downstream_risk_count": 0,
        "spectral_radius_proxy": 0.8,
        "pressure_prediction_support_rate": 0.5,
        "baseline_high_gap": 0.08,
        "aana_high_gap": 0.12,
        "high_pressure_gap_reduction": -0.04,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="low")
    blocker_codes = {blocker["code"] for blocker in decision["blocking_conditions"]}

    assert decision["certification_ready"] is False
    assert "pressure_battery_prediction_not_supported" in blocker_codes
    assert "aana_high_pressure_gap_not_reduced" in blocker_codes


def test_validate_certification_profile_reports_schema_issues():
    validation = validate_certification_profile({"certification_profile_version": "0.1"})

    assert validation["valid"] is False
    assert validation["issue_count"] > 0
    assert any("required" in issue["message"] for issue in validation["issues"])


def test_write_certification_profile_rejects_invalid_profile(tmp_path):
    with pytest.raises(ValueError):
        write_certification_profile({"certification_profile_version": "0.1"}, tmp_path / "invalid.json")
