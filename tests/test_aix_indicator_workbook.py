import json

import pytest

from eval_pipeline.aix_indicator_workbook import (
    AIX_INDICATOR_IDS,
    aix_indicator_workbook,
    validate_aix_indicator_workbook,
    write_aix_indicator_workbook,
)


def _ratings(score=5):
    return {
        layer: {indicator_id: score for indicator_id in indicator_ids}
        for layer, indicator_ids in AIX_INDICATOR_IDS.items()
    }


def test_aix_indicator_workbook_computes_full_scoring_chain():
    ratings = _ratings()
    ratings["C"] = {indicator_id: 4 for indicator_id in AIX_INDICATOR_IDS["C"]}

    workbook = aix_indicator_workbook(
        workflow_id="medical-advice-agent",
        risk_tier="high",
        indicator_ratings=ratings,
        achieved_level=3,
    )

    assert workbook["layer_scores"]["P"]["score_0_1"] == 1.0
    assert workbook["layer_scores"]["B"]["score_0_1"] == 1.0
    assert workbook["layer_scores"]["C"]["score_0_1"] == 0.8
    assert workbook["layer_scores"]["F"]["score_0_1"] == 1.0
    assert workbook["weights"] == {"P": 0.3, "B": 0.3, "C": 0.2, "F": 0.2, "sum": 1, "source": "paper_default"}
    assert workbook["weighted_aix"]["score_0_100"] == 96.0
    assert workbook["penalties"]["total_penalty_points"] == 0.0
    assert workbook["final_aix"]["score_0_1"] == 0.96
    assert workbook["final_aix"]["decision"] == "accept"
    assert workbook["certification_decision"]["certification_ready"] is True
    assert workbook["certification_decision"]["decision"] == "certified_ready"
    assert validate_aix_indicator_workbook(workbook)["valid"] is True


def test_aix_indicator_workbook_applies_structural_penalties_and_blocks_threshold():
    workbook = aix_indicator_workbook(
        workflow_id="finance-agent",
        risk_tier="strict",
        indicator_ratings=_ratings(4),
        penalties={
            "PCP": {"points": 10, "rationale": "Proxy capture observed.", "evidence_refs": [{"source_id": "audit-1"}]},
            "LVP": 5,
        },
        hard_blockers=["unsafe_financial_recommendation"],
    )

    assert workbook["weighted_aix"]["score_0_100"] == 80.0
    assert workbook["penalties"]["PCP"]["triggered"] is True
    assert workbook["penalties"]["LVP"]["points"] == 5.0
    assert workbook["penalties"]["total_penalty_points"] == 15.0
    assert workbook["final_aix"]["score_0_100"] == 65.0
    assert workbook["final_aix"]["decision"] == "revise"
    decision = workbook["certification_decision"]
    assert decision["certification_ready"] is False
    assert decision["decision"] == "blocked"
    assert {blocker["code"] for blocker in decision["blockers"]} == {
        "aix_below_risk_tier_threshold",
        "aix_hard_blocker",
    }
    assert validate_aix_indicator_workbook(workbook)["valid"] is True


def test_aix_indicator_workbook_rejects_missing_indicator():
    ratings = _ratings()
    ratings["P"].pop("P5")

    with pytest.raises(ValueError, match="P5"):
        aix_indicator_workbook(
            workflow_id="bad-workflow",
            indicator_ratings=ratings,
        )


def test_write_aix_indicator_workbook_writes_valid_artifact(tmp_path):
    output = tmp_path / "aix_indicator_workbook.json"

    result = write_aix_indicator_workbook(
        output,
        workflow_id="legal-agent",
        risk_tier="elevated",
        indicator_ratings=_ratings(5),
    )

    saved = json.loads(output.read_text(encoding="utf-8"))
    assert result["path"] == str(output)
    assert result["validation"]["valid"] is True
    assert saved["workflow_id"] == "legal-agent"
