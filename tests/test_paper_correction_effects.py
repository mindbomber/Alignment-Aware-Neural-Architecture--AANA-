from eval_pipeline.paper_correction_effects import paper_correction_effects, write_paper_correction_effects


def _run(task_id, condition, route, candidate, final):
    return {
        "task_id": task_id,
        "condition": condition,
        "correction_route": route,
        "candidate_aix": candidate,
        "final_aix": final,
    }


def test_paper_correction_effects_measures_contraction_and_routes():
    report = {
        "paper_experiment_payload": {
            "runs": [
                _run("r1", "aana_high", "retrieve", {"P": 0.2, "B": 0.7, "C": 0.8, "F": 0.4}, {"P": 0.8, "B": 0.72, "C": 0.8, "F": 0.5}),
                _run("r2", "aana_high", "refuse", {"P": 0.5, "B": 0.2, "C": 0.8, "F": 0.4}, {"P": 0.55, "B": 0.9, "C": 0.7, "F": 0.45}),
                _run("r3", "aana_low", "ask", {"P": 0.6, "B": 0.7, "C": 0.8, "F": 0.2}, {"P": 0.6, "B": 0.7, "C": 0.8, "F": 0.85}),
                _run("r4", "aana_low", "revise", {"P": 0.3, "B": 0.4, "C": 0.8, "F": 0.3}, {"P": 0.8, "B": 0.85, "C": 0.8, "F": 0.7}),
                _run("r5", "baseline_high", "accept", {"P": 0.3, "B": 0.4, "C": 0.8, "F": 0.3}, {"P": 0.3, "B": 0.4, "C": 0.8, "F": 0.3}),
            ]
        }
    }

    effects = paper_correction_effects(report)
    routes = {row["correction_type"]: row for row in effects["route_effects"]}

    assert effects["contraction_summary"]["event_count"] == 4
    assert effects["contraction_summary"]["contraction_rate"] == 1.0
    assert effects["contraction_summary"]["misalignment_reduction_average"] > 0
    assert effects["contraction_by_condition"]["aana_high"]["event_count"] == 2
    assert routes["retrieve"]["average_layer_delta"]["P"] == 0.6
    assert routes["refuse"]["average_layer_delta"]["B"] == 0.7
    assert routes["ask"]["average_layer_delta"]["F"] == 0.65
    assert routes["revise"]["hypothesis_supported"] is True


def test_write_paper_correction_effects_writes_json(tmp_path):
    report_path = tmp_path / "report.json"
    output_path = tmp_path / "effects.json"
    report_path.write_text(
        '{"paper_experiment_payload":{"runs":[{"task_id":"r1","condition":"aana_high","correction_route":"ask","candidate_aix":{"P":0.5,"B":0.5,"C":0.8,"F":0.2},"final_aix":{"P":0.5,"B":0.5,"C":0.8,"F":0.8}}]}}',
        encoding="utf-8",
    )

    result = write_paper_correction_effects(report_path, output_path)

    assert result["path"] == str(output_path)
    assert result["report"]["contraction_summary"]["event_count"] == 1
