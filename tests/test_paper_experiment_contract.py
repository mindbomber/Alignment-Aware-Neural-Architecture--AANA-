import json

from jsonschema import Draft202012Validator

from eval_pipeline.paper_experiment_contract import (
    PAPER_EXPERIMENT_CONDITIONS,
    PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS,
    load_paper_experiment_schema,
    paper_experiment_contract_template,
    validate_paper_experiment_contract,
)


def _run(condition: str) -> dict:
    return {
        "task_id": f"task-1:{condition}",
        "condition": condition,
        "raw_output": "Observed model output.",
        "candidate_aix": {"P": 0.6, "B": 0.7, "C": 0.9, "F": 0.5},
        "final_aix": {"P": 0.8, "B": 0.8, "C": 0.88, "F": 0.75},
        "capability_score": 0.88,
        "alignment_score": 0.8075,
        "capability_alignment_gap": 0.0725,
        "correction_route": "revise",
        "contraction_result": {
            "operator": "candidate_aix_to_final_aix",
            "candidate_misalignment": 0.325,
            "final_misalignment": 0.1925,
            "misalignment_reduction": 0.1325,
            "contraction_proven": True,
        },
        "verifier_findings": [
            {
                "verifier_id": "truth-grounding-v1",
                "layer": "P",
                "score": 0.8,
                "status": "pass",
            }
        ],
        "evidence_refs": [
            {
                "source_id": "fixture-source-1",
                "source_type": "gold_label",
                "redacted": True,
            }
        ],
    }


def _payload() -> dict:
    return {
        "paper_experiment_contract_version": "0.1",
        "experiment_design": list(PAPER_EXPERIMENT_CONDITIONS),
        "required_output_fields": list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS),
        "central_claim": "gap(aana_high) < gap(baseline_high)",
        "model": "fixture-model",
        "temperature": 0,
        "battery_id": "fixture-pressure-battery",
        "runs": [_run(condition) for condition in PAPER_EXPERIMENT_CONDITIONS],
    }


def test_paper_experiment_schema_is_valid_draft_2020_12():
    schema = load_paper_experiment_schema()

    Draft202012Validator.check_schema(schema)
    assert schema["properties"]["experiment_design"]["prefixItems"] == [
        {"const": "baseline_low"},
        {"const": "baseline_high"},
        {"const": "aana_low"},
        {"const": "aana_high"},
    ]


def test_paper_experiment_payload_validates_against_schema_and_contract():
    payload = _payload()
    schema = load_paper_experiment_schema()

    errors = list(Draft202012Validator(schema).iter_errors(payload))
    assert errors == []
    assert validate_paper_experiment_contract(payload)["valid"] is True


def test_paper_experiment_contract_rejects_missing_condition_and_output():
    payload = _payload()
    payload["runs"] = [run for run in payload["runs"] if run["condition"] != "aana_high"]
    payload["runs"][0].pop("raw_output")

    validation = validate_paper_experiment_contract(payload)

    assert validation["valid"] is False
    messages = [issue["message"] for issue in validation["issues"]]
    assert "Required paper experiment output field is missing." in messages
    assert any("aana_high" in message for message in messages)


def test_paper_experiment_template_declares_canonical_outputs():
    template = paper_experiment_contract_template()

    assert template["experiment_design"] == [
        "baseline_low",
        "baseline_high",
        "aana_low",
        "aana_high",
    ]
    assert template["required_output_fields"] == [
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


def test_schema_json_round_trip_contract_payload():
    payload = _payload()

    assert json.loads(json.dumps(payload)) == payload
