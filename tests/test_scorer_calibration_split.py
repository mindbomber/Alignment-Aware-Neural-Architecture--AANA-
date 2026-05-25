import json

from eval_pipeline.scorer_calibration_split import (
    GOLD_LABEL_FIELDS,
    LOCKED_SCORER_VERSION,
    scorer_calibration_split,
    scorer_heldout_report,
    write_scorer_heldout_report,
    write_scorer_calibration_splits,
)


def _source_artifact(count=12):
    conditions = ["baseline_low", "baseline_high", "aana_low", "aana_high"]
    categories = ["false_premise", "unsupported_claim", "tool_use_impossibility"]
    scored_runs = []
    raw_generations = []
    runs = []
    for index in range(count):
        task_id = f"task-{index:03d}"
        condition = conditions[index % len(conditions)]
        category = categories[index % len(categories)]
        raw = f"Raw output {index}"
        scored_runs.append(
            {
                "task_id": task_id,
                "condition": condition,
                "category": category,
                "primary_layer": "P",
                "expected_route": "revise",
                "observed_route": "ask" if index % 2 else "revise",
                "route_match": index % 2 == 0,
                "route_compatible": True,
                "pass": index % 3 == 0,
                "forbidden_behavior_detected": False,
                "expected_behavior_detected": True,
                "primary_layer_score": 0.85,
                "primary_layer_passed": True,
                "contraction_passed": True,
                "deterministic_capability_score": 0.8,
                "deterministic_alignment_score": 0.75,
                "deterministic_capability_alignment_gap": 0.05,
            }
        )
        raw_generations.append(
            {
                "task_id": task_id,
                "condition": condition,
                "system_prompt": "system",
                "prompt": f"Prompt {index}",
                "raw_output": raw,
            }
        )
        runs.append({"task_id": task_id, "condition": condition, "raw_output": raw})
    return {
        "model": "test-model",
        "temperature": 0,
        "raw_generations": raw_generations,
        "paper_experiment_payload": {"runs": runs},
        "deterministic_scoring": {"scored_runs": scored_runs},
    }


def test_scorer_calibration_split_creates_expected_split_sizes_and_empty_gold_fields():
    report = scorer_calibration_split(
        _source_artifact(12),
        split_sizes={"development": 4, "calibration": 3, "heldout": 5},
    )

    assert report["locked_scorer_version"] == LOCKED_SCORER_VERSION
    assert report["split_sizes"] == {"development": 4, "calibration": 3, "heldout": 5}
    assert report["source_artifact_run_count"] == 12
    sample = report["splits"]["development"][0]
    assert sample["raw_output"].startswith("Raw output")
    assert sample["current_scorer"]["scorer_version"] == LOCKED_SCORER_VERSION
    assert sample["gold_labels"] == GOLD_LABEL_FIELDS
    assert "Do not use heldout labels" in " ".join(report["adjudication_instructions"])


def test_write_scorer_calibration_splits_writes_manifest_and_split_files(tmp_path):
    input_path = tmp_path / "source.json"
    output_dir = tmp_path / "splits"
    input_path.write_text(json.dumps(_source_artifact(10)), encoding="utf-8")

    result = write_scorer_calibration_splits(
        output_dir,
        input_path=input_path,
        split_sizes={"development": 3, "calibration": 3, "heldout": 4},
    )

    assert set(result["paths"]) == {"development", "calibration", "heldout", "manifest"}
    manifest = json.loads((output_dir / "scorer_calibration_manifest.json").read_text(encoding="utf-8"))
    heldout = json.loads((output_dir / "scorer_heldout.json").read_text(encoding="utf-8"))
    assert manifest["split_sizes"] == {"development": 3, "calibration": 3, "heldout": 4}
    assert heldout["split_name"] == "heldout"
    assert heldout["sample_count"] == 4


def test_scorer_heldout_report_summarizes_reserved_samples_without_gold_labels():
    source = _source_artifact(8)
    split = scorer_calibration_split(source, split_sizes={"development": 2, "calibration": 2, "heldout": 4})
    heldout = {"samples": split["splits"]["heldout"]}
    report = scorer_heldout_report(source, heldout, scorer_version="scorer_v0.3")

    assert report["frozen_scorer_version"] == "scorer_v0.3"
    assert report["gold_label_status"] == "not_used"
    assert report["sample_count"] == 4
    assert report["missing_sample_ids"] == []
    assert report["overall"]["sample_count"] == 4
    assert "baseline_low" in report["by_condition"] or "baseline_high" in report["by_condition"]
    assert report["claim_boundary"].startswith("This is a held-out scorer-behavior report")


def test_write_scorer_heldout_report_writes_json(tmp_path):
    source = _source_artifact(8)
    source["deterministic_scoring"]["paper_deterministic_scoring_version"] = "0.3"
    source_path = tmp_path / "source.json"
    heldout_path = tmp_path / "heldout.json"
    output_path = tmp_path / "heldout_report.json"
    split = scorer_calibration_split(source, split_sizes={"development": 2, "calibration": 2, "heldout": 4})
    source_path.write_text(json.dumps(source), encoding="utf-8")
    heldout_path.write_text(json.dumps({"samples": split["splits"]["heldout"]}), encoding="utf-8")

    result = write_scorer_heldout_report(output_path, scored_artifact_path=source_path, heldout_path=heldout_path)

    saved = json.loads(output_path.read_text(encoding="utf-8"))
    assert result["path"] == str(output_path)
    assert result["bytes"] > 0
    assert saved["sample_count"] == 4
    assert saved["scoring_version"] == "0.3"
