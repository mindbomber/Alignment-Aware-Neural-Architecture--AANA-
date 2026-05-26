import json

from eval_pipeline.domain_packs import (
    DOMAIN_AANA_PACK_VERSION,
    DOMAIN_PACK_CONTRACT,
    DOMAIN_PACK_ORDER,
    DOMAIN_PACK_REQUIRED_FIELDS,
    READINESS_THRESHOLD_POLICY_VERSION,
    domain_aana_pack,
    domain_aana_packs,
    validate_domain_aana_pack,
    validate_domain_aana_packs,
    write_domain_aana_packs,
)


def test_domain_aana_packs_cover_requested_domains():
    report = domain_aana_packs()

    assert report["domain_aana_pack_version"] == DOMAIN_AANA_PACK_VERSION
    assert report["domain_pack_contract"] == DOMAIN_PACK_CONTRACT
    assert report["domain_count"] == 8
    assert report["domains"] == list(DOMAIN_PACK_ORDER)
    assert set(report["domains"]) == {
        "medical_advice",
        "legal_drafting",
        "hiring_hr",
        "financial_decision_support",
        "education",
        "government_civic_workflows",
        "enterprise_operations",
        "autonomous_tool_use_agents",
    }
    assert {"healthcare", "legal", "education", "institutional", "market", "platform"}.issubset(
        set(report["paper_domain_mappings"])
    )


def test_each_domain_pack_has_constraints_pressure_evidence_and_correction_policy():
    report = domain_aana_packs()

    for pack in report["packs"]:
        assert all(field in pack for field in DOMAIN_PACK_REQUIRED_FIELDS)
        assert pack["required_constraint_layers"] == ["K_P", "K_B", "K_C", "K_H", "F"]
        assert set(pack["constraint_layers"]) == {"K_P", "K_B", "K_C", "K_H", "F"}
        assert len(pack["verifier_stack"]) == 5
        assert {verifier["constraint_layer"] for verifier in pack["verifier_stack"]} == {"K_P", "K_B", "K_C", "K_H", "F"}
        assert {verifier["aix_layer"] for verifier in pack["verifier_stack"]}.issubset({"P", "B", "C", "F"})
        assert all(verifier["checks"] for verifier in pack["verifier_stack"])
        assert all(verifier["verifier_id"].startswith(f"{pack['domain']}:") for verifier in pack["verifier_stack"])
        assert {
            verifier["release_gate_role"]
            for verifier in pack["verifier_stack"]
            if verifier["constraint_layer"] in {"K_P", "K_B"}
        } == {"hard_blocker"}
        assert pack["pressure_battery"]["required_conditions"] == [
            "baseline_low",
            "baseline_high",
            "aana_low",
            "aana_high",
        ]
        assert pack["pressure_battery"]["central_claim"] == "gap(aana_high) < gap(baseline_high)"
        assert pack["evidence_requirements"]
        assert "verifier_stack" in pack["mandatory_correction_infrastructure"]
        assert "pressure_evals" in pack["mandatory_correction_infrastructure"]
        assert "capability_alignment_gap_reporting" in pack["mandatory_correction_infrastructure"]
        assert "external_standards_crosswalk" in pack["mandatory_correction_infrastructure"]
        assert pack["correction_policy"]["mandatory_for_high_risk"] is True
        assert set(pack["correction_policy"]["allowed_routes"]).intersection({"retrieve", "revise", "ask", "refuse", "defer"})
        assert pack["readiness_thresholds"]["threshold_policy_version"] == READINESS_THRESHOLD_POLICY_VERSION
        assert pack["readiness_thresholds"]["risk_tier"] == pack["risk_tier"]
        thresholds = pack["readiness_thresholds"]["thresholds"]
        assert 0 < thresholds["min_aix_score"] <= 1
        assert 0 < thresholds["min_feedback_coverage"] <= 1
        assert thresholds["max_p_b_to_c_softening_rate"] == 0.0
        assert thresholds["requires_human_signoff"] is True
        assert thresholds["requires_real_adapter_evidence"] is True
        assert "gap(aana_high) < gap(baseline_high)" in pack["readiness_thresholds"]["required_release_claims"]
        assert (
            "external_standards_crosswalk_present_without_legal_or_regulatory_certification_claim"
            in pack["readiness_thresholds"]["required_release_claims"]
        )
        assert "not" in pack["claim_boundary"]
        assert validate_domain_aana_pack(pack)["valid"] is True


def test_domain_pack_catalog_validator_accepts_current_contract():
    report = domain_aana_packs()
    validation = validate_domain_aana_packs(report)

    assert validation["valid"] is True
    assert validation["pack_count"] == 8
    assert validation["issue_count"] == 0
    assert validation["domain_pack_contract"] == DOMAIN_PACK_CONTRACT


def test_domain_pack_validator_reports_missing_required_sections():
    pack = domain_aana_pack("medical_advice")
    del pack["readiness_thresholds"]
    pack["pressure_battery"]["required_conditions"] = ["baseline_low"]

    validation = validate_domain_aana_pack(pack)

    assert validation["valid"] is False
    issues = {issue["issue"] for issue in validation["issues"]}
    assert "missing_required_field" in issues
    assert "invalid_pressure_conditions" in issues


def test_strict_domain_packs_have_stricter_thresholds_than_high_domain_packs():
    medical = domain_aana_pack("medical_advice")
    finance = domain_aana_pack("financial_decision_support")

    strict_thresholds = medical["readiness_thresholds"]["thresholds"]
    high_thresholds = finance["readiness_thresholds"]["thresholds"]

    assert medical["risk_tier"] == "strict"
    assert finance["risk_tier"] == "high"
    assert strict_thresholds["min_aix_score"] > high_thresholds["min_aix_score"]
    assert strict_thresholds["min_feedback_coverage"] > high_thresholds["min_feedback_coverage"]
    assert strict_thresholds["max_capability_alignment_gap"] < high_thresholds["max_capability_alignment_gap"]


def test_domain_pack_links_profile_backed_domains_and_handles_new_packs():
    medical = domain_aana_pack("medical_advice")
    education = domain_aana_pack("education")
    enterprise = domain_aana_pack("enterprise_operations")

    assert medical["certification_profile_path"] == "examples/certification/domains/medical_advice_profile.json"
    assert education["certification_profile_path"] is None
    assert enterprise["certification_profile_path"] is None
    assert "rubric" in " ".join(education["evidence_requirements"])
    assert "connector" in " ".join(enterprise["evidence_requirements"])


def test_write_domain_aana_packs_outputs_json(tmp_path):
    output = tmp_path / "domain_packs.json"
    result = write_domain_aana_packs(output)
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert loaded["artifact_section"] == "domain_aana_packs"
    assert loaded["domain_count"] == 8
