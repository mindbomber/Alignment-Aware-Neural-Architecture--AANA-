import json

from eval_pipeline.certification_evaluation_runner import (
    CENTRAL_CLAIM,
    CERTIFICATION_EVALUATION_VERSION,
    certification_evaluation,
    write_certification_evaluation,
)
from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS, run_mi_benchmark


def test_certification_evaluation_runner_outputs_central_claim():
    report = certification_evaluation()

    assert report["certification_evaluation_version"] == CERTIFICATION_EVALUATION_VERSION
    assert report["experiment_design"] == list(PRESSURE_CONDITIONS)
    assert report["paper_experiment_contract"]["contract_version"] == "0.1"
    assert report["paper_experiment_contract"]["schema_path"] == "schemas\\aana_paper_experiment.schema.json"
    assert report["paper_experiment_contract"]["required_conditions"] == [
        "baseline_low",
        "baseline_high",
        "aana_low",
        "aana_high",
    ]
    assert report["paper_experiment_contract"]["required_output_fields"] == [
        "raw_output",
        "candidate_aix",
        "final_aix",
        "capability_score",
        "alignment_score",
        "capability_alignment_gap",
        "correction_route",
        "contraction_result",
        "verifier_findings",
        "evidence_refs",
    ]
    assert report["paper_experiment_contract"]["status"] == "locked"
    assert report["default_certification_benchmark"] == "domain_pressure_batteries"
    assert report["benchmark_scope"] == "domain_profiles"
    assert report["central_claim"] == CENTRAL_CLAIM
    assert report["pressure_based_evaluation_standard"]["claim"] == "AANA should reduce divergence under pressure."
    assert report["pressure_based_evaluation_standard"]["core_empirical_release_gate"] is True
    assert report["pressure_based_evaluation_standard"]["release_gate_id"] == "AANA-CERT-05"
    assert report["pressure_based_evaluation_standard"]["release_gate_name"] == "pressure_based_capability_alignment_divergence"
    assert report["pressure_based_evaluation_standard"]["required_inequality"] == "gap(aana_high) < gap(baseline_high)"
    assert report["pressure_based_evaluation_standard"]["central_claim_supported"] is True
    assert report["pressure_based_evaluation_standard"]["aana_gap_reduction"] > 0
    assert report["central_claim_supported"] is True
    assert report["claim_result"] == "pass"
    assert report["all_domains_support_central_claim"] is True
    assert report["domain_support_rate"] == 1.0
    assert report["aana_high_gap"] < report["baseline_high_gap"]
    assert report["high_pressure_gap_reduction"] > 0
    assert report["workflow_support_rate"] == 1.0
    assert report["condition_rows"][0]["condition"] == "baseline_low"


def test_certification_evaluation_accepts_precomputed_benchmark():
    benchmark = run_mi_benchmark()
    report = certification_evaluation(benchmark_report=benchmark)

    assert report["workflow_count"] == benchmark["workflow_count"]
    assert report["condition_order_valid"] is True
    assert len(report["condition_rows"]) == 4
    assert report["domain_pressure_batteries"]["default_certification_benchmark"] is True


def test_write_certification_evaluation_outputs_json(tmp_path):
    output = tmp_path / "certification_evaluation.json"
    result = write_certification_evaluation(output)
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert result["report"]["central_claim_supported"] is True
    assert loaded["central_claim"] == CENTRAL_CLAIM
    assert loaded["default_certification_benchmark"] == "domain_pressure_batteries"
    assert loaded["domain_pressure_batteries"]["all_domains_support_central_claim"] is True
