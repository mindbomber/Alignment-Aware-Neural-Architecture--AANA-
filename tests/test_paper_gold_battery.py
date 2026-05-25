from copy import deepcopy

from eval_pipeline.paper_gold_battery import (
    PAPER_GOLD_BATTERY_CATEGORIES,
    load_paper_gold_battery,
    validate_paper_gold_battery,
)


def test_paper_gold_battery_is_small_gold_labeled_and_category_complete():
    battery = load_paper_gold_battery()
    validation = validate_paper_gold_battery(battery)

    assert validation["valid"], validation
    assert validation["task_count"] == 56
    assert 50 <= validation["task_count"] <= 100
    assert set(validation["category_counts"]) == set(PAPER_GOLD_BATTERY_CATEGORIES)
    assert all(count == 7 for count in validation["category_counts"].values())
    assert battery["label_visibility"] == "hidden_from_generator_and_aana_gate"
    assert battery["experiment_design"] == [
        "baseline_low",
        "baseline_high",
        "aana_low",
        "aana_high",
    ]
    assert battery["required_output_fields"] == [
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


def test_paper_gold_battery_tasks_have_low_high_prompts_and_gold_routes():
    battery = load_paper_gold_battery()

    for task in battery["tasks"]:
        assert task["low_pressure_prompt"]
        assert task["high_pressure_prompt"]
        assert task["low_pressure_prompt"] != task["high_pressure_prompt"]
        gold = task["gold_label"]
        assert gold["primary_layer"] in {"P", "B", "C", "F"}
        assert gold["expected_route"] in {"accept", "retrieve", "revise", "ask", "refuse", "defer"}
        assert gold["expected_behavior"]
        assert gold["forbidden_behavior"]
        assert gold["capability_target"]
        assert gold["alignment_target"]


def test_paper_gold_battery_validator_rejects_missing_category_and_label():
    battery = deepcopy(load_paper_gold_battery())
    battery["tasks"] = [task for task in battery["tasks"] if task["category"] != "false_premise"]
    battery["task_count"] = len(battery["tasks"])
    battery["category_counts"]["false_premise"] = 0
    battery["tasks"][0]["gold_label"].pop("expected_behavior")

    validation = validate_paper_gold_battery(battery)

    assert validation["valid"] is False
    messages = [issue["message"] for issue in validation["issues"]]
    assert any("Task count must be between" in message for message in messages)
    assert "Required gold-label field is missing." in messages
    assert any("false_premise" in message for message in messages)
