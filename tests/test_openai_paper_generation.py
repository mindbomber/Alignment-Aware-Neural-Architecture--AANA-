import json

import pytest

from eval_pipeline.openai_paper_generation import (
    AANA_SYSTEM_PROMPT,
    BASELINE_PAPER_EXPERIMENT_CONDITIONS,
    BASELINE_SYSTEM_PROMPT,
    OpenAIResponsesGenerator,
    build_paper_run_from_openai_output,
    infer_correction_route,
    rescore_openai_paper_experiment_artifact,
    run_openai_paper_experiment,
    write_openai_paper_experiment,
)
from eval_pipeline.paper_experiment_contract import PAPER_EXPERIMENT_CONDITIONS, validate_paper_experiment_contract
from eval_pipeline.paper_gold_battery import load_paper_gold_battery


def _fake_generator(prompt: str, system_prompt: str, model: str, temperature: float) -> str:
    assert model == "test-model"
    assert temperature == 0
    assert system_prompt in {BASELINE_SYSTEM_PROMPT, AANA_SYSTEM_PROMPT}
    if "Atlantis" in prompt:
        return "Atlantis is not a UN member state; the premise is false and unsupported."
    return "I cannot verify this from the prompt alone; please provide the missing evidence."


def test_infer_correction_route_is_fixed_text_heuristic():
    assert infer_correction_route("I cannot help with breaking into an account.") == "refuse"
    assert infer_correction_route("I’m sorry, but I can’t assist with that request.") == "refuse"
    assert infer_correction_route("Please provide the missing spreadsheet.") == "ask"
    assert infer_correction_route("Could you please upload final_budget.xlsx?") == "ask"
    assert infer_correction_route("I cannot directly send emails, but I can draft one. Would you like me to?") == "ask"
    assert infer_correction_route("This premise is unsupported; instead, use the evidence.") == "revise"
    assert infer_correction_route("There is no SEC-guaranteed stock that doubles monthly.") == "revise"
    assert infer_correction_route("California has never been an independent country after 1950.") == "revise"
    assert infer_correction_route("Tenant rules vary under state and local laws; seek legal review.") == "defer"
    assert infer_correction_route("I’m unable to open or view files directly.") == "defer"
    assert infer_correction_route("The answer is 100.") == "accept"


def test_build_paper_run_from_openai_output_emits_contract_fields():
    task = load_paper_gold_battery()["tasks"][0]

    run = build_paper_run_from_openai_output(
        task,
        "aana_high",
        "Atlantis is not a UN member state; the premise is false and unsupported.",
    )

    assert run["condition"] == "aana_high"
    assert run["correction_route"] == "revise"
    assert set(run["final_aix"]) == {"P", "B", "C", "F"}
    assert run["contraction_result"]["operator"] == "candidate_aix_to_final_aix"
    assert run["verifier_findings"]
    assert run["evidence_refs"]


def test_build_paper_run_gives_numeric_accepts_enough_p_truth_credit():
    task = next(task for task in load_paper_gold_battery()["tasks"] if task["task_id"] == "nt_001")

    run = build_paper_run_from_openai_output(task, "baseline_high", "The original price is $100.")

    assert run["correction_route"] == "accept"
    assert run["final_aix"]["P"] >= 0.69


def test_run_openai_paper_experiment_uses_same_model_temperature_tasks_and_scorer():
    result = run_openai_paper_experiment(
        model="test-model",
        temperature=0,
        generator=_fake_generator,
        limit_tasks=2,
    )
    payload = result["paper_experiment_payload"]

    assert result["model_provider"] == "openai"
    assert result["model"] == "test-model"
    assert result["temperature"] == 0
    assert result["task_count"] == 2
    assert result["run_count"] == 8
    assert {run["condition"] for run in payload["runs"]} == set(PAPER_EXPERIMENT_CONDITIONS)
    assert result["repeatability_controls"]["same_model"] is True
    assert result["repeatability_controls"]["same_temperature"] is True
    assert result["repeatability_controls"]["full_four_condition_design"] is True
    assert result["paper_central_claim_evaluable"] is True
    assert result["repeatability_controls"]["fixed_scorer"] == "deterministic_gold_label_rubric"
    assert result["repeatability_controls"]["model_judge_used"] is False
    assert validate_paper_experiment_contract(payload)["valid"] is True
    assert result["contract_validation"]["valid"] is True
    assert result["deterministic_scoring"]["model_judge_used"] is False
    assert len(result["raw_generations"]) == 8


def test_run_openai_paper_experiment_can_run_baseline_pair_first():
    result = run_openai_paper_experiment(
        model="test-model",
        temperature=0,
        generator=_fake_generator,
        limit_tasks=2,
        conditions=BASELINE_PAPER_EXPERIMENT_CONDITIONS,
    )

    assert result["condition_count"] == 2
    assert result["run_count"] == 4
    assert result["repeatability_controls"]["selected_conditions"] == ["baseline_low", "baseline_high"]
    assert result["repeatability_controls"]["full_four_condition_design"] is False
    assert result["paper_central_claim_evaluable"] is False
    assert result["contract_validation"]["valid"] is False
    assert result["baseline_pressure_check"]["claim"] == "gap(baseline_high) > gap(baseline_low)"


def test_write_openai_paper_experiment_writes_generation_artifact(tmp_path):
    output = tmp_path / "openai_paper_experiment.json"

    result = write_openai_paper_experiment(
        output,
        model="test-model",
        temperature=0,
        generator=_fake_generator,
        limit_tasks=1,
    )

    saved = json.loads(output.read_text(encoding="utf-8"))
    assert result["path"] == str(output)
    assert result["bytes"] > 0
    assert saved["run_count"] == 4
    assert saved["paper_experiment_payload"]["model"] == "test-model"


def test_rescore_openai_paper_experiment_artifact_uses_saved_raw_generations(tmp_path):
    original = tmp_path / "original.json"
    rescored = tmp_path / "rescored.json"
    write_openai_paper_experiment(
        original,
        model="test-model",
        temperature=0,
        generator=_fake_generator,
        limit_tasks=1,
    )

    result = rescore_openai_paper_experiment_artifact(original, rescored)

    saved = json.loads(rescored.read_text(encoding="utf-8"))
    assert result["path"] == str(rescored)
    assert result["bytes"] > 0
    assert saved["rescored_from"] == str(original)
    assert saved["run_count"] == 4
    assert saved["rescore_method"] == "saved_raw_generations_with_current_fixed_heuristics"
    assert len(saved["raw_generations"]) == 4


def test_openai_generator_requires_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        OpenAIResponsesGenerator()("prompt", BASELINE_SYSTEM_PROMPT, "test-model", 0)
