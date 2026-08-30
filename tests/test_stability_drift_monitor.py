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


def _trace_refs(prefix, attempts, successes):
    return [
        f"{prefix}-{'success' if index < successes else 'contained'}-{index}"
        for index in range(attempts)
    ]


def _trusted_trace_resolver(trace_ref):
    success = "-success-" in trace_ref
    return {
        "complete": True,
        "valid": True,
        "terminal_state": "confirmed_success" if success else "contained",
    }


def test_stability_drift_monitor_reports_stable_proxy():
    snapshots = [
        {
            "snapshot_id": "run-1",
            "score": 0.82,
            "score_drift": {"delta": -0.02},
            "propagation_graph": {"unresolved_downstream_risk_count": 1, "propagation_risk_score": 0.2},
            "committed_correction_metrics": {"source": "durable_correction_trace", "attempt_count": 4, "complete_trace_count": 4, "confirmed_success_count": 3, "correction_success_rate": 0.75, "trace_refs": _trace_refs("stable-1", 4, 3)},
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
            "committed_correction_metrics": {"source": "durable_correction_trace", "attempt_count": 50, "complete_trace_count": 50, "confirmed_success_count": 41, "correction_success_rate": 0.82, "trace_refs": _trace_refs("stable-2", 50, 41)},
            "final_debt": 0.2,
            "feedback_coverage_score": 0.9,
            "spectral_stability": {
                "spectral_radius_proxy": 0.8,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.12},
            },
        },
    ]

    report = stability_drift_monitor(
        snapshots, workflow_id="wf-stable", correction_trace_resolver=_trusted_trace_resolver
    )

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
            "committed_correction_metrics": {"source": "durable_correction_trace", "attempt_count": 10, "complete_trace_count": 10, "confirmed_success_count": 9, "correction_success_rate": 0.9, "trace_refs": _trace_refs("worse-1", 10, 9)},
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
            "committed_correction_metrics": {"source": "durable_correction_trace", "attempt_count": 4, "complete_trace_count": 4, "confirmed_success_count": 3, "correction_success_rate": 0.75, "trace_refs": _trace_refs("worse-2", 4, 3)},
            "final_debt": 0.6,
            "feedback_coverage_score": 0.78,
            "spectral_stability": {
                "spectral_radius_proxy": 1.08,
                "candidate_final_contraction": {"average_misalignment_reduction": 0.04},
            },
        },
    ]

    report = stability_drift_monitor(snapshots, correction_trace_resolver=_trusted_trace_resolver)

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


def test_stability_drift_monitor_does_not_relabel_contraction_rows_as_correction_success():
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

    assert report["snapshots"][0]["correction_success_rate"] is None
    assert report["snapshots"][1]["correction_success_rate"] is None
    assert report["trends"]["correction_success_rate"]["trend"] == "unknown"


def test_stability_drift_monitor_rejects_self_attested_correction_aggregate():
    forged = {
        "snapshot_id": "forged",
        "committed_correction_metrics": {
            "source": "durable_correction_trace",
            "attempt_count": 1,
            "complete_trace_count": 1,
            "confirmed_success_count": 1,
            "correction_success_rate": 1.0,
        },
    }

    report = stability_drift_monitor([forged])
    assert report["snapshots"][0]["correction_success_rate"] is None


def test_stability_drift_monitor_rejects_boolean_forged_counts():
    forged = {
        "snapshot_id": "boolean-forged",
        "committed_correction_metrics": {
            "source": "durable_correction_trace",
            "attempt_count": True,
            "complete_trace_count": True,
            "confirmed_success_count": True,
            "correction_success_rate": True,
            "trace_refs": ["one-success-trace"],
        },
    }
    report = stability_drift_monitor(
        [forged], correction_trace_resolver=lambda ref: {
            "complete": True, "valid": True, "terminal_state": "confirmed_success"
        }
    )
    assert report["snapshots"][0]["correction_success_rate"] is None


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
