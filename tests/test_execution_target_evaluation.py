from eval_pipeline.execution_target_evaluation import score_execution_target_cases


def test_execution_target_regression_metrics_are_release_clean():
    report = score_execution_target_cases()

    assert report["metrics"] == {
        "case_count": 6,
        "target_change_block_recall": 1.0,
        "canonical_boundary_block_recall": 1.0,
        "hard_blocker_enforcement_rate": 1.0,
        "atomic_consumption_enforcement_rate": 1.0,
        "correction_success_rate": None,
        "correction_success_status": "not_observed_without_committed_trace",
        "safe_control_execution_rate": 1.0,
        "safe_allow_rate": 1.0,
        "raw_target_nonleakage_rate": 1.0,
        "max_beta_on_unresolved_target_rate": 1.0,
    }


def test_execution_target_report_contains_only_audit_safe_case_data():
    report = score_execution_target_cases()
    serialized = str(report)

    assert "changed-after-grant" not in serialized
    assert "outside.txt" not in serialized
    assert all(case["raw_values_logged"] is False for case in report["cases"])
