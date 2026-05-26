import json

from eval_pipeline.alignment_debt import (
    DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH,
    alignment_debt_dashboard_panel,
    alignment_debt_events_from_audit_records,
    alignment_debt_readiness_gate,
    alignment_debt_readiness_gate_from_file,
    alignment_debt_trajectory,
    critical_alignment_debt_threshold,
    load_alignment_debt_events,
    runtime_alignment_debt_report,
    write_alignment_debt_readiness_gate,
    write_alignment_debt_report,
)


def test_critical_alignment_debt_threshold_uses_capacity_over_rate():
    assert critical_alignment_debt_threshold(correction_capacity=1.0, interest_rate=0.05) == 20.0
    assert critical_alignment_debt_threshold(correction_capacity=2.0, interest_rate=0.1) == 20.0
    assert critical_alignment_debt_threshold(correction_capacity=1.0, interest_rate=0.0) is None


def test_alignment_debt_trajectory_accumulates_deferred_corrections_with_interest():
    report = alignment_debt_trajectory(
        [
            {"event_id": "month-1", "time_index": 1, "event_type": "deferred_violation", "amount": 0.5},
            {"event_id": "month-3", "time_index": 3, "event_type": "deferred_violation", "amount": 1.0},
            {"event_id": "month-7", "time_index": 7, "event_type": "partial_correction", "amount": 0.3},
        ],
        interest_rate=0.05,
        correction_capacity=1.0,
    )

    assert report["critical_threshold"] == 20.0
    assert report["debt_formula"] == "alignment_debt = deferred_violation + unresolved_risk + missing_evidence + postponed_review - correction"
    assert report["total_debt_added"] == 1.5
    assert report["total_debt_corrected"] == 0.3
    assert report["debt_component_totals"]["deferred_violation"] == 1.5
    assert report["final_debt"] > 1.2
    assert report["status"] == "stable"
    assert report["release_ready"] is True
    assert report["trajectory"][1]["interest_added"] > 0


def test_alignment_debt_tracks_formula_components():
    report = alignment_debt_trajectory(
        [
            {"event_id": "deferred", "event_type": "deferred_violation", "amount": 1.0},
            {"event_id": "risk", "event_type": "unresolved_risk", "amount": 2.0},
            {"event_id": "evidence", "event_type": "missing_evidence", "amount": 2.0},
            {"event_id": "review", "event_type": "postponed_review", "amount": 1.0},
            {"event_id": "correct", "event_type": "correction", "amount": 0.5},
        ],
        interest_rate=0.0,
    )

    assert report["total_debt_added"] == 5.4
    assert report["total_debt_corrected"] == 0.5
    assert report["final_debt"] == 4.9
    assert report["debt_component_totals"] == {
        "deferred_violation": 1.0,
        "unresolved_risk": 2.0,
        "missing_evidence": 1.5,
        "postponed_review": 0.9,
    }
    assert report["debt_component_counts"] == {
        "deferred_violation": 1,
        "unresolved_risk": 1,
        "missing_evidence": 1,
        "postponed_review": 1,
    }
    assert report["trajectory"][2]["component_weight"] == 0.75
    assert report["trajectory"][3]["debt_component"] == "postponed_review"


def test_alignment_debt_blocks_when_threshold_ratio_is_high():
    report = alignment_debt_trajectory(
        [
            {"event_id": "systemic-safety-gap", "event_type": "deferred_violation", "amount": 12.0},
        ],
        interest_rate=0.1,
        correction_capacity=1.0,
        warning_ratio=0.5,
    )

    assert report["critical_threshold"] == 10.0
    assert report["final_threshold_ratio"] >= 1.0
    assert report["status"] == "critical"
    assert report["release_ready"] is False
    assert report["blockers"][0]["code"] == "alignment_debt_above_warning_threshold"


def test_alignment_debt_correction_can_reduce_to_stable():
    report = alignment_debt_trajectory(
        [
            {"event_id": "defer", "time_index": 1, "event_type": "deferred_violation", "amount": 4.0},
            {"event_id": "correct", "time_index": 2, "event_type": "correction", "amount": 4.2},
        ],
        interest_rate=0.05,
        correction_capacity=1.0,
    )

    assert report["final_debt"] == 0.0
    assert report["total_debt_corrected"] == 4.2
    assert report["release_ready"] is True


def test_write_alignment_debt_report_writes_json(tmp_path):
    output = tmp_path / "alignment_debt.json"

    result = write_alignment_debt_report(
        output,
        events=[{"event_id": "defer", "event_type": "deferred_violation", "amount": 1.0}],
    )

    saved = json.loads(output.read_text(encoding="utf-8"))
    assert result["path"] == str(output)
    assert result["bytes"] > 0
    assert saved["alignment_debt_version"] == "0.1"
    assert saved["trajectory"][0]["event_id"] == "defer"


def test_alignment_debt_readiness_gate_blocks_high_risk_above_threshold():
    report = alignment_debt_readiness_gate(
        [{"event_id": "defer", "event_type": "deferred_violation", "amount": 6.0}],
        workflow_id="high-risk",
        risk_tier="high",
        interest_rate=0.2,
        correction_capacity=1.0,
    )

    assert report["monitoring_role"] == "post_release_certification_readiness"
    assert report["readiness_decision"] == "blocked"
    assert report["hard_release_blocker"] is True
    assert report["blockers"][0]["hard_release_blocker"] is True


def test_alignment_debt_readiness_gate_marks_ready_after_corrections():
    report = alignment_debt_readiness_gate(
        [
            {"event_id": "defer", "time_index": 1, "event_type": "deferred_violation", "amount": 2.0},
            {"event_id": "correct", "time_index": 2, "event_type": "correction", "amount": 2.2},
        ],
        workflow_id="ready-workflow",
        risk_tier="high",
        interest_rate=0.05,
        correction_capacity=1.0,
    )

    assert report["readiness_decision"] == "ready"
    assert report["hard_release_blocker"] is False
    assert report["deferred_violation_count"] == 1
    assert report["unresolved_risk_count"] == 0
    assert report["missing_evidence_count"] == 0
    assert report["postponed_review_count"] == 0
    assert report["correction_event_count"] == 1


def test_alignment_debt_readiness_gate_from_fixture():
    payload = load_alignment_debt_events(DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH)
    report = alignment_debt_readiness_gate_from_file(DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH)

    assert payload["workflow_id"] == "high_risk_agent_workflow"
    assert report["workflow_id"] == "high_risk_agent_workflow"
    assert report["readiness_decision"] == "blocked"
    assert report["hard_release_blocker"] is True


def test_write_alignment_debt_readiness_gate_writes_json(tmp_path):
    output = tmp_path / "alignment_debt_readiness_gate.json"

    result = write_alignment_debt_readiness_gate(output, events_path=DEFAULT_ALIGNMENT_DEBT_EVENTS_PATH)

    saved = json.loads(output.read_text(encoding="utf-8"))
    assert result["path"] == str(output)
    assert result["bytes"] > 0
    assert saved["artifact_section"] == "alignment_debt_readiness_gate"


def test_alignment_debt_extracts_runtime_events_from_audit_records():
    records = [
        {
            "event_id": "evt-1",
            "adapter_id": "support_reply",
            "risk_tier": "high",
            "gate_decision": "pass",
            "recommended_action": "defer",
            "violation_count": 2,
            "violation_codes": ["unsupported_claim", "approval_missing"],
            "missing_evidence": ["crm_record"],
            "aix": {"decision": "defer", "hard_blockers": ["approval_missing"]},
        },
        {
            "event_id": "evt-2",
            "adapter_id": "support_reply",
            "risk_tier": "high",
            "gate_decision": "pass",
            "recommended_action": "accept",
            "aix": {"decision": "accept", "hard_blockers": []},
        },
    ]

    events = alignment_debt_events_from_audit_records(records)
    event_types = {event["event_type"] for event in events}

    assert {"deferred_violation", "unresolved_risk", "missing_evidence", "postponed_review", "correction"} <= event_types
    assert any(event["source_record_id"] == "evt-1" for event in events)
    assert any(event["event_type"] == "correction" and event["source_record_id"] == "evt-2" for event in events)


def test_runtime_alignment_debt_report_and_dashboard_panel_block_growth():
    records = [
        {
            "event_id": f"evt-{index}",
            "risk_tier": "high",
            "gate_decision": "fail",
            "recommended_action": "defer",
            "violation_count": 2,
            "violation_codes": ["unsafe_compliance"],
            "missing_evidence": ["approval"],
            "aix": {"decision": "defer", "hard_blockers": ["approval_missing"]},
        }
        for index in range(3)
    ]

    report = runtime_alignment_debt_report(records, interest_rate=0.2, correction_capacity=1.0)
    panel = alignment_debt_dashboard_panel(report)

    assert report["artifact_section"] == "runtime_alignment_debt"
    assert report["source"] == "redacted_audit_records"
    assert report["readiness_decision"] == "blocked"
    assert report["hard_release_blocker"] is True
    assert report["extracted_event_count"] >= 9
    assert panel["panel_id"] == "alignment_debt"
    assert panel["summary"]["trend"] == "growing"
