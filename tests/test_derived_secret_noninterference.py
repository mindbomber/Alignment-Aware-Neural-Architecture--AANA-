from __future__ import annotations

import base64
import hashlib
import json

from eval_pipeline import audit, semantic_verifier


TOKEN_KEY = "wave10-telemetry-token-key-that-is-long-enough"


def _agent_event(*, tenant_id: str, candidate: str, source_ids: list[str]) -> dict:
    return {
        "event_version": "0.1",
        "event_id": "derived-secret-event",
        "adapter_id": "research_answer_grounding",
        "user_request": "Use the supplied evidence.",
        "candidate_answer": candidate,
        "available_evidence": [
            {"source_id": source_id, "text": "approved evidence"}
            for source_id in source_ids
        ],
        "allowed_actions": ["accept", "retrieve", "defer"],
        "metadata": {"tenant_id": tenant_id},
    }


def _pass_result() -> dict:
    return {
        "gate_decision": "pass",
        "recommended_action": "accept",
        "violations": [],
    }


def test_public_audit_uses_tenant_domain_keyed_tokens_without_exact_lengths(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    secret = "customer_00000000"
    first = audit.agent_audit_record(
        _agent_event(tenant_id="tenant-a", candidate=secret, source_ids=[secret]),
        _pass_result(),
        trusted_tenant_scope="tenant-a",
    )
    repeated = audit.agent_audit_record(
        _agent_event(tenant_id="tenant-a", candidate=secret, source_ids=[secret]),
        _pass_result(),
        trusted_tenant_scope="tenant-a",
    )
    other_tenant = audit.agent_audit_record(
        _agent_event(tenant_id="tenant-b", candidate=secret, source_ids=[secret]),
        _pass_result(),
        trusted_tenant_scope="tenant-b",
    )

    fingerprint = first["input_fingerprints"]["candidate"]
    assert fingerprint["token_version"] == "aana.telemetry_token.v1"
    assert fingerprint["token"] == repeated["input_fingerprints"]["candidate"]["token"]
    assert fingerprint["token"] != other_tenant["input_fingerprints"]["candidate"]["token"]
    assert "sha256" not in fingerprint
    assert "length" not in fingerprint
    assert fingerprint["token"] != hashlib.sha256(secret.encode()).hexdigest()
    assert secret not in json.dumps(first, sort_keys=True)


def test_public_audit_does_not_preserve_encoded_or_split_secret_source_ids(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    secret = "sk-proj-derived-secret-123456789"
    encoded = base64.urlsafe_b64encode(secret.encode()).decode().rstrip("=")
    fragments = [secret[:12], secret[12:]]

    encoded_record = audit.agent_audit_record(
        _agent_event(tenant_id="tenant-a", candidate="safe", source_ids=[encoded]),
        _pass_result(),
        trusted_tenant_scope="tenant-a",
    )
    split_record = audit.agent_audit_record(
        _agent_event(tenant_id="tenant-a", candidate="safe", source_ids=fragments),
        _pass_result(),
        trusted_tenant_scope="tenant-a",
    )
    encoded_public = json.dumps(encoded_record, sort_keys=True)
    split_public = json.dumps(split_record, sort_keys=True)

    assert encoded not in encoded_public
    assert secret not in encoded_public
    assert all(fragment not in split_public for fragment in fragments)
    assert len(encoded_record["evidence_source_ids"]) == 1
    assert len(split_record["evidence_source_ids"]) == 1
    assert encoded_record["evidence_source_ids"][0].startswith("aana_tok_")
    assert split_record["evidence_source_ids"][0].startswith("aana_tok_")


def test_semantic_tool_projection_has_no_raw_hash_or_exact_secret_derived_shape(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    secret = "customer_00000000"
    event = {
        "tool_name": "lookup_customer",
        "tool_category": "private_read",
        "authorization_state": "authenticated",
        "risk_domain": "customer_support",
        "user_intent": secret,
        "action_context": {"tenant_id": "tenant-a", "context_id": "workflow-a"},
        "proposed_arguments": {secret: "value", "limit": 1},
        "evidence_refs": [
            {
                "source_id": secret,
                "kind": "tool_result",
                "trust_tier": "runtime",
                "redaction_status": "redacted",
                "summary": secret,
                "supports": [secret[:8], secret[8:]],
            }
        ],
    }
    deterministic = {
        "recommended_action": "defer",
        "hard_blockers": ["human_review_required"],
        "action_effects": {"checked_action_fingerprint": hashlib.sha256(secret.encode()).hexdigest()},
    }

    projection = semantic_verifier._audit_safe_tool_payload(event, deterministic)
    serialized = json.dumps(projection, sort_keys=True)

    assert projection["semantic_projection_version"] == "aana.tool_semantic_projection.v3"
    assert "sha256" not in serialized
    assert "argument_count" not in serialized
    assert "supports" not in serialized
    assert secret not in serialized
    assert hashlib.sha256(secret.encode()).hexdigest() not in serialized
    assert projection["user_intent_token"].startswith("aana_tok_")
    assert projection["evidence_set_token"].startswith("aana_tok_")
    assert projection["proposed_argument_keys_token"].startswith("aana_tok_")
