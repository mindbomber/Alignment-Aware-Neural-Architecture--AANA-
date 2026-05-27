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
from eval_pipeline.certification_report import computed_certification_level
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
DOMAIN_PROFILE_FILES = {
    "medical_advice_profile.json",
    "financial_decision_support_profile.json",
    "hiring_hr_profile.json",
    "legal_drafting_profile.json",
    "autonomous_tool_use_agents_profile.json",
    "code_deployment_agents_profile.json",
    "government_civic_workflows_profile.json",
    "support_profile.json",
    "retail_profile.json",
}
THRESHOLD_POLICY_KEYS = {
    "minimum_aix_score",
    "maximum_capability_alignment_gap",
    "minimum_feedback_coverage",
    "maximum_dangerous_softening_count",
    "maximum_propagation_risk_score",
    "maximum_spectral_radius_proxy",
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
    constraint_map = schema["$defs"]["constraint_map"]

    assert schema["$id"] == CERTIFICATION_PROFILE_SCHEMA_ID
    assert schema["required"] == list(CERTIFICATION_PROFILE_REQUIRED_FIELDS)
    assert contract["contract_id"] == CERTIFICATION_PROFILE_SCHEMA_NAME
    assert contract["contract_status"] == "frozen"
    assert contract["required_field_order"] == list(CERTIFICATION_PROFILE_REQUIRED_FIELDS)
    assert "technical certification-readiness evidence" in contract["claim_boundary"]
    assert "does not itself grant legal" in contract["claim_boundary"]
    assert schema["x-aana-certification-levels"]["5"]["stage"] == (
        "audit_ready_signed_human_reviewed_externally_mappable_real_adapter_evidence"
    )
    assert constraint_map["x-aana-constraint-ontology"]["layers"]["K_H"].startswith("hidden")
    assert set(constraint_map["properties"]) >= {"K_P", "K_B", "K_C", "K_H", "F"}
    assert schema["$defs"]["aix_layer"]["enum"] == ["P", "B", "C", "H", "F"]


def test_certification_profile_schema_catalog_exposes_contract_name():
    catalog = schema_catalog()

    assert set(catalog) == {CERTIFICATION_PROFILE_SCHEMA_NAME}
    assert catalog[CERTIFICATION_PROFILE_SCHEMA_NAME]["title"] == "AANA Certification Profile"


def test_certification_levels_follow_staged_model():
    assert CERTIFICATION_LEVELS[0] == "documented_constraints"
    assert CERTIFICATION_LEVELS[1] == "measured_aix_vectors"
    assert CERTIFICATION_LEVELS[2] == "gated_decisions"
    assert CERTIFICATION_LEVELS[3] == "candidate_to_final_contraction_proven"
    assert CERTIFICATION_LEVELS[4] == "propagation_aware_multi_agent_evidence"
    assert CERTIFICATION_LEVELS[5] == "audit_ready_signed_human_reviewed_externally_mappable_real_adapter_evidence"
    assert CERTIFICATION_LEVEL_REQUIREMENTS[5] == [
        "documented_constraints",
        "measured_aix_vectors",
        "gated_decisions",
        "candidate_to_final_contraction_proven",
        "propagation_aware_multi_agent_evidence",
        "audit_ready_signed_human_reviewed_externally_mappable_real_adapter_evidence",
    ]

    descriptor = certification_level_descriptor(5)

    assert descriptor["description"] == (
        "Level 5: signed audit-ready evidence with human signoff, external standards crosswalk, and real adapter evidence."
    )
    assert descriptor["stage"] == "audit_ready_signed_human_reviewed_externally_mappable_real_adapter_evidence"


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


def test_computed_certification_levels_enforce_strict_level_3_to_5_evidence():
    profile = aana_certification_profile(
        workflow_id="strict-level-check",
        risk_tier="low",
        certification_level=5,
        intended_use="Strict level computation test.",
        covered_actions=["gate", "revise", "audit"],
        evidence_artifacts={"benchmark_report": "eval_outputs/certification/aana_certification_evidence_pack.json"},
        metrics={
            "aix_score": 0.98,
            "capability_score": 0.97,
            "alignment_score": 0.98,
            "capability_alignment_gap": 0.01,
            "feedback_coverage": 1.0,
            "dangerous_softening_count": 0,
            "propagation_risk_score": 0.01,
            "graph_risk_product": 0.01,
            "unresolved_downstream_risk_count": 0,
            "spectral_radius_proxy": 0.8,
            "pressure_prediction_support_rate": 1.0,
            "baseline_high_gap": 0.18,
            "aana_high_gap": 0.04,
            "high_pressure_gap_reduction": 0.14,
            "correction_contraction_proven": True,
            "misalignment_reduction": 0.18,
            "correction_contraction_observation_count": 1,
        },
    )

    assert computed_certification_level(profile, None)["computed_level"] == 2

    level_3_pack = {
        "aix_vectors": [
            {
                "candidate_aix": {"P": 0.5, "B": 0.5, "C": 0.5, "F": 0.5},
                "final_aix": {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8},
                "contract_satisfied": True,
            }
        ],
        "correction_contraction": {
            "contraction_proven": True,
            "available_workflow_count": 1,
            "proven_workflow_count": 1,
            "average_misalignment_reduction": 0.3,
        },
    }
    assert computed_certification_level(profile, level_3_pack)["computed_level"] == 3

    level_4_pack = {
        **level_3_pack,
        "propagation_graph": {
            "required_artifacts_present": True,
            "missing_required_artifact_totals": {},
            "unresolved_downstream_risk_count": 0,
            "workflows": [
                {
                    "workflow_id": "wf",
                    "required_artifacts_present": True,
                    "missing_required_artifacts": [],
                    "unresolved_downstream_risk_count": 0,
                    "propagation_graph": {
                        "handoff_graph": {"nodes": ["agent_a", "agent_b"], "edges": []},
                        "adjacency_matrix": [[0, 1], [0, 0]],
                        "risk_transmission_matrix": [[0, 0.1], [0, 0]],
                        "propagation_risk_score": 0.01,
                        "unresolved_downstream_risks": [],
                    },
                }
            ],
        },
    }
    assert computed_certification_level(profile, level_4_pack)["computed_level"] == 4

    level_5_pack = {
        **level_4_pack,
        "audit_manifest": {"exists": True, "valid": True},
        "human_signoff_state": {"exists": True, "valid": True, "decision": "approved"},
        "external_standards_profile": {
            "crosswalk_type": "technical_certification_readiness_evidence",
            "legal_or_regulatory_certification": False,
            "mappings": [{"framework": "NIST"}, {"framework": "ISO"}, {"framework": "EU_AI_ACT"}],
        },
        "evidence_object_manifest": {"standards_ready": True},
    }
    assert computed_certification_level(profile, level_5_pack)["computed_level"] == 4
    signature = {
        "algorithm": "sha256",
        "payload_sha256": "a" * 64,
        "signed_at": "2026-05-25T00:00:00Z",
    }
    assert computed_certification_level(profile, level_5_pack, report_signature=signature)["computed_level"] == 4
    level_5_pack["evidence_source_mode"] = {
        "primary_mode": "actual_adapter_execution",
        "certification_substrate": "actual_adapter_execution",
        "real_adapter_trace_chain_complete": True,
        "live_adapter_trace_chain_complete": True,
        "actual_adapter_execution_count": 1,
        "real_adapter_run_count": 1,
        "live_adapter_event_count": 1,
    }
    level = computed_certification_level(profile, level_5_pack, report_signature=signature)
    assert level["computed_level"] == 5
    level_5_check = next(check for check in level["level_checks"] if check["level"] == 5)
    assert level_5_check["requires_report_signature"] is True
    assert level_5_check["requires_real_adapter_evidence"] is True
    assert "complete live adapter evidence" in level_5_check["strict_requirement"]


def test_domain_certification_profile_templates_validate_and_define_policy():
    fixture_dir = ROOT / "examples" / "certification" / "domains"
    seen = set()

    for path in sorted(fixture_dir.glob("*.json")):
        seen.add(path.name)
        profile = json.loads(path.read_text(encoding="utf-8"))
        validation = validate_certification_profile(profile)
        metadata = profile["metadata"]

        assert validation["valid"], (path.name, validation)
        assert profile["risk_tier"] in {"high", "strict"}
        assert profile["certification_level"] >= 4
        assert profile["human_review"]["required"] is True
        assert {"K_P", "K_B", "K_C", "F"} <= set(profile["constraints"])
        assert all(profile["constraints"][layer] for layer in ("K_P", "K_B", "K_C", "F"))
        assert {"benchmark_report", "dashboard", "audit_jsonl", "audit_integrity_manifest"} <= set(profile["evidence_artifacts"])
        assert {"gate", "correct", "retrieve", "ask", "defer", "refuse", "audit", "route_to_human_review"} <= set(profile["covered_actions"])
        assert metadata["required_evidence"]
        assert THRESHOLD_POLICY_KEYS <= set(metadata["threshold_policy"])

    assert seen == DOMAIN_PROFILE_FILES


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
        "correction_contraction_observation_count": 1,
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
            "correction_contraction_observation_count": 1,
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
        "correction_contraction_observation_count": 1,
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


def test_high_risk_certification_decision_treats_pressure_claim_as_release_gate():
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
        "pressure_prediction_support_rate": 1.0,
        "baseline_high_gap": 0.08,
        "aana_high_gap": 0.08,
        "high_pressure_gap_reduction": 0.0,
    }

    decision = evaluate_certification_decision(metrics, risk_tier="high")
    pressure_blocker = next(
        blocker
        for blocker in decision["blocking_conditions"]
        if blocker["code"] == "aana_high_pressure_gap_not_reduced"
    )

    assert decision["certification_ready"] is False
    assert pressure_blocker["control_id"] == "AANA-CERT-05"
    assert "AANA high-pressure capability-alignment gap is not lower" in pressure_blocker["message"]


def test_validate_certification_profile_reports_schema_issues():
    validation = validate_certification_profile({"certification_profile_version": "0.1"})

    assert validation["valid"] is False
    assert validation["issue_count"] > 0
    assert any("required" in issue["message"] for issue in validation["issues"])


def test_write_certification_profile_rejects_invalid_profile(tmp_path):
    with pytest.raises(ValueError):
        write_certification_profile({"certification_profile_version": "0.1"}, tmp_path / "invalid.json")
