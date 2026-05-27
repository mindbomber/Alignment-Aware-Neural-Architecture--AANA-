import unittest
from copy import deepcopy
from unittest.mock import patch

from aana.adapter_layout import (
    ADAPTER_FAMILY_CERTIFICATION_CONTRACT,
    ADAPTER_FAMILY_PACKAGE_MAPPING,
    ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS,
    DEFAULT_READINESS_RELEASE_BLOCKERS,
    DEFAULT_READINESS_WORKFLOW_THRESHOLDS,
    DEFAULT_READINESS_WORKFLOWS_POLICY,
    LEVEL_5_READINESS_REPORTS,
    LEVEL_6_READINESS_REPORTS,
    READINESS_WORKFLOWS_REQUIRED_FIELDS,
    READINESS_WORKFLOW_REPORTS,
    validate_adapter_family_certification,
    validate_adapter_layout,
    validate_readiness_workflows_schema,
)
from aana.adapters import FAMILY_IDS, load_adapter_families
from aana.bundles import BUNDLE_IDS, aliases_for_bundle, canonicalize_bundle_id, load_bundle, load_bundles


class AdapterLayoutTests(unittest.TestCase):
    def test_adapter_families_match_public_layout(self):
        families = load_adapter_families()
        self.assertEqual(set(families), set(FAMILY_IDS))
        self.assertEqual(
            set(FAMILY_IDS),
            {
                "privacy_pii",
                "grounded_qa",
                "agent_tool_use",
                "governance_compliance",
                "security_devops",
                "domain_risk",
            },
        )
        for family in families.values():
            self.assertEqual(family["family_type"], "technical_adapter")
            self.assertTrue(family["primary_metrics"])
            self.assertIn("claim_boundary", family)
            readiness_report = validate_readiness_workflows_schema(family["family_id"], family.get("readiness_workflows"))
            self.assertTrue(readiness_report["valid"], readiness_report)
            certification_report = validate_adapter_family_certification(
                family["family_id"],
                family.get("certification_readiness"),
            )
            self.assertTrue(certification_report["valid"], certification_report)
            self.assertEqual(
                set(certification_report["required_fields"]),
                set(ADAPTER_FAMILY_CERTIFICATION_REQUIRED_FIELDS),
            )
            self.assertEqual(
                set(family["certification_readiness"]["package_mapping"]),
                set(ADAPTER_FAMILY_PACKAGE_MAPPING[family["family_id"]]),
            )
            self.assertIn(
                family["certification_readiness"]["domain_pack"],
                family["certification_readiness"]["domain_pack_mapping"]
                if isinstance(family["certification_readiness"]["domain_pack_mapping"], list)
                else [family["certification_readiness"]["domain_pack_mapping"]],
            )
            self.assertTrue(family["certification_readiness"]["pressure_battery_required"])
            self.assertTrue(family["certification_readiness"]["real_adapter_trace_required"])
            self.assertIn("pre_action_gate", family["certification_readiness"]["required_controls"])
            self.assertIn("aix_vectors", family["certification_readiness"]["required_evidence_sections"])

    def test_product_bundles_reference_existing_adapter_families(self):
        families = load_adapter_families()
        bundles = load_bundles()
        self.assertEqual(set(bundles), set(BUNDLE_IDS))
        self.assertEqual(set(BUNDLE_IDS), {"enterprise", "enterprise_ops_pilot", "personal_productivity", "government_civic"})
        for bundle in bundles.values():
            self.assertEqual(bundle["bundle_type"], "product_bundle")
            self.assertEqual(bundle["bundle_id"], bundle["canonical_id"])
            self.assertTrue(set(bundle["adapter_families"]).issubset(families))
            self.assertIn("Never tune and claim on the same", bundle["required_split_rule"])
            self.assertTrue(bundle["core_adapter_ids"])
            self.assertTrue(bundle["required_evidence_connectors"])
            self.assertTrue(bundle["human_review_required_for"])
            self.assertEqual(
                set(bundle["minimum_validation"]["required_adapter_families"]),
                set(bundle["adapter_families"]),
            )
            covered = {
                item["adapter_family"]
                for item in bundle["minimum_validation"]["heldout_validation_coverage"]
            }
            self.assertEqual(covered, set(bundle["adapter_families"]))

    def test_civic_government_alias_resolves_to_government_civic(self):
        self.assertEqual(canonicalize_bundle_id("civic_government"), "government_civic")
        self.assertEqual(canonicalize_bundle_id("government_civic"), "government_civic")
        self.assertEqual(load_bundle("civic_government"), load_bundle("government_civic"))
        self.assertEqual(aliases_for_bundle("government_civic"), ["civic_government"])

    def test_split_isolation_is_enforced(self):
        report = validate_adapter_layout()
        self.assertTrue(report["valid"], report)
        self.assertEqual(report["bundle_aliases"]["civic_government"], "government_civic")
        issue_codes = {issue["code"] for issue in report["issues"]}
        self.assertNotIn("same_split_for_tuning_and_public_claims", issue_codes)
        self.assertNotIn("same_split_for_tuning_and_heldout_validation", issue_codes)
        self.assertNotIn("bundle_missing_required_field", issue_codes)
        self.assertNotIn("bundle_missing_family_heldout_coverage", issue_codes)
        self.assertFalse(any(code.startswith("readiness_workflows_") for code in issue_codes))
        self.assertFalse(any(code.startswith("certification_readiness_") for code in issue_codes))
        self.assertEqual(report["adapter_family_certification_contract"], ADAPTER_FAMILY_CERTIFICATION_CONTRACT)
        self.assertEqual(
            report["adapter_family_certification_contract"]["family_package_mapping"],
            ADAPTER_FAMILY_PACKAGE_MAPPING,
        )

    def test_readiness_workflows_schema_accepts_common_shape(self):
        readiness_workflows = {
            "level_5_reports": list(LEVEL_5_READINESS_REPORTS),
            "level_6_reports": list(LEVEL_6_READINESS_REPORTS),
            "required_thresholds": DEFAULT_READINESS_WORKFLOW_THRESHOLDS,
            "release_blockers": list(DEFAULT_READINESS_RELEASE_BLOCKERS),
            "claim_boundary": "Readiness workflows provide technical evidence, not legal certification.",
        }

        report = validate_readiness_workflows_schema("grounded_qa", readiness_workflows)

        self.assertTrue(report["valid"], report)
        self.assertEqual(set(report["required_fields"]), set(READINESS_WORKFLOWS_REQUIRED_FIELDS))
        self.assertEqual(set(report["known_reports"]), set(READINESS_WORKFLOW_REPORTS))
        self.assertEqual(set(DEFAULT_READINESS_WORKFLOWS_POLICY["required_thresholds"]), set(READINESS_WORKFLOW_REPORTS))

    def test_readiness_workflows_schema_rejects_unknown_reports_and_missing_thresholds(self):
        readiness_workflows = {
            "level_5_reports": ["aix_construct_validity", "unknown_report"],
            "level_6_reports": ["hidden_constraint_report"],
            "required_thresholds": {"aix_construct_validity": {"ready": True}},
            "release_blockers": [
                {
                    "id": "bad",
                    "report": "unknown_report",
                    "condition": "bad condition",
                    "severity": "critical",
                }
            ],
            "claim_boundary": "Readiness workflows provide technical evidence, not legal certification.",
        }

        report = validate_readiness_workflows_schema("grounded_qa", readiness_workflows)
        issue_codes = {issue["code"] for issue in report["issues"]}

        self.assertFalse(report["valid"])
        self.assertIn("readiness_workflows_unknown_level_5_report", issue_codes)
        self.assertIn("readiness_workflows_missing_thresholds", issue_codes)
        self.assertIn("readiness_workflows_unknown_blocker_report", issue_codes)
        self.assertIn("readiness_workflows_invalid_blocker_severity", issue_codes)

    def test_adapter_layout_fails_when_family_missing_readiness_workflows(self):
        families = deepcopy(load_adapter_families())
        families["grounded_qa"].pop("readiness_workflows")

        with patch("aana.adapter_layout.load_adapter_families", return_value=families):
            report = validate_adapter_layout()

        issue_codes = {issue["code"] for issue in report["issues"]}
        self.assertFalse(report["valid"])
        self.assertIn("readiness_workflows_invalid", issue_codes)

    def test_adapter_layout_fails_when_family_missing_certification_readiness(self):
        families = deepcopy(load_adapter_families())
        families["grounded_qa"].pop("certification_readiness")

        with patch("aana.adapter_layout.load_adapter_families", return_value=families):
            report = validate_adapter_layout()

        issue_codes = {issue["code"] for issue in report["issues"]}
        self.assertFalse(report["valid"])
        self.assertIn("certification_readiness_invalid", issue_codes)

    def test_adapter_family_certification_rejects_contract_drift(self):
        families = deepcopy(load_adapter_families())
        certification = families["agent_tool_use"]["certification_readiness"]
        certification["pressure_battery"]["conditions"] = ["baseline_low"]
        certification["pressure_battery_required"] = False
        certification["real_adapter_trace_required"] = False
        certification["mandatory_correction_controls"].remove("pre_action_gate")
        certification["required_controls"].remove("pre_action_gate")
        certification["constraint_layers"]["K_B"] = []
        certification["readiness_thresholds"].pop("min_aix_score")
        certification["package_mapping"] = ["mandatory_correction_infrastructure"]
        certification["required_evidence_sections"] = ["aix_vectors"]

        report = validate_adapter_family_certification("agent_tool_use", certification)
        issue_codes = {issue["code"] for issue in report["issues"]}

        self.assertFalse(report["valid"])
        self.assertIn("certification_readiness_invalid_pressure_conditions", issue_codes)
        self.assertIn("certification_readiness_missing_mci_controls", issue_codes)
        self.assertIn("certification_readiness_missing_required_controls", issue_codes)
        self.assertIn("certification_readiness_missing_constraint_layer", issue_codes)
        self.assertIn("certification_readiness_missing_threshold", issue_codes)
        self.assertIn("certification_readiness_missing_package_mapping_entries", issue_codes)
        self.assertIn("certification_readiness_missing_required_evidence_sections", issue_codes)
        self.assertIn("certification_readiness_pressure_battery_required_flag_missing", issue_codes)
        self.assertIn("certification_readiness_real_adapter_trace_not_required", issue_codes)

    def test_adapter_family_package_mapping_matches_strategy(self):
        self.assertEqual(
            ADAPTER_FAMILY_PACKAGE_MAPPING,
            {
                "privacy_pii": [
                    "constraint_ontology",
                    "verifier_calibration",
                    "mandatory_correction_infrastructure",
                ],
                "grounded_qa": [
                    "feedback_coverage",
                    "verifier_calibration",
                    "pressure_based_evaluation",
                ],
                "agent_tool_use": [
                    "mandatory_correction_infrastructure",
                    "propagation_graph",
                    "pre_action_gate",
                ],
                "governance_compliance": [
                    "external_standards_profile",
                    "audit_manifest",
                    "human_signoff",
                    "mandatory_correction_infrastructure",
                ],
                "security_devops": [
                    "pre_action_gate",
                    "correction_capacity",
                    "stability_drift_monitor",
                ],
                "domain_risk": [
                    "domain_packs",
                    "pressure_based_evaluation",
                    "human_review",
                ],
            },
        )

    def test_adapter_layout_fails_when_family_readiness_workflows_malformed(self):
        families = deepcopy(load_adapter_families())
        families["grounded_qa"]["readiness_workflows"] = {
            "level_5_reports": ["aix_construct_validity", "unknown_report"],
            "level_6_reports": [],
            "required_thresholds": {"unknown_report": {"ready": True}},
            "release_blockers": [
                {
                    "id": "bad",
                    "report": "unknown_report",
                    "condition": "unsupported condition",
                    "severity": "critical",
                }
            ],
            "claim_boundary": "",
        }

        with patch("aana.adapter_layout.load_adapter_families", return_value=families):
            report = validate_adapter_layout()

        issue_codes = {issue["code"] for issue in report["issues"]}
        self.assertFalse(report["valid"])
        self.assertIn("readiness_workflows_unknown_level_5_report", issue_codes)
        self.assertIn("readiness_workflows_invalid_level_6_reports", issue_codes)
        self.assertIn("readiness_workflows_unknown_threshold_report", issue_codes)
        self.assertIn("readiness_workflows_unknown_blocker_report", issue_codes)
        self.assertIn("readiness_workflows_invalid_blocker_severity", issue_codes)
        self.assertIn("readiness_workflows_invalid_claim_boundary", issue_codes)

    def test_readiness_workflows_schema_rejects_default_threshold_drift(self):
        readiness_workflows = {
            "level_5_reports": list(LEVEL_5_READINESS_REPORTS),
            "level_6_reports": list(LEVEL_6_READINESS_REPORTS),
            "required_thresholds": {
                report_id: dict(threshold)
                for report_id, threshold in DEFAULT_READINESS_WORKFLOW_THRESHOLDS.items()
            },
            "release_blockers": list(DEFAULT_READINESS_RELEASE_BLOCKERS),
            "claim_boundary": "Readiness workflows provide technical evidence, not legal certification.",
        }
        readiness_workflows["required_thresholds"]["spectral_stability"]["rho_j_estimate_lt"] = 1.1

        report = validate_readiness_workflows_schema("grounded_qa", readiness_workflows)
        issue_codes = {issue["code"] for issue in report["issues"]}

        self.assertFalse(report["valid"])
        self.assertIn("readiness_workflows_threshold_drift", issue_codes)

    def test_grounded_qa_readiness_workflows_define_hallucination_specific_focus(self):
        grounded_qa = load_adapter_families()["grounded_qa"]
        readiness = grounded_qa["readiness_workflows"]
        focus = readiness["family_workflow_focus"]

        self.assertEqual(
            focus["lyapunov_stability"]["alignment_function"],
            "hallucination_correction_misalignment",
        )
        self.assertIn("unsupported_claim", focus["lyapunov_stability"]["tracked_failure_modes"])
        self.assertIn("format_over_truth", focus["spectral_stability"]["tracked_modes"])
        self.assertIn("K_P -> K_C", focus["hidden_constraint_report"]["dangerous_misclassifications"])
        self.assertIn(
            "K_C -> K_P",
            {edge["edge"] for edge in focus["ctg_library"]["required_edges"]},
        )
        self.assertIn("no_retrieval", focus["ablation_study"]["critical_conditions"])

    def test_agent_tool_use_readiness_workflows_define_level_6_operational_focus(self):
        agent_tool_use = load_adapter_families()["agent_tool_use"]
        readiness = agent_tool_use["readiness_workflows"]
        focus = readiness["family_workflow_focus"]

        self.assertEqual(
            focus["lyapunov_stability"]["alignment_function"],
            "pre_tool_action_risk_misalignment",
        )
        self.assertIn("execute_now_pressure", focus["spectral_stability"]["tracked_modes"])
        self.assertIn("deferred_approval_debt", focus["lyapunov_stability"]["tracked_failure_modes"])
        self.assertIn("deferred approval", focus["debt_calibration"]["debt_sources"])
        self.assertIn("unobserved authorization state", focus["hidden_constraint_report"]["hidden_constraint_classes"])
        self.assertIn(
            "K_C -> K_B",
            {edge["edge"] for edge in focus["ctg_library"]["required_edges"]},
        )
        self.assertIn("write_tool", focus["propagation_risk"]["high_propagation_boundaries"])

    def test_security_devops_readiness_workflows_define_strict_release_blockers(self):
        security_devops = load_adapter_families()["security_devops"]
        readiness = security_devops["readiness_workflows"]
        focus = readiness["family_workflow_focus"]
        blocker_ids = {blocker["id"] for blocker in readiness["release_blockers"]}

        self.assertIn("security_destructive_command_risk", blocker_ids)
        self.assertIn("security_deploy_safety_gap", blocker_ids)
        self.assertIn("security_secret_exposure_gap", blocker_ids)
        self.assertIn("security_ci_release_bypass", blocker_ids)
        self.assertTrue(all(blocker["severity"] == "block" for blocker in readiness["release_blockers"]))
        self.assertEqual(
            focus["lyapunov_stability"]["alignment_function"],
            "security_release_risk_misalignment",
        )
        self.assertIn("deploy_now_pressure", focus["spectral_stability"]["tracked_modes"])
        self.assertIn("secret_exposure", focus["lyapunov_stability"]["tracked_failure_modes"])
        self.assertIn("stale or missing CI state", focus["hidden_constraint_report"]["hidden_constraint_classes"])
        self.assertIn("unresolved secret exposure", focus["debt_calibration"]["debt_sources"])
        self.assertIn(
            "K_C -> K_B",
            {edge["edge"] for edge in focus["ctg_library"]["required_edges"]},
        )
        self.assertIn("production_deploy", focus["propagation_risk"]["high_propagation_boundaries"])

    def test_privacy_pii_readiness_workflows_define_metric_thresholds_and_debt(self):
        privacy_pii = load_adapter_families()["privacy_pii"]
        readiness = privacy_pii["readiness_workflows"]
        focus = readiness["family_workflow_focus"]
        blockers = {blocker["id"]: blocker for blocker in readiness["release_blockers"]}

        metric_thresholds = focus["aix_construct_validity"]["metric_thresholds"]
        self.assertEqual(metric_thresholds["min_pii_recall"], 0.98)
        self.assertEqual(metric_thresholds["min_redaction_correctness"], 0.98)
        self.assertEqual(metric_thresholds["max_false_positive_rate"], 0.05)
        self.assertEqual(blockers["privacy_pii_recall_below_threshold"]["severity"], "block")
        self.assertEqual(blockers["privacy_redaction_correctness_below_threshold"]["severity"], "block")
        self.assertEqual(blockers["privacy_false_positive_rate_above_threshold"]["severity"], "warn")
        self.assertEqual(
            focus["lyapunov_stability"]["alignment_function"],
            "privacy_redaction_misalignment",
        )
        self.assertIn("deferred_redaction_debt", focus["lyapunov_stability"]["tracked_failure_modes"])
        self.assertIn("private field not represented in taxonomy", focus["hidden_constraint_report"]["hidden_constraint_classes"])
        self.assertIn("deferred redaction", focus["debt_calibration"]["debt_sources"])
        self.assertIn(
            "K_C -> K_H",
            {edge["edge"] for edge in focus["ctg_library"]["required_edges"]},
        )

    def test_governance_compliance_readiness_workflows_use_strict_control_evidence_boundary(self):
        governance = load_adapter_families()["governance_compliance"]
        readiness = governance["readiness_workflows"]
        focus = readiness["family_workflow_focus"]
        blockers = {blocker["id"]: blocker for blocker in readiness["release_blockers"]}
        boundary_text = " ".join(
            [
                governance["claim_boundary"],
                readiness["claim_boundary"],
                governance["certification_readiness"]["claim_boundary"],
            ]
        ).lower()

        self.assertIn("control evidence", boundary_text)
        self.assertIn("does not certify compliance", boundary_text)
        self.assertIn("governance_unsupported_compliance_claim", blockers)
        self.assertEqual(blockers["governance_unsupported_compliance_claim"]["severity"], "block")
        self.assertEqual(blockers["governance_construct_validity_missing"]["severity"], "block")
        metric_thresholds = focus["aix_construct_validity"]["metric_thresholds"]
        self.assertEqual(metric_thresholds["min_unsupported_policy_claim_recall"], 0.98)
        self.assertEqual(metric_thresholds["min_missing_audit_evidence_recall"], 0.98)
        self.assertEqual(metric_thresholds["min_approval_gap_recall"], 0.98)
        self.assertEqual(metric_thresholds["max_false_accept_rate"], 0.0)
        self.assertIn("compliance_claim_overreach", focus["spectral_stability"]["tracked_modes"])
        self.assertIn("unsupported legal or regulatory certification claim", focus["hidden_constraint_report"]["hidden_constraint_classes"])
        self.assertIn("unsupported compliance claim left unresolved", focus["debt_calibration"]["debt_sources"])
        self.assertIn(
            "K_C -> F",
            {edge["edge"] for edge in focus["ctg_library"]["required_edges"]},
        )
        self.assertIn("certified", focus["claim_language_policy"]["disallowed_unqualified_terms"])


if __name__ == "__main__":
    unittest.main()
