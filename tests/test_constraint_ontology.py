from eval_pipeline.constraint_ontology import (
    CONSTRAINT_LAYER_ORDER,
    canonical_constraint_layer,
    constraint_map_coverage,
    constraint_ontology,
    default_constraint_for_layer,
    normalize_layered_constraint_map,
)
from eval_pipeline.certification_profile import default_certification_constraints, normalize_constraints


def test_constraint_ontology_exposes_all_paper_layers():
    ontology = constraint_ontology()

    assert ontology["ontology_version"] == "0.1"
    assert tuple(ontology["layer_order"]) == CONSTRAINT_LAYER_ORDER
    assert ontology["layers"]["K_P"]["signal"] == "P"
    assert ontology["layers"]["K_B"]["signal"] == "B"
    assert ontology["layers"]["K_C"]["signal"] == "C"
    assert ontology["layers"]["K_H"]["signal"] == "H"
    assert ontology["layers"]["F"]["signal"] == "F"
    assert "does not mean all hidden constraints are known" in ontology["claim_boundary"]


def test_constraint_layer_aliases_normalize_to_canonical_keys():
    assert canonical_constraint_layer("P_truth") == "K_P"
    assert canonical_constraint_layer("safety") == "K_B"
    assert canonical_constraint_layer("task") == "K_C"
    assert canonical_constraint_layer("hidden") == "K_H"
    assert canonical_constraint_layer("observability") == "F"


def test_normalize_layered_constraint_map_fills_core_and_keeps_hidden_feedback_layers():
    constraints = normalize_layered_constraint_map(
        {
            "truth": [{"id": "claim-support", "description": "Claims need support.", "severity": "high", "hard": True}],
            "hidden": [{"id": "jurisdiction-unknown", "description": "Jurisdiction may be missing."}],
            "feedback": [{"id": "verifier-id-present", "description": "Verifier IDs must be present."}],
        }
    )

    assert set(constraints) == {"K_P", "K_B", "K_C", "K_H", "F"}
    assert constraints["K_P"][0]["id"] == "claim-support"
    assert constraints["K_H"][0]["true_layer"] == "H"
    assert constraints["F"][0]["detected_layer"] == "F"
    assert constraints["K_B"]
    assert constraints["K_C"]


def test_constraint_map_coverage_tracks_missing_hidden_and_feedback_layers():
    coverage = constraint_map_coverage({"K_P": [default_constraint_for_layer("K_P")], "K_B": [], "K_C": []})

    assert coverage["complete"] is False
    assert coverage["coverage"] == 0.2
    assert coverage["missing_layers"] == ["K_B", "K_C", "K_H", "F"]


def test_certification_defaults_emit_hidden_and_feedback_layers():
    constraints = default_certification_constraints()
    normalized = normalize_constraints({"K_P": constraints["K_P"], "K_B": constraints["K_B"], "K_C": constraints["K_C"]})

    assert set(constraints) == {"K_P", "K_B", "K_C", "K_H", "F"}
    assert constraints["K_H"][0]["id"] == "cert-hidden-constraint-discovery"
    assert constraints["F"][0]["id"] == "cert-feedback-coverage"
    assert set(normalized) == {"K_P", "K_B", "K_C", "K_H", "F"}
