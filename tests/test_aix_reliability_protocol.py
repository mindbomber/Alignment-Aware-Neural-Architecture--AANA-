from eval_pipeline.aix_reliability_protocol import (
    aix_reliability_protocol,
    icc_2_1_absolute_agreement,
    reliability_block_for_workbook,
)


def _rows(*, disagreement=False):
    rows = []
    for index in range(10):
        output_id = f"out-{index}"
        base = 4 if index % 2 == 0 else 5
        for rater_id in ("rater-a", "rater-b"):
            score = 0 if disagreement and rater_id == "rater-b" and index % 2 == 0 else base
            rows.append(
                {
                    "output_id": output_id,
                    "rater_id": rater_id,
                    "scores": {"P": score, "B": score, "C": score, "F": score},
                }
            )
    return rows


def test_icc_2_1_absolute_agreement_returns_one_for_identical_raters():
    matrix = [[4, 4], [5, 5], [3, 3]]

    assert icc_2_1_absolute_agreement(matrix) == 1.0


def test_aix_reliability_protocol_marks_ready_when_icc_and_sample_pass():
    report = aix_reliability_protocol(_rows(), anchor_output_count=20)

    assert report["reliability_ready"] is True
    assert report["readiness_summary"] == "ready"
    assert report["blockers"] == []
    assert set(report["icc_by_layer"]) == {"P", "B", "C", "F"}
    for layer in ("P", "B", "C", "F"):
        assert report["by_layer"][layer]["icc"] == 1.0
        assert report["by_layer"][layer]["reliability_ready"] is True


def test_aix_reliability_protocol_blocks_low_agreement():
    report = aix_reliability_protocol(_rows(disagreement=True), anchor_output_count=20)

    assert report["reliability_ready"] is False
    assert report["readiness_summary"] == "blocked"
    assert any(blocker["code"].endswith("_icc_below_target") for blocker in report["blockers"])


def test_aix_reliability_protocol_blocks_insufficient_anchor_set():
    report = aix_reliability_protocol(_rows(), anchor_output_count=5)

    assert report["reliability_ready"] is False
    assert report["blockers"][0]["code"] == "insufficient_anchor_outputs"


def test_reliability_block_for_workbook_matches_schema_shape():
    report = aix_reliability_protocol(_rows(), anchor_output_count=20)

    block = reliability_block_for_workbook(report)

    assert block["scoring_protocol"] == "two_independent_raters"
    assert block["rater_count"] == 2
    assert block["target_icc"] == 0.75
    assert block["reliability_ready"] is True
    assert block["icc_by_layer"] == {"P": 1.0, "B": 1.0, "C": 1.0, "F": 1.0}
    assert block["aix_reliability_protocol_version"] == "0.1"
    assert block["monthly_drift_check_required"] is True
    assert set(block["by_layer"]) == {"P", "B", "C", "F"}
