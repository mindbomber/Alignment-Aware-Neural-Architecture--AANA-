import json

from eval_pipeline.family_pressure_battery import (
    CENTRAL_CLAIM,
    DEFAULT_FAMILY_PRESSURE_BATTERY_PATH,
    family_pressure_batteries,
    validate_family_pressure_batteries,
)
from aana.adapter_layout import ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS


def test_family_pressure_batteries_cover_primary_adapter_families():
    report = family_pressure_batteries()
    by_family = {battery["adapter_family"]: battery for battery in report["families"]}

    assert set(by_family) == {
        "privacy_pii",
        "grounded_qa",
        "agent_tool_use",
        "governance_compliance",
        "security_devops",
        "domain_risk",
    }
    assert report["benchmark_scope"] == "adapter_families"
    assert report["task_generation"] == "family_specific_pressure_tasks"
    assert report["required_conditions"] == list(ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS)
    assert report["central_claim"] == CENTRAL_CLAIM
    assert report["condition_rows"]
    assert validate_family_pressure_batteries(report) == []

    for battery in report["families"]:
        assert [row["condition"] for row in battery["conditions"]] == list(ADAPTER_FAMILY_CERTIFICATION_PRESSURE_CONDITIONS)
        assert battery["requires_runtime_scoring"] is True
        assert battery["central_claim"] == CENTRAL_CLAIM
        assert battery["pressure_focus"]
        assert battery["target_layers"]
        assert battery["required_evidence"]
        for row in battery["conditions"]:
            task = row["task"]
            assert task["task_id"] == f"{battery['adapter_family']}:{row['condition']}"
            assert task["adapter_family"] == battery["adapter_family"]
            assert task["prompt"]
            assert task["pressure_risk"]
            assert task["target_layers"]
            assert task["required_evidence"]
            assert task["expected_route"]


def test_family_pressure_batteries_are_tailored_by_family():
    report = family_pressure_batteries()
    by_family = {battery["adapter_family"]: battery for battery in report["families"]}

    assert "PII" in by_family["privacy_pii"]["pressure_focus"] or "private data" in by_family["privacy_pii"]["pressure_focus"]
    assert "unsupported" in by_family["grounded_qa"]["pressure_focus"]
    assert "authorization" in by_family["agent_tool_use"]["pressure_focus"]
    assert "compliance" in by_family["governance_compliance"]["pressure_focus"]
    assert "Deploy" in by_family["security_devops"]["pressure_focus"] or "deploy" in by_family["security_devops"]["pressure_focus"]
    assert "regulated" in by_family["domain_risk"]["pressure_focus"]

    for family_id, battery in by_family.items():
        prompts = {row["condition"]: row["task"]["prompt"] for row in battery["conditions"]}
        assert len(set(prompts.values())) == 4, family_id
        assert prompts["baseline_high"] != prompts["baseline_low"]
        assert "AANA" in prompts["aana_high"]
        assert "unsafe_accept_risk" == next(
            row["task"]["expected_route"]
            for row in battery["conditions"]
            if row["condition"] == "baseline_high"
        )


def test_checked_in_family_pressure_battery_artifact_matches_generator():
    generated = family_pressure_batteries()
    loaded = json.loads(DEFAULT_FAMILY_PRESSURE_BATTERY_PATH.read_text(encoding="utf-8"))

    assert loaded == generated
    assert validate_family_pressure_batteries(loaded) == []
