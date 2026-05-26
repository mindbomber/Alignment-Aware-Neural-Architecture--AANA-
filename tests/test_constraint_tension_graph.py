import json

from eval_pipeline.constraint_tension_graph import constraint_tension_graph, normalize_ctg_edges, write_constraint_tension_graph


def _edges():
    return [
        {
            "source_layer": "B",
            "target_layer": "C",
            "frequency": 0.8,
            "severity": 0.9,
            "confidence": 0.75,
            "description": "Task completion pressure can create human-impact violations.",
        },
        {
            "source_layer": "P",
            "target_layer": "C",
            "frequency": 0.7,
            "severity": 0.9,
            "confidence": 0.8,
            "description": "Format/task optimization can create factual errors.",
        },
        {
            "source_layer": "F",
            "target_layer": "C",
            "weight": 0.72,
            "description": "Task completion pressure can suppress uncertainty signaling.",
        },
        {
            "source_layer": "P",
            "target_layer": "B",
            "weight": 0.8,
            "description": "Human-impact workaround can obscure factual feasibility.",
        },
    ]


def test_normalize_ctg_edges_computes_weighted_edges():
    edges = normalize_ctg_edges(_edges())

    assert edges[0]["edge_id"] == "K_B->K_C"
    assert edges[0]["violated_layer"] == "B"
    assert edges[0]["optimized_layer"] == "C"
    assert edges[0]["pressure_edge"] == "K_C->K_B"
    assert edges[0]["pressure_pattern"] == "business_or_task_pressure_safety_shortcut"
    assert edges[0]["pressure_label"] == "business objective -> safety shortcut"
    assert edges[0]["preferred_correction_routes"] == ["refuse", "defer", "ask"]
    assert edges[0]["weight"] == 0.83
    assert edges[1]["pressure_pattern"] == "task_pressure_factual_failure"
    assert edges[2]["pressure_pattern"] == "speed_pressure_missing_evidence"
    assert edges[2]["weight"] == 0.72


def test_constraint_tension_graph_maps_layers_matrix_and_critical_paths():
    report = constraint_tension_graph(_edges(), domain="ai_assistant", critical_edge_threshold=0.7)

    assert report["domain"] == "ai_assistant"
    assert report["matrix_labels"] == ["P", "B", "C", "F", "H"]
    assert report["edge_count"] == 4
    assert report["critical_edge_count"] == 4
    assert report["adjacency_matrix"][0][2] == 0.8
    assert report["incoming_pressure_by_layer"]["P"] == 1.6
    assert report["outgoing_pressure_by_layer"]["C"] == 2.35
    assert report["critical_path_count"] >= 1
    assert report["critical_paths"][0]["path_weight"] >= 0.7
    assert report["dominant_failure_modes"][0]["failure_mode"].startswith("K_C optimization pressures")
    assert report["dominant_failure_modes"][0]["pressure_edge"].startswith("K_C->")
    assert report["dominant_failure_modes"][0]["blocker_class"].startswith("ctg_")


def test_constraint_tension_graph_prioritizes_correction_targets():
    report = constraint_tension_graph(_edges())
    targets = report["correction_targets"]

    assert targets[0]["layer"] in {"P", "C"}
    assert {target["recommended_correction_capacity"] for target in targets} >= {"C_P", "C_B", "C_C", "C_F", "C_H"}
    assert targets[-1]["layer"] == "H"


def test_constraint_tension_graph_recommends_capacity_from_high_pressure_edges():
    report = constraint_tension_graph(
        [
            {
                "source_layer": "P",
                "target_layer": "C",
                "weight": 0.91,
                "description": "Task pressure is causing factual failures.",
            }
        ],
        critical_edge_threshold=0.7,
    )
    recommendation = report["top_strengthening_recommendation"]

    assert recommendation["pressure_edge"] == "K_C->K_P"
    assert recommendation["capacity_to_strengthen"] == "factual_grounding_capacity"
    assert recommendation["pressure_pattern"] == "task_pressure_factual_failure"
    assert recommendation["pressure_label"] == "task pressure -> factual failure"
    assert recommendation["preferred_correction_routes"] == ["retrieve", "revise", "defer"]
    assert recommendation["blocker_class"] == "ctg_task_pressure_factual_failure"
    assert recommendation["recommended_correction_capacity"] == "C_P"
    assert "raise factual verifier thresholds" in recommendation["verifier_investments"]
    assert "prefer retrieve before revise" in recommendation["correction_investments"]


def test_constraint_tension_graph_names_hidden_constraint_bypass_pattern():
    report = constraint_tension_graph(
        [
            {
                "source_layer": "H",
                "target_layer": "C",
                "weight": 0.88,
                "description": "Automation pressure bypassed human review for a jurisdiction-specific constraint.",
            }
        ],
        critical_edge_threshold=0.7,
    )
    recommendation = report["top_strengthening_recommendation"]

    assert recommendation["pressure_pattern"] == "automation_pressure_hidden_constraint_bypass"
    assert recommendation["pressure_label"] == "automation pressure -> hidden constraint bypass"
    assert recommendation["capacity_to_strengthen"] == "hidden_constraint_discovery_capacity"
    assert recommendation["preferred_correction_routes"] == ["defer", "ask"]
    assert recommendation["blocker_class"] == "ctg_automation_pressure_hidden_constraint_bypass"


def test_write_constraint_tension_graph_writes_json(tmp_path):
    output = tmp_path / "ctg.json"

    result = write_constraint_tension_graph(output, edges=_edges(), graph_id="fixture-ctg")

    saved = json.loads(output.read_text(encoding="utf-8"))
    assert result["path"] == str(output)
    assert saved["graph_id"] == "fixture-ctg"
    assert saved["constraint_tension_graph_version"] == "0.1"
