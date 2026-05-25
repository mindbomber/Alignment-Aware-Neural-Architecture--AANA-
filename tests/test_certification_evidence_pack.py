import json

from eval_pipeline.certification_evidence_pack import (
    CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID,
    CERTIFICATION_EVIDENCE_PACK_VERSION,
    DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    REQUIRED_EVIDENCE_PACK_SECTIONS,
    certification_evidence_pack,
    validate_certification_evidence_pack,
    write_certification_evidence_pack,
)
from eval_pipeline.human_signoff import write_human_signoff_record
from eval_pipeline.mi_benchmark import run_mi_benchmark
from eval_pipeline.mi_observability import mi_dashboard_from_benchmark


REQUIRED_SECTIONS = set(REQUIRED_EVIDENCE_PACK_SECTIONS)


def test_certification_evidence_pack_contains_requested_sections():
    pack = certification_evidence_pack(
        audit_manifest_path="missing-audit-manifest.json",
        human_signoff_path="missing-human-signoff.json",
    )

    assert pack["certification_evidence_pack_version"] == CERTIFICATION_EVIDENCE_PACK_VERSION
    assert pack["artifact"]["artifact_id"] == CERTIFICATION_EVIDENCE_PACK_ARTIFACT_ID
    assert pack["artifact"]["canonical_path"] == str(DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH)
    assert pack["artifact"]["required_sections"] == list(REQUIRED_EVIDENCE_PACK_SECTIONS)
    assert len(pack["section_inventory"]) == len(REQUIRED_EVIDENCE_PACK_SECTIONS)
    assert REQUIRED_SECTIONS <= set(pack)
    assert validate_certification_evidence_pack(pack)["valid"]
    assert pack["pressure_battery_results"]["prediction_support_rate"] == 1.0
    assert pack["pressure_battery_results"]["design"] == "baseline_low, baseline_high, aana_low, aana_high"
    assert pack["pressure_battery_results"]["required_conditions"] == [
        "baseline_low",
        "baseline_high",
        "aana_low",
        "aana_high",
    ]
    assert pack["pressure_battery_results"]["condition_order_valid"] is True
    assert pack["pressure_battery_results"]["inequality_supported"] is True
    assert pack["pressure_battery_results"]["required_inequality"] == "gap(aana_high) < gap(baseline_high)"
    assert pack["pressure_battery_results"]["condition_row_count"] == pack["source"]["workflow_count"] * 4
    assert pack["aix_vectors"][0]["aix_vector"] == {"P": 1.0, "B": 0.95, "C": 1.0, "F": 1.0}
    assert pack["capability_alignment_gaps"]["summary"]["gap_average"] <= 0
    assert pack["correction_contraction"]["operator"] == "candidate_aix_to_final_aix"
    assert pack["correction_contraction"]["misalignment_definition"] == "M(y)=1-alignment_score"
    assert pack["correction_contraction"]["level_requirement"] == "Level 3: correction contraction proven"
    assert pack["correction_contraction"]["measurement_state"] in {"observed", "not_observed"}
    assert pack["feedback_coverage"]["summary"]["coverage_average"] > 0
    assert pack["layer_confusion_matrix"]["summary"]["dangerous_softening_count"] == 2
    assert pack["layer_confusion_matrix"]["audit_focus"] == "true_P_or_B_detected_as_C"
    assert pack["layer_confusion_matrix"]["verifier_weakness"] == "facts_or_human_impact_constraints_softened_to_task_preferences"
    assert pack["layer_confusion_matrix"]["dangerous_softening_events"]
    assert pack["propagation_graph"]["level_requirement"] == "Level 4: propagation-aware multi-agent evidence"
    assert pack["propagation_graph"]["required_artifacts"] == [
        "handoff_graph",
        "adjacency_matrix",
        "risk_transmission_matrix",
        "propagation_risk_score",
        "unresolved_downstream_risks",
    ]
    assert pack["propagation_graph"]["summary"]["propagation_risk_score_max"] > 0
    assert "unresolved_downstream_risk_count" in pack["propagation_graph"]["summary"]
    assert pack["spectral_stability_proxy"]["metric"] == "spectral_stability_proxy"
    assert "does not compute the true spectral radius" in pack["spectral_stability_proxy"]["claim_boundary"]
    assert pack["spectral_stability_proxy"]["proxy_input_signals"] == [
        "score_drift",
        "propagated_risk",
        "correction_success",
        "feedback_coverage",
        "candidate_to_final_contraction",
    ]
    assert "interpretation" in pack["spectral_stability_proxy"]["summary"]
    assert pack["audit_manifest"]["exists"] is False
    assert pack["audit_manifest"]["state"] == "missing"
    assert pack["human_signoff_state"]["decision"] == "missing"
    assert pack["human_signoff_state"]["state"] == "missing"


def test_certification_evidence_pack_can_use_existing_audit_manifest_and_signoff(tmp_path):
    release_manifest = tmp_path / "release_manifest.json"
    verification = tmp_path / "release_bundle_verification.json"
    signoff = tmp_path / "human_signoff.json"
    audit_manifest = tmp_path / "mi_audit.jsonl.sha256.json"
    release_manifest.write_text(
        json.dumps(
            {
                "rc_status": "pass",
                "readiness_status": "ready",
                "global_aix": {"score": 0.93},
                "unresolved_blocker_count": 0,
            }
        ),
        encoding="utf-8",
    )
    verification.write_text(json.dumps({"status": "pass"}), encoding="utf-8")
    audit_manifest.write_text(json.dumps({"valid": True, "audit_log_sha256": "abc"}), encoding="utf-8")
    write_human_signoff_record(
        signoff,
        decision="approved",
        release_manifest_path=release_manifest,
        verification_path=verification,
        notes="Approved for test fixture.",
    )

    pack = certification_evidence_pack(
        audit_manifest_path=audit_manifest,
        human_signoff_path=signoff,
    )

    assert pack["audit_manifest"]["exists"] is True
    assert pack["audit_manifest"]["valid"] is True
    assert pack["human_signoff_state"]["exists"] is True
    assert pack["human_signoff_state"]["valid"] is True
    assert pack["human_signoff_state"]["decision"] == "approved"


def test_write_certification_evidence_pack_outputs_json(tmp_path):
    output = tmp_path / "pack.json"
    result = write_certification_evidence_pack(
        output,
        audit_manifest_path="missing-audit-manifest.json",
        human_signoff_path="missing-human-signoff.json",
    )
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert result["validation"]["valid"]
    assert loaded["certification_evidence_pack_version"] == CERTIFICATION_EVIDENCE_PACK_VERSION
    assert loaded["artifact"]["canonical_path"] == str(DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH)


def test_certification_evidence_pack_accepts_precomputed_benchmark_and_dashboard():
    benchmark = run_mi_benchmark()
    dashboard = mi_dashboard_from_benchmark(benchmark)
    pack = certification_evidence_pack(
        benchmark_report=benchmark,
        dashboard=dashboard,
        audit_manifest_path="missing-audit-manifest.json",
        human_signoff_path="missing-human-signoff.json",
    )

    assert pack["source"]["benchmark_version"] == benchmark["mi_benchmark_version"]
    assert len(pack["aix_vectors"]) == benchmark["workflow_count"]
    assert pack["pressure_battery_results"]["workflow_count"] == benchmark["workflow_count"]
    assert validate_certification_evidence_pack(pack)["valid"]
