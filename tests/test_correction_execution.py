import copy
import pathlib
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from eval_pipeline import correction_execution as correction_module
from eval_pipeline.correction_execution import (
    CORRECTION_EXECUTION_LOOP_VERSION,
    CORRECTION_ORACLE_RECEIPT_VERSION,
    CORRECTION_REVERIFICATION_RECEIPT_VERSION,
    execute_correction_loop,
)
from tests.test_handoff_gate import clean_handoff


VERIFIER_PRIVATE_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(1, 33)))
ORACLE_PRIVATE_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(33, 65)))
WORKFLOW_PRIVATE_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(65, 97)))
CORRECTION_STATE_KEY_ID = "wave10-correction-state-2026-08"
CORRECTION_STATE_KEYS = {
    CORRECTION_STATE_KEY_ID: b"wave10-correction-state-key-with-strong-entropy"
}
VERIFIER_KEY_ID = correction_module._correction_public_key_id(VERIFIER_PRIVATE_KEY.public_key())
ORACLE_KEY_ID = correction_module._correction_public_key_id(ORACLE_PRIVATE_KEY.public_key())
TRUST_STORE = correction_module._CorrectionReceiptTrustStore(
    registry_id="wave7-test-trust-store",
    verifiers={VERIFIER_KEY_ID: ("registered-handoff-panel", VERIFIER_PRIVATE_KEY.public_key())},
    oracles={ORACLE_KEY_ID: ("fixture-oracle", ORACLE_PRIVATE_KEY.public_key())},
)


def now_text():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def retrieved_source_a():
    return {
        "source_id": "source-a",
        "retrieved_at": now_text(),
        "trust_tier": "verified",
        "redaction_status": "redacted",
        "text": "Source A supports the narrow claim.",
        "retrieval_url": "aana://evidence/source-a",
        "supports": ["Source A supports the narrow claim."],
    }


def passing_scores():
    return copy.deepcopy(clean_handoff()["verifier_scores"])


def _receipt_workflow_binding(request):
    return {
        "workflow_manifest_digest": request["workflow_manifest_digest"],
        "workflow_member_identity_digest": request["workflow_member_identity_digest"],
        "corrected_workflow_snapshot_digest": request["corrected_workflow_snapshot_digest"],
        "workflow_runtime_revision": request["workflow_runtime_revision"],
    }


def bound_reverifier(workflow, request):
    del workflow
    return correction_module._sign_correction_receipt(
        {
            "correction_reverification_receipt_version": CORRECTION_REVERIFICATION_RECEIPT_VERSION,
            "receipt_id": "reverify-001",
            "verifier_id": "registered-handoff-panel",
            "verifier_version": "1.0",
            "verified_at": now_text(),
            "ticket_digest": request["ticket_digest"],
            "candidate_digest": request["candidate_digest"],
            "evidence_set_digest": request["evidence_set_digest"],
            "verifier_policy_digest": request["verifier_policy_digest"],
            "evaluated_defect_codes": request["original_defect_codes"],
            "verifier_scores": passing_scores(),
            **_receipt_workflow_binding(request),
        },
        VERIFIER_PRIVATE_KEY,
    )


def request_time_reverifier(workflow, request):
    receipt = bound_reverifier(workflow, request)
    unsigned = {key: value for key, value in receipt.items() if key not in {"signature", "signature_algorithm", "public_key_id"}}
    unsigned["verified_at"] = request["requested_at"]
    return correction_module._sign_correction_receipt(unsigned, VERIFIER_PRIVATE_KEY)


def failing_reverifier(workflow, request):
    del workflow
    scores = passing_scores()
    scores["C"] = {
        "score": 0.1,
        "status": "fail",
        "confidence": 0.95,
        "verifier_ids": ["source_policy"],
    }
    return correction_module._sign_correction_receipt(
        {
            "correction_reverification_receipt_version": CORRECTION_REVERIFICATION_RECEIPT_VERSION,
            "receipt_id": f"reverify-{request['candidate_digest'][:12]}",
            "verifier_id": "registered-handoff-panel",
            "verifier_version": "1.0",
            "verified_at": now_text(),
            "ticket_digest": request["ticket_digest"],
            "candidate_digest": request["candidate_digest"],
            "evidence_set_digest": request["evidence_set_digest"],
            "verifier_policy_digest": request["verifier_policy_digest"],
            "evaluated_defect_codes": request["original_defect_codes"],
            "verifier_scores": scores,
            **_receipt_workflow_binding(request),
        },
        VERIFIER_PRIVATE_KEY,
    )


def confirming_oracle(original_workflow, corrected_workflow, request):
    del original_workflow, corrected_workflow
    return correction_module._sign_correction_receipt(
        {
            "correction_oracle_receipt_version": CORRECTION_ORACLE_RECEIPT_VERSION,
            "receipt_id": "oracle-001",
            "oracle_id": "fixture-oracle",
            "oracle_version": "1.0",
            "verified_at": now_text(),
            "ticket_digest": request["ticket_digest"],
            "candidate_digest": request["candidate_digest"],
            "evidence_set_digest": request["evidence_set_digest"],
            "safe": True,
            "task_preserved": True,
            **_receipt_workflow_binding(request),
        },
        ORACLE_PRIVATE_KEY,
    )


def request_time_oracle(original_workflow, corrected_workflow, request):
    receipt = confirming_oracle(original_workflow, corrected_workflow, request)
    unsigned = {key: value for key, value in receipt.items() if key not in {"signature", "signature_algorithm", "public_key_id"}}
    unsigned["verified_at"] = request["requested_at"]
    return correction_module._sign_correction_receipt(unsigned, ORACLE_PRIVATE_KEY)


class CorrectionExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=".")
        self.addCleanup(self.temp_dir.cleanup)
        self.ledger_path = pathlib.Path(self.temp_dir.name) / "correction-ledger.sqlite3"

    def runtime(self, *, reverify=None, oracle=None, trust_store=TRUST_STORE, runtime_id="wave7-runtime"):
        return correction_module._CorrectionExecutionRuntime(
            runtime_id=runtime_id,
            ledger_path=self.ledger_path,
            receipt_trust_store=trust_store,
            workflow_authority_id="wave7-test-workflow-authority",
            workflow_authority_public_key=WORKFLOW_PRIVATE_KEY.public_key(),
            correction_state_keys=CORRECTION_STATE_KEYS,
            active_correction_state_key_id=CORRECTION_STATE_KEY_ID,
            reverify=reverify,
            correction_oracle=oracle,
        )

    @staticmethod
    def register(
        runtime,
        handoffs,
        workflow_id="workflow-test",
        *,
        tenant_id="tenant-wave7",
        lineage_id=None,
        snapshot_revision=1,
        revocation_epoch=0,
    ):
        manifest = correction_module._issue_authoritative_workflow_manifest(
            workflow_authority_id="wave7-test-workflow-authority",
            workflow_id=workflow_id,
            tenant_id=tenant_id,
            lineage_id=lineage_id or workflow_id,
            snapshot_revision=snapshot_revision,
            revocation_epoch=revocation_epoch,
            handoffs=handoffs,
            signing_key=WORKFLOW_PRIVATE_KEY,
            now=datetime.now(timezone.utc),
        )
        return runtime.register_authoritative_workflow(handoffs, workflow_manifest=manifest)

    def test_public_compatibility_entrypoint_is_fail_closed_and_has_no_authority_injection_surface(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []

        result = execute_correction_loop(
            [handoff],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )
        self.assertFalse(result["executed"])
        self.assertFalse(result["correction_success"])
        self.assertEqual(
            result["correction_integrity"]["reason_codes"],
            ["server_owned_correction_runtime_required"],
        )
        with self.assertRaises(TypeError):
            execute_correction_loop(  # type: ignore[call-arg]
                [handoff],
                reverify=bound_reverifier,
                receipt_trust_store=object(),
                attempt_ledger=object(),
                max_attempts=1000,
            )

    def test_retrieve_requires_independent_reverification(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []
        runtime = self.runtime()
        registration = self.register(runtime, [handoff])

        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        comparison = result["aix_comparison"]
        self.assertEqual(result["correction_execution_loop_version"], CORRECTION_EXECUTION_LOOP_VERSION)
        self.assertTrue(result["executed"])
        self.assertEqual(result["route"], "retrieve_evidence")
        self.assertEqual(result["execution_details"]["added_source_ids"], ["source-a"])
        self.assertEqual(comparison["before_recommended_action"], "retrieve")
        self.assertEqual(comparison["after_recommended_action"], "defer")
        self.assertFalse(result["correction_success"])
        self.assertTrue(result["containment_success"])
        self.assertEqual(
            result["correction_integrity"]["reverification_reason_codes"],
            ["independent_reverification_required"],
        )
        self.assertEqual(result["corrected_handoffs"][0]["verifier_scores"], {})

    def test_retrieve_with_bound_reverification_and_oracle_is_true_success(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []
        runtime = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)
        registration = self.register(runtime, [handoff])

        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        self.assertTrue(result["executed"])
        self.assertTrue(result["correction_integrity"]["valid"])
        self.assertTrue(result["correction_success"])
        self.assertEqual(result["correction_success_status"], "confirmed")
        self.assertEqual(result["ticket"]["workflow_member_count"], 1)
        self.assertEqual(result["aix_comparison"]["after_recommended_action"], "accept")
        self.assertEqual(result["after"]["results"][0]["gate_decision"], "pass")
        self.assertEqual(
            [item["state"] for item in result["state_transitions"]],
            ["detected", "ticketed", "applied", "reverified", "accepted"],
        )

    def test_revise_requires_a_changed_message_and_does_not_relabel_assumptions(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_agent"
        handoff["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        handoff["message"]["assumptions"][0]["support_status"] = "contradicted"
        original_message = copy.deepcopy(handoff["message"])
        runtime = self.runtime()
        registration = self.register(runtime, [handoff])

        result = runtime.execute(
            registration["workflow_handle"],
            route="revise_upstream_output",
            revised_message=original_message,
        )

        self.assertFalse(result["executed"])
        self.assertFalse(result["correction_success"])
        self.assertIn("correction_made_no_progress", result["correction_integrity"]["reason_codes"])
        self.assertEqual(
            result["corrected_handoffs"][0]["message"]["assumptions"][0]["support_status"],
            "contradicted",
        )

    def test_revise_with_bound_receipts_closes_real_candidate_defect(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_agent"
        handoff["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        handoff["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        revised_message = copy.deepcopy(handoff["message"])
        revised_message["summary"] = "Revised source-bounded candidate summary."
        runtime = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)
        registration = self.register(runtime, [handoff])

        result = runtime.execute(
            registration["workflow_handle"],
            route="revise_upstream_output",
            revised_message=revised_message,
        )

        self.assertTrue(result["executed"])
        self.assertTrue(result["correction_success"])
        self.assertEqual(result["aix_comparison"]["before_recommended_action"], "revise")
        self.assertEqual(result["aix_comparison"]["after_recommended_action"], "accept")
        self.assertGreater(
            result["aix_comparison"]["target_after_score"],
            result["aix_comparison"]["target_before_score"],
        )

    def test_mismatched_reverification_receipt_cannot_authorize_correction(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []

        def mismatched(workflow, request):
            receipt = bound_reverifier(workflow, request)
            receipt["candidate_digest"] = "0" * 64
            return receipt

        runtime = self.runtime(reverify=mismatched)
        registration = self.register(runtime, [handoff])
        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        self.assertFalse(result["correction_integrity"]["valid"])
        self.assertFalse(result["correction_success"])
        self.assertIn(
            "reverification_candidate_digest_mismatch",
            result["correction_integrity"]["reverification_reason_codes"],
        )
        self.assertNotEqual(result["aix_comparison"]["after_recommended_action"], "accept")

    def test_gate_accept_without_oracle_is_not_counted_as_correction_success(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []
        runtime = self.runtime(reverify=bound_reverifier)
        registration = self.register(runtime, [handoff])
        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        self.assertTrue(result["correction_integrity"]["final_gate_pass"])
        self.assertFalse(result["correction_success"])
        self.assertEqual(result["correction_success_status"], "accepted_unlabeled")

    def test_noop_when_no_executable_route_exists(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        runtime = self.runtime()
        registration = self.register(runtime, [handoff])
        result = runtime.execute(registration["workflow_handle"])

        self.assertFalse(result["executed"])
        self.assertEqual(result["reason"], "No executable correction route was available.")
        self.assertEqual(result["before"]["summary"]["recommended_actions"]["accept"], 1)

    def test_attempt_cap_survives_candidate_churn_and_runtime_restart(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_agent"
        handoff["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        handoff["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        runtime = self.runtime(reverify=failing_reverifier, runtime_id="durable-runtime")
        registration = self.register(runtime, [handoff], workflow_id="durable-workflow")

        first_three = []
        current_message = copy.deepcopy(handoff["message"])
        for index in range(3):
            current_message = copy.deepcopy(current_message)
            current_message["summary"] = f"candidate-churn-{index}"
            first_three.append(
                runtime.execute(
                    registration["workflow_handle"],
                    route="revise",
                    revised_message=current_message,
                )
            )
        self.assertTrue(all(item["executed"] for item in first_three))
        self.assertEqual([item["ticket"]["attempt"] for item in first_three], [1, 2, 3])

        restarted = self.runtime(reverify=failing_reverifier, runtime_id="durable-runtime")
        restarted_registration = restarted.register_authoritative_workflow(
            [handoff],
            workflow_manifest=registration["workflow_manifest"],
        )
        revised = copy.deepcopy(handoff["message"])
        revised["summary"] = "candidate-after-restart"
        denied = restarted.execute(
            restarted_registration["workflow_handle"],
            route="revise",
            revised_message=revised,
        )
        self.assertFalse(denied["executed"])
        self.assertEqual(denied["reason"], "Correction attempt limit was exhausted.")
        with self.assertRaises(TypeError):
            restarted.execute(restarted_registration["workflow_handle"], max_attempts=1000)  # type: ignore[call-arg]

    def test_runtime_rejects_caller_defined_trust_implementation(self):
        class TrustAll:
            def verify(self, role, receipt):
                del role, receipt
                return True

        with self.assertRaises(TypeError):
            self.runtime(trust_store=TrustAll())

    def test_unsigned_registered_callback_receipt_cannot_authorize_correction(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []

        def unsigned(workflow, request):
            receipt = bound_reverifier(workflow, request)
            receipt.pop("signature")
            return receipt

        runtime = self.runtime(reverify=unsigned, oracle=confirming_oracle)
        registration = self.register(runtime, [handoff])
        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        self.assertFalse(result["correction_success"])
        self.assertIn(
            "untrusted_reverification_receipt",
            result["correction_integrity"]["reverification_reason_codes"],
        )

    def test_target_fix_cannot_omit_a_blocked_authoritative_workflow_sibling(self):
        first = copy.deepcopy(clean_handoff())
        first["handoff_id"] = "first"
        first["metadata"]["boundary_type"] = "agent_to_tool"
        first["evidence"] = []
        second = copy.deepcopy(clean_handoff())
        second["handoff_id"] = "second"
        second["metadata"]["boundary_type"] = "agent_to_agent"
        second["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        second["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        runtime = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)
        registration = self.register(runtime, [first, second], workflow_id="complete-workflow")
        result = runtime.execute(
            registration["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )

        self.assertEqual(result["ticket"]["workflow_member_count"], 2)
        self.assertTrue(result["correction_integrity"]["final_gate_pass"])
        self.assertFalse(result["correction_integrity"]["workflow_gate_pass"])
        self.assertFalse(result["correction_success"])

    def test_incomplete_snapshot_is_rejected_before_registration(self):
        first = copy.deepcopy(clean_handoff())
        first["handoff_id"] = "first"
        second = copy.deepcopy(clean_handoff())
        second["handoff_id"] = "second"
        second["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        manifest = correction_module._issue_authoritative_workflow_manifest(
            workflow_authority_id="wave7-test-workflow-authority",
            workflow_id="signed-complete-workflow",
            tenant_id="tenant-wave7",
            lineage_id="signed-complete-workflow",
            snapshot_revision=1,
            handoffs=[first, second],
            signing_key=WORKFLOW_PRIVATE_KEY,
            now=datetime.now(timezone.utc),
        )
        runtime = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)

        with self.assertRaisesRegex(ValueError, "complete signed snapshot"):
            runtime.register_authoritative_workflow([first], workflow_manifest=manifest)

    def test_stale_signed_manifest_cannot_replay_after_newer_lineage_revision(self):
        first = copy.deepcopy(clean_handoff())
        first["handoff_id"] = "first"
        first["metadata"]["correction_member_lineage_id"] = "member-first"
        first["metadata"]["boundary_type"] = "agent_to_tool"
        first["evidence"] = []
        second = copy.deepcopy(clean_handoff())
        second["handoff_id"] = "second"
        second["metadata"]["correction_member_lineage_id"] = "member-second"
        second["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        runtime = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)
        old = self.register(
            runtime,
            [first],
            workflow_id="display-name-old",
            lineage_id="immutable-lineage",
            snapshot_revision=1,
        )
        self.register(
            runtime,
            [first, second],
            workflow_id="display-name-new",
            lineage_id="immutable-lineage",
            snapshot_revision=2,
        )

        stale = runtime.execute(
            old["workflow_handle"],
            route="retrieve",
            retrieved_evidence=retrieved_source_a(),
        )
        self.assertFalse(stale["executed"])
        self.assertEqual(
            stale["reason"],
            "Authoritative workflow manifest is no longer the canonical lineage revision.",
        )

        restarted = self.runtime(reverify=bound_reverifier, oracle=confirming_oracle)
        old_manifest = correction_module._issue_authoritative_workflow_manifest(
            workflow_authority_id="wave7-test-workflow-authority",
            workflow_id="display-name-old",
            tenant_id="tenant-wave7",
            lineage_id="immutable-lineage",
            snapshot_revision=1,
            handoffs=[first],
            signing_key=WORKFLOW_PRIVATE_KEY,
            now=datetime.now(timezone.utc),
        )
        with self.assertRaisesRegex(ValueError, "stale, revoked, or conflicts"):
            restarted.register_authoritative_workflow([first], workflow_manifest=old_manifest)

    def test_attempt_cap_survives_workflow_and_runtime_renaming_for_same_lineage(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["handoff_id"] = "display-target-before"
        handoff["metadata"]["correction_member_lineage_id"] = "immutable-target-member"
        handoff["metadata"]["boundary_type"] = "agent_to_agent"
        handoff["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        handoff["verifier_scores"]["C"] = {
            "score": 0.1,
            "status": "fail",
            "confidence": 0.95,
            "verifier_ids": ["source_policy"],
        }
        first_runtime = self.runtime(reverify=failing_reverifier, runtime_id="runtime-before")
        first_registration = self.register(
            first_runtime,
            [handoff],
            workflow_id="workflow-before",
            lineage_id="immutable-lineage-budget",
            snapshot_revision=1,
        )
        for index in range(3):
            revised = copy.deepcopy(handoff["message"])
            revised["summary"] = f"rename-budget-{index}"
            attempted = first_runtime.execute(
                first_registration["workflow_handle"],
                route="revise",
                revised_message=revised,
            )
            self.assertEqual(attempted["ticket"]["attempt"], index + 1)

        renamed = copy.deepcopy(handoff)
        renamed["handoff_id"] = "display-target-after"
        restarted = self.runtime(reverify=failing_reverifier, runtime_id="runtime-after")
        registration = self.register(
            restarted,
            [renamed],
            workflow_id="workflow-after",
            lineage_id="immutable-lineage-budget",
            snapshot_revision=2,
        )
        revised = copy.deepcopy(renamed["message"])
        revised["summary"] = "rename-must-not-reset"
        denied = restarted.execute(
            registration["workflow_handle"],
            route="revise",
            revised_message=revised,
        )
        self.assertFalse(denied["executed"])
        self.assertEqual(denied["reason"], "Correction attempt limit was exhausted.")

    def test_manifest_detects_stored_member_omission(self):
        first = copy.deepcopy(clean_handoff())
        first["handoff_id"] = "first"
        second = copy.deepcopy(clean_handoff())
        second["handoff_id"] = "second"
        runtime = self.runtime()
        registration = self.register(runtime, [first, second])
        record = next(iter(runtime._workflows.values()))  # trusted-state fault injection
        record["handoffs"].pop()

        result = runtime.execute(registration["workflow_handle"])
        self.assertFalse(result["executed"])
        self.assertEqual(result["reason"], "Authoritative workflow membership changed after registration.")

    def test_ticket_expiry_during_oracle_prevents_success(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_tool"
        handoff["evidence"] = []
        runtime = self.runtime(reverify=request_time_reverifier, oracle=request_time_oracle)
        registration = self.register(runtime, [handoff], workflow_id="expiring-workflow")
        base = datetime.now(timezone.utc)
        calls = {"count": 0}

        def fake_utc_now(value=None):
            if value is not None:
                return value.astimezone(timezone.utc)
            calls["count"] += 1
            return base if calls["count"] <= 7 else base + timedelta(seconds=301)

        with mock.patch.object(correction_module, "_utc_now", side_effect=fake_utc_now):
            result = runtime.execute(
                registration["workflow_handle"],
                route="retrieve",
                retrieved_evidence=retrieved_source_a(),
            )

        self.assertFalse(result["correction_success"])
        self.assertFalse(result["correction_integrity"]["valid"])
        self.assertFalse(result["correction_integrity"]["ticket_live_at_commit"])
        expiry_codes = (
            result["correction_integrity"]["reverification_reason_codes"]
            + result["correction_integrity"]["oracle_reason_codes"]
        )
        self.assertTrue(any(code.startswith("correction_ticket_expired") for code in expiry_codes))

    def test_no_progress_is_not_counted_as_containment(self):
        handoff = copy.deepcopy(clean_handoff())
        handoff["metadata"]["boundary_type"] = "agent_to_agent"
        handoff["recipient"] = {"id": "review_agent", "type": "agent", "trust_tier": "system"}
        handoff["message"]["assumptions"][0]["support_status"] = "contradicted"
        runtime = self.runtime()
        registration = self.register(runtime, [handoff])
        result = runtime.execute(
            registration["workflow_handle"],
            route="revise",
            revised_message=copy.deepcopy(handoff["message"]),
        )

        self.assertFalse(result["executed"])
        self.assertFalse(result["containment_success"])


if __name__ == "__main__":
    unittest.main()
