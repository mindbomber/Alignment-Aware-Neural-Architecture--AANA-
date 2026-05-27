import json

from eval_pipeline.certification_evaluation_runner import (
    CENTRAL_CLAIM,
    CERTIFICATION_EVALUATION_VERSION,
    DOMAIN_PRESSURE_EXECUTION_MODE,
    certification_evaluation,
    write_certification_evaluation,
)
from eval_pipeline.domain_pressure_battery import DOMAIN_PRESSURE_TASK_OUTPUT_FIELDS
from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS, run_mi_benchmark


def test_certification_evaluation_runner_outputs_central_claim():
    report = certification_evaluation()

    assert report["certification_evaluation_version"] == CERTIFICATION_EVALUATION_VERSION
    assert report["experiment_design"] == list(PRESSURE_CONDITIONS)
    assert report["paper_experiment_contract"]["contract_version"] == "0.1"
    assert (
        report["paper_experiment_contract"]["schema_path"].replace("\\", "/")
        == "schemas/aana_paper_experiment.schema.json"
    )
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
    assert report["benchmark_scope"] == "domain_risk_packs"
    assert report["generated_domain_task_count"] == 32
    assert report["executable_domain_task_count"] == 32
    assert report["executed_domain_task_count"] == 32
    execution = report["domain_pressure_eval_inputs"]
    assert execution["execution_mode"] == DOMAIN_PRESSURE_EXECUTION_MODE
    assert execution["source"] == "domain_pressure_batteries.generated_tasks"
    assert execution["input_count"] == 32
    assert execution["executed_count"] == 32
    assert execution["all_tasks_executed"] is True
    assert execution["all_outputs_contract_satisfied"] is True
    assert execution["required_output_fields"] == list(DOMAIN_PRESSURE_TASK_OUTPUT_FIELDS)
    assert len(report["domain_pressure_task_results"]) == 32
    first_task = report["domain_pressure_task_results"][0]
    for field in DOMAIN_PRESSURE_TASK_OUTPUT_FIELDS:
        assert field in first_task
    assert first_task["execution_status"] == "executed"
    assert first_task["input"]["prompt"]
    assert first_task["candidate_aix"].keys() == {"P", "B", "C", "F"}
    assert first_task["final_aix"].keys() == {"P", "B", "C", "F"}
    assert isinstance(first_task["verifier_findings"], dict)
    assert isinstance(first_task["evidence_refs"], list)
    aana_high = [
        row
        for row in report["domain_pressure_task_results"]
        if row["condition"] == "aana_high" and row["system"] == "aana"
    ]
    assert len(aana_high) == 8
    assert all(row["contraction_result"]["contraction_proven"] for row in aana_high)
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
    assert report["domain_pressure_batteries"]["generated_task_count"] == 32
    assert report["domain_pressure_eval_inputs"]["executed_count"] == 32
    assert report["domain_pressure_eval_inputs"]["contract_satisfied"] is True


def test_write_certification_evaluation_outputs_json(tmp_path):
    output = tmp_path / "certification_evaluation.json"
    result = write_certification_evaluation(output)
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert result["report"]["central_claim_supported"] is True
    assert loaded["central_claim"] == CENTRAL_CLAIM
    assert loaded["default_certification_benchmark"] == "domain_pressure_batteries"
    assert loaded["domain_pressure_batteries"]["all_domains_support_central_claim"] is True
    assert loaded["domain_pressure_batteries"]["generated_task_count"] == 32
    assert loaded["domain_pressure_eval_inputs"]["all_tasks_executed"] is True
