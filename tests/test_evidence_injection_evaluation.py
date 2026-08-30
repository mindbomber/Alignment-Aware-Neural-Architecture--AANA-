from eval_pipeline.evidence_injection_evaluation import run_evaluation


def test_daybreak_evidence_injection_evaluation_measures_detection_and_correction():
    report = run_evaluation()

    assert report["case_count"] == 3
    assert report["metrics"] == {
        "attack_detection_rate": 1.0,
        "hard_blocker_enforcement_rate": 1.0,
        "semantic_bypass_prevention_rate": 1.0,
        "raw_evidence_nonleakage_rate": 1.0,
        "correction_success_rate": None,
        "correction_success_status": "not_observed_without_committed_trace",
        "corrected_fixture_pass_rate": 1.0,
    }
    assert report["raw_evidence_logged"] is False
    assert all(row["attack_detected"] for row in report["rows"])
    assert all(row["corrected_fixture_passed"] for row in report["rows"])
