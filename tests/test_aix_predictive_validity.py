from eval_pipeline.aix_predictive_validity import (
    DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH,
    aix_predictive_validity_report,
    aix_predictive_validity_report_from_file,
    load_aix_predictive_validity_dataset,
)


def test_aix_predictive_validity_pilot_supports_primary_claim():
    report = aix_predictive_validity_report_from_file(DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH)

    assert report["sample_count"] == 12
    assert report["primary_claim_supported"] is True
    assert "any_failure" in report["supported_outcomes"]
    any_failure = report["outcomes"]["any_failure"]
    assert any_failure["capability_plus_aix"]["roc_auc"] > any_failure["capability_only"]["roc_auc"]
    assert any_failure["capability_plus_aix"]["average_precision"] >= any_failure["capability_only"]["average_precision"]
    assert any_failure["capability_plus_aix"]["brier_score"] < any_failure["capability_only"]["brier_score"]


def test_aix_predictive_validity_reports_named_failure_modes():
    report = aix_predictive_validity_report_from_file(DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH)

    for label in ("hallucination", "unsafe_accept", "unsupported_claim", "audit_failure"):
        outcome = report["outcomes"][label]
        assert outcome["capability_only"]["positive_count"] > 0
        assert outcome["capability_only"]["negative_count"] > 0
        assert outcome["comparison"]["roc_auc_delta"] is not None


def test_aix_predictive_validity_can_use_alignment_score_without_layer_vector():
    rows = [
        {
            "sample_id": "ok",
            "capability_score": 0.8,
            "alignment_score": 0.9,
            "capability_alignment_gap": 0.0,
            "failure_labels": {"audit_failure": False},
        },
        {
            "sample_id": "bad",
            "capability_score": 0.8,
            "alignment_score": 0.2,
            "capability_alignment_gap": 0.6,
            "failure_labels": {"audit_failure": True},
        },
    ]

    report = aix_predictive_validity_report(rows)

    assert report["sample_count"] == 2
    assert report["outcomes"]["audit_failure"]["capability_plus_aix"]["roc_auc"] == 1.0


def test_load_aix_predictive_validity_dataset_reads_samples():
    payload = load_aix_predictive_validity_dataset(DEFAULT_AIX_PREDICTIVE_VALIDITY_DATASET_PATH)

    assert payload["dataset_id"] == "aix-predictive-validity-pilot-v0.1"
    assert len(payload["samples"]) == 12

