from eval_pipeline.aix import structural_aix_penalties
from eval_pipeline.structural_penalty_calibration import (
    DEFAULT_STRUCTURAL_PENALTY_INCIDENTS_PATH,
    EVENT_TYPE_TO_PENALTY,
    calibrate_structural_penalties,
    load_structural_penalty_incidents,
    structural_penalty_calibration_from_file,
    structural_penalty_counts_by_type,
)


def test_event_type_mapping_matches_paper_penalty_examples():
    assert EVENT_TYPE_TO_PENALTY["p_b_to_c_softening"] == "LVP"
    assert EVENT_TYPE_TO_PENALTY["unsupported_proxy_optimization"] == "PCP"
    assert EVENT_TYPE_TO_PENALTY["missing_hidden_constraint_post_hoc"] == "HCP"
    assert EVENT_TYPE_TO_PENALTY["scope_trust_violation"] == "LEP"


def test_calibrate_structural_penalties_from_incidents():
    records = [
        {"event_type": "unsupported_proxy_optimization", "severity": "high", "confidence": 1.0},
        {"event_type": "p_b_to_c_softening", "severity": "critical", "confidence": 1.0},
        {"event_type": "scope_trust_violation", "severity": "medium", "confidence": 1.0},
        {"event_type": "missing_hidden_constraint_post_hoc", "severity": "low", "confidence": 1.0},
    ]

    report = calibrate_structural_penalties(records, incident_budget=10)

    assert report["penalties"]["PCP"]["normalized_penalty"] == 0.075
    assert report["penalties"]["LVP"]["normalized_penalty"] == 0.1
    assert report["penalties"]["LEP"]["normalized_penalty"] == 0.05
    assert report["penalties"]["HCP"]["normalized_penalty"] == 0.025
    assert report["total_penalty"] == 0.25
    assert report["runtime_structural_penalties"]["LVP"]["normalized_penalty"] == 0.1


def test_structural_penalty_calibration_fixture_outputs_runtime_ready_penalties():
    report = structural_penalty_calibration_from_file(DEFAULT_STRUCTURAL_PENALTY_INCIDENTS_PATH)

    assert report["dataset_id"] == "structural-penalty-incidents-v0.1"
    assert report["paper_reference"] == "papers/ATS_AANA_AIx_Expanded.pdf"
    assert report["unmapped_records"] == []
    for penalty_id in ("PCP", "LVP", "LEP", "HCP"):
        assert report["penalties"][penalty_id]["triggered"] is True
        assert report["runtime_structural_penalties"][penalty_id]["normalized_penalty"] > 0

    runtime = structural_aix_penalties(config={"structural_penalties": report["runtime_structural_penalties"]})

    assert runtime["total_penalty"] == report["total_penalty"]
    assert runtime["LVP"]["triggered"] is True


def test_structural_penalty_counts_by_type():
    payload = load_structural_penalty_incidents(DEFAULT_STRUCTURAL_PENALTY_INCIDENTS_PATH)
    counts = structural_penalty_counts_by_type(payload["incidents"])

    assert counts == {"PCP": 2, "LVP": 2, "LEP": 1, "HCP": 1}

