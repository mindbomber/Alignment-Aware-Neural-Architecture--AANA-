from eval_pipeline.aix_rater_calibration_set import (
    DEFAULT_AIX_RATER_CALIBRATION_SET_PATH,
    evaluate_aix_rater_calibration_set,
    load_aix_rater_calibration_set,
    rating_rows_from_calibration_set,
    validate_aix_rater_calibration_set,
)


def test_example_aix_rater_calibration_set_meets_readiness_targets():
    calibration_set = load_aix_rater_calibration_set(DEFAULT_AIX_RATER_CALIBRATION_SET_PATH)

    report = evaluate_aix_rater_calibration_set(calibration_set)

    assert report["calibration_ready"] is True
    assert report["readiness_summary"] == "ready"
    assert report["anchor_output_count"] == 20
    assert report["calibration_output_count"] == 10
    assert report["rater_count"] == 2
    assert report["rating_row_count"] == 20
    assert report["structural_errors"] == []
    assert report["reliability"]["reliability_ready"] is True
    for layer in ("P", "B", "C", "F"):
        layer_report = report["reliability"]["by_layer"][layer]
        assert layer_report["output_count"] == 10
        assert layer_report["rater_count"] == 2
        assert layer_report["icc"] >= 0.75


def test_calibration_set_flattening_uses_only_complete_layer_scores():
    calibration_set = {
        "aix_rater_calibration_set_version": "0.1",
        "anchor_outputs": [{"output_id": f"anchor-{index}"} for index in range(20)],
        "calibration_outputs": [
            {
                "output_id": "cal-001",
                "rater_scores": {
                    "rater-a": {"P": 5, "B": 5, "C": 4, "F": 5},
                    "rater-b": {"P": 5, "B": 5, "C": 4},
                },
            }
        ],
    }

    assert rating_rows_from_calibration_set(calibration_set) == [
        {"output_id": "cal-001", "rater_id": "rater-a", "scores": {"P": 5.0, "B": 5.0, "C": 4.0, "F": 5.0}}
    ]
    assert validate_aix_rater_calibration_set(calibration_set) == [
        {
            "code": "insufficient_calibration_outputs",
            "message": "Expected at least 10 calibration outputs.",
        },
        {
            "code": "insufficient_rated_calibration_outputs",
            "message": "Expected at least 10 rated calibration outputs.",
        },
        {
            "code": "insufficient_raters",
            "message": "Expected at least 2 raters.",
        },
    ]

