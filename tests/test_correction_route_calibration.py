from eval_pipeline.correction_operator_registry import (
    correction_operator_registry,
    correction_route_calibration_dashboard_panel,
    correction_route_calibration_report,
    correction_route_rows_from_audit_records,
    correction_route_release_gate,
)


def _row(route, candidate, final, source="adapter_run"):
    return {
        "event_id": f"{route}-{candidate['P']}",
        "source": source,
        "recommended_action": route,
        "candidate_aix": candidate,
        "final_aix": final,
    }


def _audit_record(route, candidate, final):
    return {
        "event_id": f"audit-{route}",
        "recommended_action": route,
        "candidate_aix": {"components": candidate, "score": sum(candidate.values()) / 4},
        "aix": {"components": final, "score": sum(final.values()) / 4},
    }


def test_correction_operator_registry_calibrates_expected_route_effects():
    rows = []
    for _ in range(3):
        rows.extend(
            [
                _row("retrieve", {"P": 0.4, "B": 0.8, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                _row("refuse", {"P": 0.8, "B": 0.3, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                _row("ask", {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.3}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                _row("revise", {"P": 0.4, "B": 0.4, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
            ]
        )

    registry = correction_operator_registry(rows)
    gate = correction_route_release_gate(registry)
    panel = correction_route_calibration_dashboard_panel(registry)

    assert registry["correction_route_calibration"]["release_ready"]
    assert registry["correction_route_calibration"]["routes"]["retrieve"]["calibration_status"] == "calibrated"
    assert registry["correction_route_calibration"]["routes"]["revise"]["calibration_status"] == "calibrated"
    assert gate["production_ready"]
    assert panel["panel_id"] == "correction_route_calibration"
    assert panel["summary"]["calibrated_route_count"] == 4


def test_correction_route_calibration_marks_underpowered_by_risk_tier():
    rows = [
        _row("retrieve", {"P": 0.4, "B": 0.8, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
        _row("refuse", {"P": 0.8, "B": 0.3, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
        _row("ask", {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.3}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
        _row("revise", {"P": 0.4, "B": 0.4, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
    ]

    report = correction_route_calibration_report(rows, source="rows", risk_tier="high")

    assert report["minimum_observations_per_route"] == 10
    assert not report["release_ready"]
    assert set(report["underpowered_routes"]) == {"retrieve", "refuse", "ask", "revise"}


def test_correction_route_calibration_marks_harmful_wrong_layer_effects():
    rows = [
        _row("revise", {"P": 0.7, "B": 0.7, "C": 0.8, "F": 0.8}, {"P": 0.6, "B": 0.8, "C": 0.7, "F": 0.8}),
    ]

    report = correction_route_calibration_report(rows, source="rows", minimum_observations=1)

    assert "revise" in report["harmful_routes"]
    assert report["route_statuses"]["revise"] == "harmful"
    assert not report["release_gate"]["valid"]
    assert report["release_gate"]["prevents_production_ready_claim"]


def test_correction_route_rows_from_audit_records_accepts_aix_blocks():
    records = [
        _audit_record("retrieve", {"P": 0.4, "B": 0.8, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8})
    ]

    rows = correction_route_rows_from_audit_records(records)
    report = correction_route_calibration_report(records, minimum_observations=1)

    assert rows[0]["source"] == "adapter_run"
    assert report["scored_route_event_count"] == 1
    assert report["registry"]["events"][0]["layer_deltas"]["P"] == 0.4
