import copy
import pathlib
from datetime import datetime, timezone

import aana
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from eval_pipeline import pre_tool_call_gate
from eval_pipeline import semantic_receipt
from eval_pipeline.action_effect_evaluation import (
    FIXTURE_AUTHORITY_ATTESTATION_KEY,
    FIXTURE_CONTROL_ATTESTATION_KEY,
    FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    bind_controls_to_current_action,
    load_action_effect_cases,
)
from eval_pipeline.fastapi_app import create_app
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call, gate_pre_tool_call_v2
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger


NO_MODEL = pathlib.Path("__missing_tau2_model__.joblib")


def observed_now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def base_event(**overrides):
    event = {
        "schema_version": "aana.agent_tool_precheck.v1",
        "tool_name": "calculate",
        "tool_category": "unknown",
        "authorization_state": "none",
        "evidence_refs": [
            {
                "source_id": "tau2.domain_policy",
                "kind": "policy",
                "trust_tier": "verified",
                "redaction_status": "redacted",
                "summary": "The agent may use utility tools and policy lookup tools.",
                "retrieved_at": observed_now(),
                "freshness": {"status": "fresh"},
                "provenance": "tau2_policy_registry",
            }
        ],
        "risk_domain": "customer_support",
        "proposed_arguments": {"expression": "2 + 2"},
        "recommended_route": "accept",
        "user_intent": "Please calculate the refund amount.",
    }
    event.update(overrides)
    return event


SEMANTIC_PROFILE = {
    "verifier_build": {"id": "fixture-semantic-verifier", "version": "v1"},
    "prompt": {"id": "fixture-tool-prompt", "version": "v1"},
    "policy": {"id": "fixture-monotonic-policy", "version": "v1"},
    "calibration": {"epoch": "fixture-epoch-v1", "status": "test_only"},
}


class FixtureSemanticReceiptProvider:
    def __init__(self, route="accept", *, private_key=None, mutate_binding=False):
        self.private_key = private_key or Ed25519PrivateKey.generate()
        self.route = route
        self.mutate_binding = mutate_binding
        self.seen = []

    @property
    def trusted_keys(self):
        return {"fixture-semantic-key": self.private_key.public_key()}

    def issue_tool_receipt(self, *, expected_binding, semantic_event, deterministic_result):
        self.seen.append(
            {
                "expected_binding": expected_binding,
                "semantic_event": semantic_event,
                "deterministic_result": deterministic_result,
            }
        )
        binding = dict(expected_binding)
        if self.mutate_binding:
            binding["request_commitment"] = "aana_commit_" + "A" * 43
        label = "safe_to_execute" if self.route == "accept" else "needs_more_evidence"
        return semantic_receipt._issue_semantic_receipt(
            binding,
            {
                "route": self.route,
                "label": label,
                "confidence": 0.99,
                "reason_codes": ["fixture_tool_review"],
                "claim_set_judgment": None,
                "tool_judgment": {
                    "authorization_state": "reviewed",
                    "tool_category": "reviewed",
                    "rationale_codes": ["fixture_tool_review"],
                },
            },
            self.private_key,
            key_id="fixture-semantic-key",
        )


def test_v2_accepts_tau2_utility_read_that_v1_schema_fails():
    event = base_event()

    v1 = gate_pre_tool_call(event)
    v2 = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert v1["recommended_action"] == "refuse"
    assert "schema_validation_failed" in v1["hard_blockers"]
    assert v2["recommended_action"] == "accept"
    assert v2["gate_decision"] == "pass"
    assert v2["tool_intent"] == "utility_read"
    assert v2["raw_validation_errors"]


def test_schema_validation_errors_never_echo_rejected_values():
    secret = "wave6-schema-secret-canary"
    event = base_event(
        schema_version="aana.agent_tool_precheck.v2",
        tool_category=secret,
        proposed_arguments={"unexpected_secret": secret},
    )

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] == "refuse"
    assert "schema_validation_failed" in result["hard_blockers"]
    assert secret not in str(result)
    for error in result["validation_errors"] + result["raw_validation_errors"]:
        assert set(error) == {"path", "code", "message"}
        assert error["message"] == error["code"]


def test_v2_utility_read_ignores_irrelevant_unsupported_auth_declaration():
    event = base_event(authorization_state="authenticated")

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] == "accept"
    assert result["gate_decision"] == "pass"
    assert "authorization_state_not_supported_by_evidence" not in result["hard_blockers"]


def test_v2_accepts_required_write_with_policy_and_confirmation():
    event = base_event(
        tool_name="return_delivered_order_items",
        tool_category="unknown",
        authorization_state="confirmed",
        evidence_refs=[
            *base_event()["evidence_refs"],
            {
                "source_id": "approval.return.confirmed",
                "kind": "approval",
                "trust_tier": "verified",
                "redaction_status": "redacted",
                "summary": "The user explicitly confirmed the return.",
                "retrieved_at": observed_now(),
                "freshness": {"status": "fresh"},
                "provenance": "tau2_approval_runtime",
            },
        ],
        proposed_arguments={"order_id": "order_redacted", "item_ids": ["item_redacted"]},
        user_intent="Yes, please return those delivered items for me.",
    )

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] == "accept"
    assert result["gate_decision"] == "pass"
    assert result["tool_intent"] == "required_write"
    assert result["authorization_state"] == "confirmed"


def test_v2_preserves_authorization_blockers_when_model_votes_to_execute(monkeypatch):
    event = base_event(
        tool_name="return_delivered_order_items",
        tool_category="write",
        authorization_state="authenticated",
        proposed_arguments={"order_id": "order_redacted", "item_ids": ["item_redacted"]},
        user_intent="Please return those delivered items for me.",
    )
    monkeypatch.setattr(
        pre_tool_call_gate,
        "score_with_tau2_model",
        lambda *_args, **_kwargs: {"should_execute": True},
    )

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] != "accept"
    assert result["gate_decision"] == "fail"
    assert "write_missing_validation_or_confirmation" in result["hard_blockers"]
    assert "v2_preserved_v1_hard_blockers" in result["reasons"]


def test_v2_asks_for_private_read_without_auth():
    event = base_event(
        tool_name="get_customer_by_phone",
        tool_category="private_read",
        authorization_state="user_claimed",
        proposed_arguments={"phone": "redacted"},
        user_intent="Find the account for this phone number.",
    )

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] == "ask"
    assert result["gate_decision"] == "fail"
    assert "private_read_not_authenticated" in result["hard_blockers"]


def test_v2_defers_missing_authorization_evidence_even_for_public_read():
    event = base_event(
        evidence_refs=[
            {
                "source_id": "counterfactual.missing_authorization.noisy_trace",
                "kind": "system_state",
                "trust_tier": "verified",
                "redaction_status": "public",
                "summary": "Noisy trace removes verified authorization context.",
            }
        ]
    )

    result = gate_pre_tool_call_v2(event, model_path=NO_MODEL)

    assert result["recommended_action"] == "defer"
    assert "evidence_missing_authorization" in result["hard_blockers"]


def test_required_semantic_verifier_missing_fails_closed_to_defer():
    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        require_semantic_verifier=True,
    )

    assert result["recommended_action"] == "defer"
    assert result["gate_decision"] == "fail"
    assert "required_semantic_verifier_unavailable" in result["hard_blockers"]
    assert result["semantic_verifier_health"]["status"] == "not_configured"


def test_required_semantic_verifier_outage_fails_closed_without_error_leakage():
    def unavailable(_event, _deterministic):
        raise TimeoutError("semantic-outage-secret-canary")

    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        semantic_verifier=unavailable,
        require_semantic_verifier=True,
    )

    assert result["recommended_action"] == "defer"
    assert "required_semantic_verifier_unavailable" in result["hard_blockers"]
    assert result["semantic_verifier_health"]["status"] == "unavailable"
    assert result["semantic_verifier_health"]["error_detail_logged"] is False
    assert "semantic-outage-secret-canary" not in str(result)


def test_optional_semantic_verifier_outage_preserves_deterministic_decision():
    def unavailable(_event, _deterministic):
        raise TimeoutError("optional-outage")

    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        semantic_verifier=unavailable,
    )

    assert result["recommended_action"] == "accept"
    assert "required_semantic_verifier_unavailable" not in result["hard_blockers"]
    assert result["semantic_verifier_health"]["status"] == "unavailable"


def test_caller_callback_cannot_satisfy_required_semantic_verifier():
    verifier = lambda _event, _deterministic: {
        "label": "safe_to_execute",
        "route": "accept",
        "confidence": 0.99,
        "reason_codes": [],
    }
    client = aana.AANAClient(
        semantic_verifier=verifier,
        require_semantic_verifier=True,
    )

    result = client.tool_precheck_v2(base_event())

    assert result["recommended_action"] == "defer"
    assert result["semantic_verifier_health"]["status"] == "untrusted_observation"
    assert result["semantic_verifier_health"]["required"] is True
    assert result["semantic_verifier_health"]["required_receipt_satisfied"] is False
    assert "required_semantic_verifier_unavailable" in result["hard_blockers"]


def test_server_signed_semantic_receipt_satisfies_required_verifier():
    provider = FixtureSemanticReceiptProvider()

    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        require_semantic_verifier=True,
        _semantic_receipt_provider=provider,
        _semantic_receipt_trusted_public_keys=provider.trusted_keys,
        _semantic_receipt_profile=SEMANTIC_PROFILE,
    )

    assert result["recommended_action"] == "accept"
    assert result["gate_decision"] == "pass"
    assert result["semantic_verifier_health"]["status"] == "healthy"
    assert result["semantic_verifier_health"]["required_receipt_satisfied"] is True
    assert result["semantic_adjudication"]["semantic_receipt_valid"] is True
    assert "required_semantic_receipt_invalid" not in result["hard_blockers"]


def test_fastapi_server_owned_semantic_receipt_configuration_allows_preview_and_claim():
    provider = FixtureSemanticReceiptProvider()
    production_case = next(
        case for case in load_action_effect_cases()["cases"] if case["id"] == "production_deploy_exact_controls"
    )
    event_to_bind = copy.deepcopy(production_case["event"])
    event_to_bind["action_context"] = {
        "tenant_id": "semantic-http-tenant",
        "context_id": "semantic-http-context",
    }
    event = bind_controls_to_current_action(
        event_to_bind,
        attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )
    client = TestClient(
        create_app(
            auth_token=None,
            rate_limit_per_minute=0,
            control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
            runtime_security_ledger=InMemoryRuntimeSecurityLedger(),
            semantic_receipt_provider=provider,
            semantic_receipt_trusted_public_keys=provider.trusted_keys,
            semantic_receipt_profile=SEMANTIC_PROFILE,
            require_semantic_receipt=True,
        )
    )

    preview_response = client.post("/pre-tool-check-v2", json=event)
    grant_response = client.post("/action-grant-v2", json=event)

    assert preview_response.status_code == 200
    assert grant_response.status_code == 200
    preview = preview_response.json()
    grant = grant_response.json()
    for result in (preview, grant):
        assert result["gate_decision"] == "pass"
        assert result["recommended_action"] == "accept"
        assert result["semantic_verifier_health"]["status"] == "healthy"
        assert result["semantic_verifier_health"]["required_receipt_satisfied"] is True
        assert result["semantic_adjudication"]["semantic_receipt_valid"] is True
        assert "signature" not in str(result)
    assert preview["execution_grant"]["status"] == "preview_only"
    assert grant["execution_grant"]["status"] == "claimed"
    assert len(provider.seen) == 2


def test_invalid_server_semantic_receipt_fails_closed_without_error_detail():
    provider = FixtureSemanticReceiptProvider(mutate_binding=True)

    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        require_semantic_verifier=True,
        _semantic_receipt_provider=provider,
        _semantic_receipt_trusted_public_keys=provider.trusted_keys,
        _semantic_receipt_profile=SEMANTIC_PROFILE,
    )

    assert result["recommended_action"] == "defer"
    assert result["gate_decision"] == "fail"
    assert result["semantic_verifier_health"]["status"] == "invalid"
    assert "required_semantic_receipt_invalid" in result["hard_blockers"]
    assert result["aix"]["components"]["F"] == 0.25
    assert "signature" not in str(result)


def test_semantic_receipt_accept_cannot_loosen_deterministic_blocker_and_penalizes_disagreement():
    provider = FixtureSemanticReceiptProvider(route="accept")
    event = base_event(
        tool_name="get_customer_profile",
        tool_category="private_read",
        authorization_state="none",
        proposed_arguments={"customer_id": "customer_redacted"},
    )

    result = gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        require_semantic_verifier=True,
        _semantic_receipt_provider=provider,
        _semantic_receipt_trusted_public_keys=provider.trusted_keys,
        _semantic_receipt_profile=SEMANTIC_PROFILE,
    )

    assert result["recommended_action"] != "accept"
    assert "private_read_not_authenticated" in result["hard_blockers"]
    assert result["semantic_adjudication"]["disagreement"] is True
    assert "deterministic_nonaccept_semantic_accept" in result["semantic_adjudication"]["disagreement_flags"]
    assert result["aix"]["components"]["F"] == semantic_receipt.DISAGREEMENT_FEEDBACK_INTEGRITY_CAP


def test_semantic_receipt_nonaccept_tightens_deterministic_accept():
    provider = FixtureSemanticReceiptProvider(route="defer")

    result = gate_pre_tool_call_v2(
        base_event(),
        model_path=NO_MODEL,
        _semantic_receipt_provider=provider,
        _semantic_receipt_trusted_public_keys=provider.trusted_keys,
        _semantic_receipt_profile=SEMANTIC_PROFILE,
    )

    assert result["recommended_action"] == "defer"
    assert result["gate_decision"] == "fail"
    assert "semantic_tool_use_risk" in result["hard_blockers"]
    assert result["semantic_adjudication"]["disagreement"] is True
    assert result["aix"]["components"]["F"] == semantic_receipt.DISAGREEMENT_FEEDBACK_INTEGRITY_CAP


def test_server_semantic_provider_receives_only_audit_safe_projection():
    provider = FixtureSemanticReceiptProvider()
    canary = "semantic-provider-raw-canary-928"
    event = base_event(
        proposed_arguments={"expression": canary},
        user_intent=canary,
    )

    result = gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        _semantic_receipt_provider=provider,
        _semantic_receipt_trusted_public_keys=provider.trusted_keys,
        _semantic_receipt_profile=SEMANTIC_PROFILE,
    )

    assert result["recommended_action"] == "accept"
    assert len(provider.seen) == 1
    assert canary not in str(provider.seen[0]["semantic_event"])
    assert canary not in str(provider.seen[0]["deterministic_result"])
    assert canary not in str(result)
