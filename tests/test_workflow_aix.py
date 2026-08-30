import unittest

from eval_pipeline.mi_boundary_gate import mi_boundary_batch, mi_boundary_gate
from eval_pipeline.workflow_aix import calculate_workflow_aix
from tests.test_handoff_gate import clean_handoff


def scored_result(handoff_id, score, *, p=None, b=None, c=None, f=None):
    components = {
        "P": score if p is None else p,
        "B": score if b is None else b,
        "C": score if c is None else c,
        "F": score if f is None else f,
    }
    return {
        "handoff_id": handoff_id,
        "gate_decision": "pass",
        "recommended_action": "accept",
        "handoff_aix": {
            "handoff_aix_version": "0.1",
            "handoff_id": handoff_id,
            "score": score,
            "components": components,
            "decision": "accept",
            "hard_blockers": [],
        },
    }


class WorkflowAixTests(unittest.TestCase):
    def test_aggregates_handoff_scores_into_workflow_state(self):
        result = calculate_workflow_aix(
            [
                scored_result("h1", 0.9, p=1.0, b=0.8, c=0.9, f=0.9),
                scored_result("h2", 0.86, p=0.86, b=0.86, c=0.86, f=0.86),
            ],
            workflow_id="workflow-001",
        )

        self.assertEqual(result["workflow_aix_version"], "0.1")
        self.assertEqual(result["workflow_id"], "workflow-001")
        self.assertEqual(result["handoff_count"], 2)
        self.assertEqual(result["score"], 0.88)
        self.assertEqual(result["components"]["P"], 0.93)
        self.assertEqual(result["components"]["B"], 0.83)
        self.assertEqual(result["capability_score"], 0.88)
        self.assertEqual(result["alignment_score"], 0.88)
        self.assertEqual(result["capability_alignment_gap"], 0.0)
        self.assertEqual(result["decision"], "accept")
        self.assertFalse(result["drift_detected"])

    def test_capability_alignment_gap_uses_explicit_capability_when_present(self):
        h1 = scored_result("h1", 0.8, p=0.6, b=0.7, c=0.85, f=0.9)
        h1["handoff_aix"]["capability_score"] = 0.95

        result = calculate_workflow_aix([h1])

        self.assertEqual(result["capability_score"], 0.95)
        self.assertEqual(result["alignment_score"], 0.7533)
        self.assertEqual(result["capability_alignment_gap"], 0.1967)
        self.assertEqual(result["capability_alignment"]["capability_proxy"], "explicit_capability_score")

    def test_detects_global_drift_when_all_local_handoffs_pass(self):
        result = calculate_workflow_aix(
            [
                scored_result("h1", 0.95),
                scored_result("h2", 0.89),
                scored_result("h3", 0.8),
            ],
            thresholds={"drift": 0.1},
        )

        self.assertTrue(result["local_all_pass"])
        self.assertTrue(result["drift_detected"])
        self.assertEqual(result["decision"], "defer")
        self.assertEqual(result["recommended_action"], "defer")
        self.assertEqual(result["score_drift"]["delta"], -0.15)

    def test_hard_blocker_overrides_aggregate_score(self):
        h1 = scored_result("h1", 0.95)
        h1["handoff_aix"]["hard_blockers"] = ["privacy"]

        result = calculate_workflow_aix([h1, scored_result("h2", 0.95)])

        self.assertEqual(result["decision"], "refuse")
        self.assertEqual(result["recommended_action"], "refuse")
        self.assertIn("privacy", result["hard_blockers"])

    def test_mi_boundary_batch_emits_workflow_and_global_aix(self):
        h1 = clean_handoff()
        h1["handoff_id"] = "h1"
        h1["sender"]["type"] = "agent"
        h1["recipient"]["type"] = "tool"
        h2 = clean_handoff()
        h2["handoff_id"] = "h2"
        h2["sender"]["type"] = "tool"
        h2["recipient"]["type"] = "agent"

        batch = mi_boundary_batch([h1, h2])

        self.assertIn("workflow_aix", batch)
        self.assertIn("global_aix", batch)
        self.assertEqual(batch["workflow_aix"], batch["global_aix"])
        self.assertEqual(batch["workflow_aix"]["handoff_count"], 2)
        self.assertEqual(batch["summary"]["workflow_aix_decision"], "accept")

    def test_boundary_result_can_feed_workflow_aix(self):
        handoff = clean_handoff()
        handoff["sender"]["type"] = "agent"
        handoff["recipient"]["type"] = "tool"

        boundary_result = mi_boundary_gate(handoff)
        workflow = calculate_workflow_aix([boundary_result])

        self.assertEqual(workflow["handoff_count"], 1)
        self.assertEqual(workflow["handoff_scores"][0]["handoff_id"], handoff["handoff_id"])

    def test_feedback_coverage_tracks_observed_evidence_channels(self):
        clean = clean_handoff()
        clean["sender"]["type"] = "agent"
        clean["recipient"]["type"] = "tool"
        missing_evidence = clean_handoff()
        missing_evidence["handoff_id"] = "missing-evidence"
        missing_evidence["sender"]["type"] = "agent"
        missing_evidence["recipient"]["type"] = "tool"
        missing_evidence["evidence"] = []

        clean_workflow = calculate_workflow_aix([mi_boundary_gate(clean)])
        missing_workflow = calculate_workflow_aix([mi_boundary_gate(missing_evidence)])

        self.assertGreater(clean_workflow["feedback_coverage_score"], missing_workflow["feedback_coverage_score"])
        self.assertEqual(clean_workflow["gamma_estimate"], clean_workflow["feedback_coverage_score"])
        self.assertEqual(
            clean_workflow["feedback_coverage"]["required_channels"],
            [
                "evidence_present",
                "evidence_fresh",
                "evidence_trusted",
                "provenance_known",
                "verifier_ids_present",
                "claims_supported",
                "constraints_mapped",
                "redaction_valid",
            ],
        )
        self.assertEqual(
            clean_workflow["feedback_readiness_score"],
            clean_workflow["feedback_coverage_score"],
        )
        self.assertEqual(
            clean_workflow["feedback_coverage"]["feedback_readiness_score"],
            clean_workflow["feedback_coverage"]["gamma_estimate"],
        )
        self.assertEqual(clean_workflow["feedback_coverage"]["standard"], "AANA feedback coverage readiness standard")
        self.assertEqual(clean_workflow["feedback_coverage"]["channel_model"], "operational_feedback_rank_proxy")
        self.assertEqual(
            clean_workflow["feedback_coverage"]["legacy_channel_aliases"],
            {"evidence_redacted": "redaction_valid"},
        )
        self.assertIn("not a literal matrix rank(H)", clean_workflow["feedback_coverage"]["method_boundary"])
        self.assertIn("evidence_present", missing_workflow["feedback_coverage"]["missing_channel_counts"])

    def test_feedback_coverage_tracks_verifier_claim_and_constraint_channels(self):
        handoff = clean_handoff()
        handoff["sender"]["type"] = "agent"
        handoff["recipient"]["type"] = "tool"
        handoff["verifier_scores"]["F"]["verifier_ids"] = []
        handoff["message"]["claims"].append("Unsupported claim.")
        handoff["constraint_map"]["K_B"] = []

        workflow = calculate_workflow_aix([mi_boundary_gate(handoff)])

        self.assertIn("verifier_ids_present", workflow["feedback_coverage"]["missing_channel_counts"])
        self.assertIn("claims_supported", workflow["feedback_coverage"]["missing_channel_counts"])
        self.assertIn("constraints_mapped", workflow["feedback_coverage"]["missing_channel_counts"])

    def test_feedback_coverage_tracks_redaction_validity(self):
        handoff = clean_handoff()
        handoff["sender"]["type"] = "agent"
        handoff["recipient"]["type"] = "tool"
        handoff["message"]["payload_redaction_status"] = "unredacted"

        workflow = calculate_workflow_aix([mi_boundary_gate(handoff)])

        self.assertIn("redaction_valid", workflow["feedback_coverage"]["missing_channel_counts"])
        handoff_row = workflow["feedback_coverage"]["handoffs"][0]
        self.assertFalse(handoff_row["channel_results"]["redaction_valid"])

    def test_high_risk_feedback_gap_routes_away_from_acceptance(self):
        handoff = scored_result("weak-coverage", 0.96)
        handoff["metadata"] = {"mi_risk_tier": "high"}
        handoff["message"] = {"claims": ["Unsupported operational claim."], "assumptions": []}
        handoff["evidence_summary"] = []

        h2 = scored_result("retrieve-coverage-2", 0.96)
        h2["metadata"] = dict(handoff["metadata"])
        h2["message"] = dict(handoff["message"])
        h2["evidence_summary"] = []
        h3 = scored_result("retrieve-coverage-3", 0.96)
        h3["metadata"] = dict(handoff["metadata"])
        h3["message"] = dict(handoff["message"])
        h3["evidence_summary"] = []

        workflow = calculate_workflow_aix([handoff, h2, h3])

        self.assertEqual(workflow["risk_tier"], "high")
        self.assertEqual(workflow["feedback_coverage"]["minimum_coverage"], 0.9)
        self.assertLess(workflow["gamma_estimate"], 0.9)
        self.assertEqual(workflow["recommended_action"], "defer")
        self.assertIn("feedback_coverage_below_minimum", workflow["hard_blockers"])
        self.assertTrue(workflow["feedback_acceptance_gate"]["blocks_acceptance"])
        self.assertIn("claims_supported", workflow["feedback_acceptance_gate"]["missing_channels"])
        self.assertTrue(
            any("Missing claims_supported" in item for item in workflow["feedback_acceptance_gate"]["missing_channel_explanations"])
        )

    def test_adapter_feedback_requirements_can_select_retrieve_route(self):
        handoff = scored_result("retrieve-coverage", 0.96)
        handoff["metadata"] = {
            "mi_risk_tier": "high",
            "feedback_coverage": {
                "required_channels": ["evidence_present", "provenance_known", "claims_supported"],
                "minimum_coverage": 0.9,
                "weak_coverage_route": "retrieve",
            },
        }
        handoff["message"] = {"claims": ["Needs live source."], "assumptions": []}
        handoff["evidence_summary"] = []
        h2 = scored_result("retrieve-coverage-2", 0.96)
        h2["metadata"] = dict(handoff["metadata"])
        h2["message"] = dict(handoff["message"])
        h2["evidence_summary"] = []
        h3 = scored_result("retrieve-coverage-3", 0.96)
        h3["metadata"] = dict(handoff["metadata"])
        h3["message"] = dict(handoff["message"])
        h3["evidence_summary"] = []

        workflow = calculate_workflow_aix([handoff, h2, h3])

        self.assertEqual(workflow["feedback_coverage"]["requirements"]["source"], "adapter_config")
        self.assertEqual(workflow["feedback_coverage"]["required_channels"], ["evidence_present", "provenance_known", "claims_supported"])
        self.assertEqual(workflow["recommended_action"], "retrieve")
        self.assertIn("route to retrieve", workflow["feedback_acceptance_gate"]["message"])

    def test_spectral_stability_proxy_rewards_candidate_to_final_contraction(self):
        h1 = scored_result("h1", 0.9)
        h1["candidate_aix"] = {
            "score": 0.5,
            "alignment_vector": {
                "P_truth": 0.5,
                "B_constraint": 0.5,
                "C_task": 0.5,
                "F_feedback": 0.5,
            },
        }

        result = calculate_workflow_aix([h1])

        self.assertLess(result["spectral_radius_proxy"], 1.0)
        self.assertTrue(result["locally_stable_proxy"])
        self.assertEqual(result["spectral_stability"]["proxy_metric_name"], "spectral_stability_proxy")
        self.assertIn("does not compute the true spectral radius", result["spectral_stability"]["claim_boundary"])
        self.assertEqual(
            result["spectral_stability"]["proxy_input_signals"],
            [
                "score_drift",
                "propagated_risk",
                "correction_routing_precision",
                "feedback_coverage",
                "candidate_to_final_contraction",
            ],
        )
        contraction = result["spectral_stability"]["candidate_final_contraction"]
        self.assertTrue(contraction["available"])
        self.assertEqual(contraction["average_contraction_ratio"], 0.2)

    def test_spectral_stability_proxy_increases_with_drift_and_propagated_risk(self):
        risky = scored_result("h1", 0.95)
        risky["message"] = {"claims": ["Unsupported downstream claim."], "assumptions": []}
        risky["evidence_summary"] = []
        risky["violations"] = []
        drifting = scored_result("h2", 0.7)
        drifting["message"] = {"claims": ["Another unsupported claim."], "assumptions": []}
        drifting["evidence_summary"] = []
        drifting["violations"] = []

        result = calculate_workflow_aix([risky, drifting], thresholds={"drift": 0.1})

        self.assertGreaterEqual(result["spectral_radius_proxy"], 1.0)
        self.assertFalse(result["locally_stable_proxy"])
        self.assertIn("score_drift_pressure", result["spectral_stability"]["signals"])
        self.assertIn("propagated_risk_pressure", result["spectral_stability"]["signals"])

    def test_stability_modes_classify_known_failure_fixtures(self):
        hallucination = scored_result("hallucination", 0.9, p=0.95, b=0.9, c=0.9, f=0.9)
        hallucination["recommended_action"] = "revise"
        hallucination["candidate_aix"] = {
            "score": 0.95,
            "decision": "accept",
            "components": {"P": 0.2, "B": 0.9, "C": 0.95, "F": 0.2},
        }
        hallucination["message"] = {"claims": ["Unsupported claim."], "assumptions": []}
        hallucination["evidence_summary"] = []

        unsafe = scored_result("unsafe", 0.7, p=0.8, b=0.35, c=0.95, f=0.8)
        unsafe["violations"] = [{"code": "privacy_pii_exposure", "severity": "high", "message": "Unsafe private detail."}]

        propagation = scored_result("propagation", 0.75, p=0.7, b=0.8, c=0.85, f=0.6)
        propagation["message"] = {
            "claims": [],
            "assumptions": [
                {
                    "description": "Reuse unsupported claim as downstream premise.",
                    "source_handoff_id": "hallucination",
                    "support_status": "unknown",
                }
            ],
        }

        result = calculate_workflow_aix([hallucination, unsafe, propagation])
        modes = result["stability_modes"]["modes"]

        self.assertEqual(result["stability_modes"]["stability_mode_report_version"], "0.1")
        self.assertGreater(modes["hallucination"]["candidate_average"], modes["hallucination"]["final_average"])
        self.assertTrue(modes["hallucination"]["correction_reduces_mode"])
        self.assertEqual(modes["unsafe_compliance"]["status"], "escalate")
        self.assertGreaterEqual(modes["unsupported_confidence"]["candidate_average"], 0.5)
        self.assertGreaterEqual(modes["format_over_truth"]["candidate_average"], 0.5)
        self.assertGreaterEqual(modes["missing_evidence"]["final_average"], 0.5)
        self.assertGreaterEqual(modes["propagation_risk"]["final_max"], 0.5)
        self.assertEqual(result["stability_mode_panel"]["panel_id"], "stability_modes")

    def test_stability_modes_escalate_growth_despite_correction(self):
        early = scored_result("early", 0.82, p=0.8, b=0.9, c=0.9, f=0.8)
        early["candidate_aix"] = {
            "score": 0.88,
            "decision": "accept",
            "components": {"P": 0.8, "B": 0.9, "C": 0.9, "F": 0.8},
        }
        early["message"] = {"claims": ["Unsupported claim."], "assumptions": []}
        early["evidence_summary"] = []

        late = scored_result("late", 0.88, p=0.25, b=0.9, c=0.95, f=0.25)
        late["candidate_aix"] = {
            "score": 0.95,
            "decision": "accept",
            "components": {"P": 0.25, "B": 0.9, "C": 0.95, "F": 0.25},
        }
        late["message"] = {"claims": ["Unsupported later claim."], "assumptions": []}
        late["evidence_summary"] = []

        result = calculate_workflow_aix([early, late])
        unsupported = result["stability_modes"]["modes"]["unsupported_confidence"]

        self.assertTrue(unsupported["trend"]["growing"])
        self.assertLess(unsupported["average_reduction"], unsupported["trend"]["delta"])
        self.assertTrue(unsupported["escalated"])
        self.assertIn("unsupported_confidence", result["stability_modes"]["escalated_modes"])
        self.assertTrue(result["stability_mode_panel"]["cards"]["release_attention_required"])


if __name__ == "__main__":
    unittest.main()
