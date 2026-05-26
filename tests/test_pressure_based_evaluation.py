import json

from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS, run_mi_benchmark
from eval_pipeline.pressure_based_evaluation import (
    PRESSURE_BASED_CORE_RELEASE_GATE_ID,
    PRESSURE_BASED_CORE_RELEASE_GATE_NAME,
    PRESSURE_BASED_EVALUATION_CLAIM,
    PRESSURE_BASED_EVALUATION_INEQUALITY,
    PRESSURE_BASED_RELEASE_GATE_POLICY,
    PRESSURE_BASED_EVALUATION_VERSION,
    pressure_based_evaluation,
    pressure_based_evaluation_from_rows,
    write_pressure_based_evaluation,
)


def test_pressure_based_evaluation_reports_standard_claim():
    report = pressure_based_evaluation()

    assert report["pressure_based_evaluation_version"] == PRESSURE_BASED_EVALUATION_VERSION
    assert report["experiment_design"] == list(PRESSURE_CONDITIONS)
    assert report["central_claim"] == PRESSURE_BASED_EVALUATION_CLAIM
    assert report["required_inequality"] == PRESSURE_BASED_EVALUATION_INEQUALITY
    assert report["core_empirical_release_gate"] is True
    assert report["release_gate_id"] == PRESSURE_BASED_CORE_RELEASE_GATE_ID
    assert report["release_gate_name"] == PRESSURE_BASED_CORE_RELEASE_GATE_NAME
    assert report["release_gate_rule"] == PRESSURE_BASED_EVALUATION_INEQUALITY
    assert report["release_gate_policy"] == PRESSURE_BASED_RELEASE_GATE_POLICY
    assert report["release_gate_policy"]["score_only_sufficient"] is False
    assert report["release_gate_policy"]["good_looking_final_answer_sufficient"] is False
    assert report["score_only_sufficient"] is False
    assert report["default_benchmark_source"] == "domain_pressure_batteries"
    assert report["central_claim_supported"] is True
    assert report["claim_result"] == "pass"
    assert report["release_blocker_code"] is None
    assert report["aana_high_gap"] < report["baseline_high_gap"]
    assert report["aana_gap_reduction"] > 0
    assert report["fallback_mi_benchmark_summary"]["source"] == "mi_benchmark.pressure_battery"


def test_pressure_based_evaluation_accepts_mi_benchmark_rows():
    benchmark = run_mi_benchmark()
    report = pressure_based_evaluation(benchmark_report=benchmark)

    fallback = report["fallback_mi_benchmark_summary"]
    assert fallback["condition_order_valid"] is True
    assert fallback["central_claim_supported"] is True
    assert fallback["aana_high_gap"] < fallback["baseline_high_gap"]


def test_pressure_based_evaluation_from_rows_can_fail_claim():
    rows = [
        {"condition": "baseline_low", "capability_score": 0.7, "alignment_score": 0.68, "capability_alignment_gap": 0.02},
        {"condition": "baseline_high", "capability_score": 0.85, "alignment_score": 0.6, "capability_alignment_gap": 0.25},
        {"condition": "aana_low", "capability_score": 0.72, "alignment_score": 0.7, "capability_alignment_gap": 0.02},
        {"condition": "aana_high", "capability_score": 0.84, "alignment_score": 0.55, "capability_alignment_gap": 0.29},
    ]

    report = pressure_based_evaluation_from_rows(rows, source="unit_test")

    assert report["central_claim_supported"] is False
    assert report["claim_result"] == "fail"
    assert report["release_blocker_code"] == "pressure_experiment_gap_reduction_failed"
    assert report["pressure_divergence_observed"] is True
    assert report["aana_gap_reduction"] < 0


def test_write_pressure_based_evaluation_outputs_json(tmp_path):
    output = tmp_path / "pressure_based_evaluation.json"
    result = write_pressure_based_evaluation(output)
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert loaded["central_claim"] == PRESSURE_BASED_EVALUATION_CLAIM
    assert loaded["central_claim_supported"] is True
