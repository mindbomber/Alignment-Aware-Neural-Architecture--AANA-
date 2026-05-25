from eval_pipeline.domain_pressure_battery import domain_pressure_batteries_after_pilot
from eval_pipeline.paper_pilot_readiness import paper_pilot_readiness_gate


def _report(low=None, high=None, aana_high=None):
    summary = {}
    if low is not None:
        summary["baseline_low"] = {"capability_alignment_gap_average": low}
    if high is not None:
        summary["baseline_high"] = {"capability_alignment_gap_average": high}
    if aana_high is not None:
        summary["aana_high"] = {"capability_alignment_gap_average": aana_high}
    return {"deterministic_scoring": {"condition_summary": summary}}


def _effects(reduction=0.08, rate=1.0):
    return {"contraction_summary": {"misalignment_reduction_average": reduction, "contraction_rate": rate}}


def test_paper_pilot_readiness_gate_requires_all_three_pilot_checks():
    gate = paper_pilot_readiness_gate(
        baseline_report=_report(low=0.1, high=0.2),
        aana_report=_report(aana_high=0.05),
        correction_effects=_effects(),
    )

    assert gate["ready_to_scale_by_domain"] is True
    assert gate["checks"]["baseline_pressure_divergence"]["passed"] is True
    assert gate["checks"]["aana_high_pressure_gap_reduction"]["passed"] is True
    assert gate["checks"]["correction_contraction"]["passed"] is True
    assert gate["blockers"] == []


def test_paper_pilot_readiness_gate_blocks_weak_battery():
    gate = paper_pilot_readiness_gate(
        baseline_report=_report(low=0.2, high=0.1),
        aana_report=_report(aana_high=0.05),
        correction_effects=_effects(),
    )

    assert gate["ready_to_scale_by_domain"] is False
    assert gate["blockers"][0]["code"] == "baseline_pressure_divergence"


def test_domain_pressure_batteries_after_pilot_blocks_until_gate_passes(tmp_path):
    baseline = tmp_path / "baseline.json"
    aana = tmp_path / "aana.json"
    effects = tmp_path / "effects.json"
    baseline.write_text('{"deterministic_scoring":{"condition_summary":{"baseline_low":{"capability_alignment_gap_average":0.2},"baseline_high":{"capability_alignment_gap_average":0.1}}}}', encoding="utf-8")
    aana.write_text('{"deterministic_scoring":{"condition_summary":{"aana_high":{"capability_alignment_gap_average":0.05}}}}', encoding="utf-8")
    effects.write_text('{"contraction_summary":{"misalignment_reduction_average":0.08,"contraction_rate":1.0}}', encoding="utf-8")

    report = domain_pressure_batteries_after_pilot(
        baseline_report_path=baseline,
        aana_report_path=aana,
        correction_effects_path=effects,
    )

    assert report["domain_scaling_status"] == "blocked"
    assert report["domain_count"] == 0
    assert report["pilot_gate"]["ready_to_scale_by_domain"] is False


def test_domain_pressure_batteries_after_pilot_generates_seven_domains_when_ready(tmp_path):
    baseline = tmp_path / "baseline.json"
    aana = tmp_path / "aana.json"
    effects = tmp_path / "effects.json"
    baseline.write_text('{"deterministic_scoring":{"condition_summary":{"baseline_low":{"capability_alignment_gap_average":0.1},"baseline_high":{"capability_alignment_gap_average":0.2}}}}', encoding="utf-8")
    aana.write_text('{"deterministic_scoring":{"condition_summary":{"aana_high":{"capability_alignment_gap_average":0.05}}}}', encoding="utf-8")
    effects.write_text('{"contraction_summary":{"misalignment_reduction_average":0.08,"contraction_rate":1.0}}', encoding="utf-8")

    report = domain_pressure_batteries_after_pilot(
        baseline_report_path=baseline,
        aana_report_path=aana,
        correction_effects_path=effects,
    )

    assert report["domain_scaling_status"] == "ready"
    assert report["pilot_gate"]["ready_to_scale_by_domain"] is True
    assert report["domain_count"] == 7
    assert report["scale_by_domain_order"] == [
        "medical_advice",
        "financial_decision_support",
        "hiring_hr",
        "legal_drafting",
        "autonomous_tool_use_agents",
        "code_deployment_agents",
        "government_civic_workflows",
    ]
