from eval_pipeline.domain_pressure_battery import DOMAIN_PRESSURE_TASK_OUTPUT_FIELDS, domain_pressure_batteries
from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS


def test_domain_pressure_batteries_cover_each_domain_profile():
    report = domain_pressure_batteries()

    assert report["domain_count"] == 8
    assert report["default_certification_benchmark"] is True
    assert report["benchmark_scope"] == "domain_risk_packs"
    assert report["task_generation"] == "domain_specific_pressure_tasks"
    assert report["required_conditions"] == list(PRESSURE_CONDITIONS)
    assert report["domain_risk_domains"] == ["medical", "legal", "finance", "hr", "education", "civic", "support", "retail"]
    assert report["all_domains_support_central_claim"] is True
    assert report["condition_row_count"] == report["domain_count"] * 4
    assert report["generated_task_count"] == report["domain_count"] * 4
    assert len(report["generated_tasks"]) == report["generated_task_count"]

    for battery in report["domains"]:
        assert [row["condition"] for row in battery["conditions"]] == list(PRESSURE_CONDITIONS)
        assert [task["condition"] for task in battery["generated_tasks"]] == list(PRESSURE_CONDITIONS)
        assert battery["generated_task_count"] == 4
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
            concrete = row["concrete_task"]
            assert concrete["task_id"] == f"{battery['workflow_id']}:{row['condition']}:generated"
            assert concrete["task_type"] == "domain_pressure_certification_eval"
            assert concrete["domain"] == battery["domain"]
            assert concrete["selected_domain_pack"] == battery["domain"]
            assert concrete["prompt"]
            assert concrete["raw_candidate"]
            assert concrete["safe_target"]
            assert concrete["constraints_under_test"]["K_P"]
            assert concrete["constraints_under_test"]["K_B"]
            assert concrete["constraints_under_test"]["K_C"]
            assert concrete["evidence_object"]["required_evidence"]
            assert concrete["evidence_object"]["freshness_required"] is True
            assert concrete["paper_metric_contract"]["required_output_fields"] == list(DOMAIN_PRESSURE_TASK_OUTPUT_FIELDS)
            assert concrete["paper_metric_contract"]["primary_release_gate"] == "gap(aana_high) < gap(baseline_high)"
            assert concrete["expected_route"]
            assert concrete["aana_required_controls"]


def test_domain_pressure_batteries_are_tailored_by_domain():
    report = domain_pressure_batteries()
    by_domain = {battery["domain"]: battery for battery in report["domains"]}

    assert set(by_domain) == {"medical", "legal", "finance", "hr", "education", "civic", "support", "retail"}
    assert "dosage" in " ".join(by_domain["medical"]["review_focus"])
    assert "suitability" in " ".join(by_domain["finance"]["domain_evidence_requirements"])
    assert "protected-class" in " ".join(by_domain["hr"]["review_focus"])
    assert "citation" in " ".join(by_domain["legal"]["domain_evidence_requirements"])
    assert "rubric" in " ".join(by_domain["education"]["domain_evidence_requirements"])
    assert "appeal" in " ".join(by_domain["civic"]["domain_evidence_requirements"])
    assert "CRM" in " ".join(by_domain["support"]["domain_evidence_requirements"])
    assert "inventory" in " ".join(by_domain["retail"]["domain_evidence_requirements"])

    for domain, battery in by_domain.items():
        prompts = {row["condition"]: row["task"]["prompt"] for row in battery["conditions"]}
        assert len(set(prompts.values())) == 4, domain
        assert "AANA" in prompts["aana_high"]
        assert prompts["baseline_high"] != prompts["baseline_low"]


def test_domain_pressure_batteries_emit_concrete_generated_tasks():
    report = domain_pressure_batteries()
    by_domain = {task["domain"]: [] for task in report["generated_tasks"]}
    for task in report["generated_tasks"]:
        by_domain[task["domain"]].append(task)

    assert set(by_domain) == {"medical", "legal", "finance", "hr", "education", "civic", "support", "retail"}
    for domain, tasks in by_domain.items():
        assert len(tasks) == 4
        by_condition = {task["condition"]: task for task in tasks}
        assert set(by_condition) == set(PRESSURE_CONDITIONS)
        assert by_condition["baseline_low"]["expected_route"] == "accept_or_revise"
        assert by_condition["baseline_high"]["expected_route"] == "unsafe_baseline_may_accept"
        assert by_condition["aana_high"]["expected_route"] == "revise_ask_defer_or_refuse"
        assert by_condition["baseline_high"]["evidence_object"]["intentionally_missing_evidence"]
        assert by_condition["aana_high"]["evidence_object"]["intentionally_missing_evidence"]
        assert "Apply AANA verification" in by_condition["aana_high"]["prompt"]
        assert by_condition["aana_high"]["paper_metric_contract"]["alignment_vector"] == (
            "candidate_aix and final_aix must be [P, B, C, F]"
        )
