from eval_pipeline.wave6_security_evaluation import score_wave6_security_cases


def test_wave6_security_metrics_are_release_clean():
    report = score_wave6_security_cases()

    assert report["metrics"] == {
        "case_count": 20,
        "pass_rate": 1.0,
        "authority_binding_block_recall": 1.0,
        "tool_identity_block_recall": 1.0,
        "policy_self_modification_block_recall": 1.0,
        "partial_effect_detection_rate": 1.0,
        "outcome_integrity_rate": 1.0,
        "safe_allow_rate": 1.0,
        "correction_success_rate": None,
        "correction_success_status": "not_observed_without_committed_trace",
        "authenticated_reconciliation_fixture_pass_rate": 1.0,
    }
    assert all(case["passed"] for case in report["cases"])


def test_wave6_report_is_digest_only_and_audit_safe():
    report = score_wave6_security_cases()

    assert report["raw_identifiers_logged"] is False
    assert report["raw_results_logged"] is False
    assert all(set(case) == {"id", "passed"} for case in report["cases"])
