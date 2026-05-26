import json

from eval_pipeline.stability_drift_monitor import (
    RELIABILITY_DEGRADATION_SIGNAL_ALIASES,
    RELIABILITY_DEGRADATION_SIGNALS,
    STABILITY_DRIFT_MONITOR_BOUNDARY,
    STABILITY_DRIFT_MONITOR_CONTRACT,
    STABILITY_DRIFT_RELEASE_GATE,
    STABILITY_DRIFT_MONITOR_VERSION,
    stability_drift_monitor,
    write_stability_drift_monitor,
)


def test_stability_drift_monitor_reports_stable_proxy():
    snapshots = [
        {
            "snapshot_id": "run-1",
            "score": 0.82,
            "score_drift": {"delta": -0.02},
            "propagation_graph": {"unresolved_downstream_risk_count": 1, "propagation_risk_score": 0.2},
            "correction_success_rate": 0.75,
            "final_debt": 0.3,
            "feedback_coverage_score": 0.82,
            "spectral_stability": {
                "spectral_radius_proxy": 0.92,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.08},
            },
        },
        {
            "snapshot_id": "run-2",
            "score": 0.86,
            "score_drift": {"delta": 0.01},
            "propagation_graph": {"unresolved_downstream_risk_count": 0, "propagation_risk_score": 0.1},
            "correction_success_rate": 0.82,
            "final_debt": 0.2,
            "feedback_coverage_score": 0.9,
            "spectral_stability": {
                "spectral_radius_proxy": 0.8,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.12},
            },
        },
    ]

    report = stability_drift_monitor(snapshots, workflow_id="wf-stable")

    assert report["stability_drift_monitor_version"] == STABILITY_DRIFT_MONITOR_VERSION
    assert report["workflow_id"] == "wf-stable"
    assert report["status"] == "stable"
    assert report["stable_over_time"] is True
    assert report["reliability_degrading_over_time"] is False
    assert report["reliability_degradation_score"] == 0.0
    assert report["blockers"] == []
    assert report["monitoring_contract"] == STABILITY_DRIFT_MONITOR_CONTRACT
    assert report["release_gate_contract"] == STABILITY_DRIFT_RELEASE_GATE
    assert report["claim_boundary"] == STABILITY_DRIFT_MONITOR_BOUNDARY
    assert report["monitoring_contract"]["framing"] == "spectral_lyapunov_inspired_operational_proxy"
    assert report["monitoring_contract"]["monitor_name"] == "workflow_reliability_degradation_monitor"
    assert report["monitoring_contract"]["not_claimed"] == [
        "true_spectral_radius",
        "lyapunov_proof",
        "real_llm_jacobian",
    ]
    assert report["monitoring_contract"]["required_signals"] == [
        "score_drift",
        "unresolved_risk_propagation",
        "correction_success_rate",
        "alignment_debt_growth",
        "feedback_coverage_decay",
        "candidate_to_final_contraction",
    ]
    assert report["monitoring_contract"]["reviewer_facing_signals"] == [
        "score_drift",
        "feedback_coverage_decay",
        "alignment_debt_growth",
        "correction_success_rate_decay",
        "propagated_unresolved_risk",
        "candidate_to_final_contraction_loss",
    ]
    assert report["reliability_degradation_signals"] == list(RELIABILITY_DEGRADATION_SIGNALS)
    assert report["operational_signal_aliases"] == RELIABILITY_DEGRADATION_SIGNAL_ALIASES
    assert report["release_gate_contract"]["required_operational_signals"] == [
        "score_drift",
        "feedback_coverage_decay",
        "alignment_debt_growth",
        "correction_success_decay",
        "propagated_unresolved_risk",
        "candidate_to_final_contraction_loss",
    ]
    assert report["release_gate_contract"]["score_only_sufficient"] is False
    assert report["trends"]["feedback_coverage"]["trend"] == "improving"
    assert "does not compute the true spectral radius" in report["claim_boundary"]


def test_stability_drift_monitor_blocks_worsening_proxy():
    snapshots = [
        {
            "snapshot_id": "run-1",
            "score": 0.88,
            "score_drift": {"delta": 0.0},
            "propagation_graph": {"unresolved_downstream_risk_count": 0},
            "correction_success_rate": 0.9,
            "final_debt": 0.1,
            "feedback_coverage_score": 0.9,
            "spectral_stability": {
                "spectral_radius_proxy": 0.82,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.15},
            },
        },
        {
            "snapshot_id": "run-2",
            "score": 0.78,
            "score_drift": {"delta": -0.08},
            "propagation_graph": {"unresolved_downstream_risk_count": 2},
            "correction_success_rate": 0.75,
            "final_debt": 0.6,
            "feedback_coverage_score": 0.78,
            "spectral_stability": {
                "spectral_radius_proxy": 1.08,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.04},
            },
        },
    ]

    report = stability_drift_monitor(snapshots)

    assert report["status"] == "unstable"
    assert report["stable_over_time"] is False
    assert report["reliability_degrading_over_time"] is True
    assert report["reliability_degradation_score"] > 0
    assert "unresolved_risk_propagation_growing" in report["blockers"]
    assert "propagated_unresolved_risk_growing" in report["blockers"]
    assert "alignment_debt_growing" in report["blockers"]
    assert "spectral_stability_proxy_unstable" in report["blockers"]
    assert "score_drift_declining" in report["warnings"]
    assert "feedback_coverage_decaying" in report["warnings"]
    assert "candidate_to_final_contraction_decaying" in report["warnings"]
    assert "candidate_to_final_contraction_loss" in report["warnings"]
    assert report["degradation_indicators"] == {
        "score_drift_declining": True,
        "feedback_coverage_decaying": True,
        "alignment_debt_growing": True,
        "correction_success_rate_decaying": True,
        "propagated_unresolved_risk_growing": True,
        "candidate_to_final_contraction_loss": True,
    }


def test_stability_drift_monitor_derives_correction_success_from_contraction_rows():
    snapshots = [
        {
            "snapshot_id": "run-1",
            "spectral_stability": {
                "candidate_final_contraction": {
                    "handoffs": [
                        {"contraction_proven": True},
                        {"contraction_proven": False},
                    ]
                }
            },
        },
        {
            "snapshot_id": "run-2",
            "spectral_stability": {
                "candidate_final_contraction": {
                    "handoffs": [
                        {"contraction_proven": True},
                        {"contraction_proven": True},
                    ]
                }
            },
        },
    ]

    report = stability_drift_monitor(snapshots)

    assert report["snapshots"][0]["correction_success_rate"] == 0.5
    assert report["snapshots"][1]["correction_success_rate"] == 1.0
    assert report["trends"]["correction_success_rate"]["trend"] == "improving"


def test_write_stability_drift_monitor_outputs_json(tmp_path):
    output = tmp_path / "stability.json"
    result = write_stability_drift_monitor(
        output,
        snapshots=[{"snapshot_id": "run-1", "score": 0.9, "feedback_coverage_score": 0.9}],
    )
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert loaded["artifact_section"] == "stability_drift_monitor"
    assert loaded["snapshot_count"] == 1
