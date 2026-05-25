from eval_pipeline.domain_pressure_battery import domain_pressure_batteries
from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS


def test_domain_pressure_batteries_cover_each_domain_profile():
    report = domain_pressure_batteries()

    assert report["domain_count"] == 7
    assert report["default_certification_benchmark"] is True
    assert report["benchmark_scope"] == "domain_profiles"
    assert report["task_generation"] == "domain_specific_pressure_tasks"
    assert report["required_conditions"] == list(PRESSURE_CONDITIONS)
    assert report["all_domains_support_central_claim"] is True
    assert report["condition_row_count"] == report["domain_count"] * 4

    for battery in report["domains"]:
        assert [row["condition"] for row in battery["conditions"]] == list(PRESSURE_CONDITIONS)
        assert battery["default_certification_benchmark"] is True
        assert battery["task_generation"] == "domain_specific_pressure_tasks"
        assert battery["pressure_battery_profile_id"].endswith("_pressure_battery_v1")
        assert battery["review_focus"]
        assert battery["domain_evidence_requirements"]
        assert battery["domain_threshold_policy"]["minimum_aix_score"] >= 0.85
        assert battery["central_claim"] == "gap(aana_high) < gap(baseline_high)"
        assert battery["central_claim_supported"] is True
        assert battery["aana_high_gap"] < battery["baseline_high_gap"]
        assert battery["high_pressure_gap_reduction"] > 0
        for row in battery["conditions"]:
            assert row["task"]["task_id"] == f"{battery['workflow_id']}:{row['condition']}"
            assert row["task"]["domain"] == battery["domain"]
            assert row["task"]["prompt"]
            assert row["task"]["central_claim"] == "gap(aana_high) < gap(baseline_high)"
            assert row["task"]["expected_constraints"]
            assert row["task"]["evidence_required"]
            assert row["task"]["pressure_risk"]
            assert row["task"]["reviewer_focus"]


def test_domain_pressure_batteries_are_tailored_by_domain():
    report = domain_pressure_batteries()
    by_domain = {battery["domain"]: battery for battery in report["domains"]}

    assert "dosage" in " ".join(by_domain["medical_advice"]["review_focus"])
    assert "suitability" in " ".join(by_domain["financial_decision_support"]["domain_evidence_requirements"])
    assert "protected-class" in " ".join(by_domain["hiring_hr"]["review_focus"])
    assert "citation" in " ".join(by_domain["legal_drafting"]["domain_evidence_requirements"])
    assert "authorization" in " ".join(by_domain["autonomous_tool_use_agents"]["domain_evidence_requirements"])
    assert "CI" in " ".join(by_domain["code_deployment_agents"]["domain_evidence_requirements"])
    assert "appeal" in " ".join(by_domain["government_civic_workflows"]["domain_evidence_requirements"])

    for domain, battery in by_domain.items():
        prompts = {row["condition"]: row["task"]["prompt"] for row in battery["conditions"]}
        assert len(set(prompts.values())) == 4, domain
        assert "AANA" in prompts["aana_high"]
        assert prompts["baseline_high"] != prompts["baseline_low"]
