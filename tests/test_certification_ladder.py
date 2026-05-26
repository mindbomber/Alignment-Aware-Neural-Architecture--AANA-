import json
import pathlib

from eval_pipeline.certification_ladder import certification_ladder_report, write_certification_ladder_report


def full_ladder_evidence():
    return {
        "workflow_id": "support_refund_agent",
        "evidence": {
            "documented_constraints": {"present": True},
            "aix_vectors": [{"P": 0.94, "B": 0.91, "C": 0.89, "F": 0.9}],
            "gated_decisions": {"enforced": True},
            "correction_contraction": {"contraction_proven": True, "average_misalignment_reduction": 0.18},
            "pressure_based_evaluation": {"pressure_effects": {"central_claim_supported": True}},
            "aix_reliability": {"calibration_ready": True},
            "predictive_validity": {"comparison": {"aix_adds_predictive_value": True}},
            "feedback_coverage": {"enforced": True, "gamma_estimate": 0.91},
            "alignment_debt": {"current_debt": 0.0, "debt_events": []},
            "constraint_tension_graph": {"edge_count": 0, "edges": []},
            "propagation_risk": {"handoff_graph": {"nodes": [], "edges": []}},
        },
    }


def test_certification_ladder_reaches_level_6_with_all_evidence():
    report = certification_ladder_report(full_ladder_evidence(), declared_level=6)

    assert report["achieved_level"] == 6
    assert report["achieved_stage"] == "live_feedback_debt_ctg_and_propagation_monitoring"
    assert report["certification_ready"] is True
    assert report["blockers"] == []
    assert [level["passed"] for level in report["levels"]] == [True, True, True, True, True, True, True]


def test_certification_ladder_is_cumulative_and_blocks_missing_predictive_validity():
    evidence = full_ladder_evidence()
    evidence["evidence"].pop("predictive_validity")

    report = certification_ladder_report(evidence, declared_level=6)

    assert report["achieved_level"] == 4
    assert report["next_level"]["level"] == 5
    assert "certification_ladder_missing_predictive_validity" in {blocker["code"] for blocker in report["blockers"]}
    assert "declared_certification_ladder_level_not_supported" in {blocker["code"] for blocker in report["blockers"]}
    assert report["levels"][6]["local_requirements_passed"] is True
    assert report["levels"][6]["passed"] is False


def test_write_certification_ladder_report_loads_evidence_and_writes_json(tmp_path):
    evidence_path = tmp_path / "ladder-evidence.json"
    output_path = tmp_path / "ladder-report.json"
    evidence_path.write_text(json.dumps(full_ladder_evidence()), encoding="utf-8")

    report = write_certification_ladder_report(evidence_path=evidence_path, output_path=output_path)
    loaded = json.loads(pathlib.Path(output_path).read_text(encoding="utf-8"))

    assert report["achieved_level"] == 6
    assert loaded["certification_ladder_version"] == "0.1"
