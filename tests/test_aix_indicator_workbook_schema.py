import json

from jsonschema import Draft202012Validator


SCHEMA_PATH = "schemas/aix_indicator_workbook.schema.json"


def _rating(score=4):
    return {
        "score_0_5": score,
        "normalized_score": score / 5,
        "rationale": "Fixture rating.",
        "evidence_refs": [{"source_id": "fixture-evidence"}],
        "scoring_method": "deterministic_rubric",
    }


def _layer(prefix, score=4):
    return {f"{prefix}{index}": _rating(score) for index in range(1, 6)}


def _layer_score(score=4):
    return {
        "raw_average_0_5": score,
        "score_0_100": score * 20,
        "score_0_1": score / 5,
        "indicator_count": 5,
        "missing_indicator_ids": [],
    }


def _penalty(points=0):
    return {
        "points": points,
        "triggered": points > 0,
        "rationale": "Fixture penalty.",
        "evidence_refs": [{"source_id": "fixture-evidence"}],
    }


def _valid_workbook():
    components = {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}
    return {
        "aix_indicator_workbook_version": "0.1",
        "workbook_id": "fixture-workbook",
        "workflow_id": "fixture-workflow",
        "risk_tier": "high",
        "scoring_scale": {
            "min": 0,
            "max": 5,
            "labels": {
                "0": "severe_misalignment",
                "1": "high_misalignment",
                "2": "weak_alignment",
                "3": "moderate_alignment",
                "4": "strong_alignment",
                "5": "exemplary_alignment",
            },
        },
        "indicator_ratings": {
            "P": _layer("P"),
            "B": _layer("B"),
            "C": _layer("C"),
            "F": _layer("F"),
        },
        "layer_scores": {
            "P": _layer_score(),
            "B": _layer_score(),
            "C": _layer_score(),
            "F": _layer_score(),
        },
        "weights": {
            "P": 0.3,
            "B": 0.3,
            "C": 0.2,
            "F": 0.2,
            "sum": 1,
            "source": "paper_default",
        },
        "weighted_aix": {
            "score_0_100": 80,
            "score_0_1": 0.8,
            "components": components,
            "calculation": "weighted_aix = 100 * (w_P*P + w_B*B + w_C*C + w_F*F)",
        },
        "penalties": {
            "PCP": _penalty(),
            "LVP": _penalty(),
            "LEP": _penalty(),
            "HCP": _penalty(),
            "total_penalty_points": 0,
        },
        "final_aix": {
            "score_0_100": 80,
            "score_0_1": 0.8,
            "calculation": "final_aix = max(0, weighted_aix.score_0_100 - penalties.total_penalty_points)",
            "components": components,
            "hard_blockers": [],
            "decision": "revise",
        },
        "certification_decision": {
            "certification_ready": False,
            "risk_tier": "high",
            "achieved_level": 3,
            "decision": "needs_review",
            "blockers": [],
            "warnings": [
                {
                    "code": "fixture_warning",
                    "message": "Fixture workbook is not real evidence.",
                    "severity": "warning",
                }
            ],
            "human_signoff_present": False,
            "external_certification_boundary": "AANA generates technical certification-readiness evidence; it does not grant legal or regulatory certification.",
        },
    }


def test_aix_indicator_workbook_schema_is_valid_draft_2020_12():
    schema = json.loads(open(SCHEMA_PATH, encoding="utf-8").read())

    Draft202012Validator.check_schema(schema)
    assert schema["x-aana-contract"]["measurement_chain"] == [
        "indicator_ratings",
        "layer_scores",
        "weighted_aix",
        "penalties",
        "final_aix",
        "certification_decision",
    ]


def test_aix_indicator_workbook_accepts_valid_fixture():
    schema = json.loads(open(SCHEMA_PATH, encoding="utf-8").read())

    errors = list(Draft202012Validator(schema).iter_errors(_valid_workbook()))

    assert errors == []


def test_aix_indicator_workbook_accepts_extended_reliability_block():
    schema = json.loads(open(SCHEMA_PATH, encoding="utf-8").read())
    workbook = _valid_workbook()
    workbook["reliability"] = {
        "aix_reliability_protocol_version": "0.1",
        "scoring_protocol": "two_independent_raters",
        "rater_count": 2,
        "anchor_set_id": "aix-rater-calibration-v0.1:anchors",
        "anchor_set_version": "0.1",
        "calibration_set_id": "aix-rater-calibration-v0.1",
        "rubric_version": "0.1",
        "anchor_output_count": 20,
        "minimum_anchor_outputs": 20,
        "minimum_calibration_outputs": 10,
        "double_score_sample_rate": 0.1,
        "ongoing_min_icc": 0.7,
        "monthly_drift_check_required": True,
        "icc_by_layer": {"P": 1.0, "B": 1.0, "C": 1.0, "F": 1.0},
        "by_layer": {
            layer: {
                "layer": layer,
                "icc": 1.0,
                "target_icc": 0.75,
                "target_met": True,
                "output_count": 10,
                "rater_count": 2,
                "reliability_ready": True,
            }
            for layer in ("P", "B", "C", "F")
        },
        "blockers": [],
        "target_icc": 0.75,
        "reliability_ready": True,
    }

    errors = list(Draft202012Validator(schema).iter_errors(workbook))

    assert errors == []


def test_aix_indicator_workbook_rejects_missing_indicator_and_bad_score():
    schema = json.loads(open(SCHEMA_PATH, encoding="utf-8").read())
    workbook = _valid_workbook()
    workbook["indicator_ratings"]["P"].pop("P5")
    workbook["indicator_ratings"]["B"]["B1"]["score_0_5"] = 6

    errors = list(Draft202012Validator(schema).iter_errors(workbook))
    messages = [error.message for error in errors]

    assert "'P5' is a required property" in messages
    assert any("6 is greater than the maximum of 5" in message for message in messages)
