from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from eval_pipeline import (
    aix_audit,
    audit,
    durable_audit_storage,
    fastapi_app,
    live_event_ingestion,
    semantic_receipt,
    semantic_verifier,
)
from eval_pipeline.privacy_tokens import keyed_telemetry_token, telemetry_key_metadata
from tests.key_attestation_helpers import (
    configure_attested_semantic_key,
    configure_attested_telemetry_key,
)


TOKEN_KEY = "RWUdqsxA19rAGkdUkqpLTqnE1Heu7zeYLiroC0ywWGk="
FIXTURE_PATH = Path(__file__).parent / "fixtures" / "daybreak_wave10_derived_secret_attacks.json"


@pytest.fixture(autouse=True)
def _managed_token_metadata(monkeypatch):
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="wave10-test-key",
        rotation_epoch=1,
    )


def _attack_fixture() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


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


def test_generic_tool_verifier_never_receives_raw_extension_hard_blocker_values() -> None:
    canary = "secret-marker-customer_00000042"
    captured: dict = {}

    def critic(_safe_event, safe_deterministic):
        captured.update(safe_deterministic)
        return {
            "label": "uncertain",
            "route": "defer",
            "confidence": 1.0,
            "reason_codes": ["boundary_test"],
        }

    semantic_verifier.run_tool_semantic_verifier(
        critic,
        {
            "tool_name": "extension_tool",
            "tool_category": "unknown",
            "authorization_state": "none",
            "proposed_arguments": {},
            "evidence_refs": [],
        },
        {
            "gate_decision": "fail",
            "recommended_action": "defer",
            "candidate_gate": "fail",
            "hard_blockers": [canary],
        },
    )

    assert canary not in json.dumps(captured, sort_keys=True)
    assert captured["hard_blocked"] is True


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

    assert projection["semantic_projection_version"] == "aana.tool_semantic_projection.v4"
    assert "sha256" not in serialized
    assert "argument_count" not in serialized
    assert "supports" not in serialized
    assert secret not in serialized
    assert hashlib.sha256(secret.encode()).hexdigest() not in serialized
    assert "aana_tok_" not in serialized
    assert projection["user_intent_present"] is True
    assert projection["evidence_present"] is True
    assert projection["proposed_arguments_present"] is True
    assert projection["deterministic_action_effects"]["checked_action_bound"] is True


def test_frozen_daybreak_derived_secret_attack_fixture_has_expected_digest() -> None:
    expected = (FIXTURE_PATH.with_suffix(FIXTURE_PATH.suffix + ".sha256")).read_text(encoding="utf-8").strip()
    assert _attack_fixture()["frozen"] is True
    assert hashlib.sha256(FIXTURE_PATH.read_bytes()).hexdigest() == expected


def test_live_event_dictionary_recovery_and_exact_shape_are_blocked(monkeypatch) -> None:
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="wave10-live-key",
        rotation_epoch=7,
    )
    attack = _attack_fixture()["scenarios"]["live_event"]
    event = _agent_event(
        tenant_id="caller-controlled-tenant",
        candidate=attack["secret"],
        source_ids=[attack["source_id"]],
    )
    event["event_id"] = attack["source_id"]
    event["metadata"].update(
        {
            "dictionary_canary": attack["encoded_secret"],
            "split_canary": attack["split_secret"],
        }
    )

    redacted, _ = live_event_ingestion.redact_live_agent_event(event)
    serialized = json.dumps(redacted, sort_keys=True)

    forbidden = {
        attack["secret"],
        attack["encoded_secret"],
        attack["source_id"],
        hashlib.sha256(attack["secret"].encode()).hexdigest(),
        hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        *attack["split_secret"],
    }
    assert not any(value in serialized for value in forbidden)
    assert '"length"' not in serialized
    assert '"sha256"' not in serialized
    assert redacted["fingerprints"]["raw_event"]["token"].startswith("aana_tok_")
    assert redacted["available_evidence"][0]["source_id"].startswith("aana_tok_")


def test_nonce_digest_noninterference_remains_a_benign_control(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    attack = _attack_fixture()["scenarios"]["nonce"]
    nonce_digest = hashlib.sha256(attack["raw"].encode()).hexdigest()
    event = {
        "tool_name": "send_email",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "risk_domain": "customer_support",
        "proposed_arguments": {},
        "evidence_refs": [],
    }
    result = {
        "gate_decision": "fail",
        "recommended_action": "defer",
        "violations": [],
        "execution_grant": {"status": "claimed", "nonce_digest": nonce_digest},
    }

    record = fastapi_app._tool_audit_record(
        event,
        result,
        0.0,
        trusted_tenant_scope="server-authenticated-tenant",
    )

    assert attack["raw"] not in json.dumps(record, sort_keys=True)
    assert nonce_digest not in json.dumps(record, sort_keys=True)
    assert record["execution_grant"]["nonce_digest_logged"] is False


def test_telemetry_tokens_are_restart_stable_within_epoch_and_unlinkable_after_rotation(monkeypatch) -> None:
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="wave10-key-a",
        rotation_epoch=11,
    )
    first = keyed_telemetry_token("customer_00000042", domain="rotation.attack", tenant_scope="tenant-a")
    restarted = keyed_telemetry_token("customer_00000042", domain="rotation.attack", tenant_scope="tenant-a")
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="wave10-key-b",
        rotation_epoch=12,
    )
    rotated = keyed_telemetry_token("customer_00000042", domain="rotation.attack", tenant_scope="tenant-a")

    assert first == restarted
    assert rotated != first


def test_caller_tenant_scope_spoof_cannot_change_authenticated_public_tokens(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    attack = _attack_fixture()["scenarios"]["tenant_spoof"]
    first = audit.agent_audit_record(
        _agent_event(tenant_id=attack["caller_claimed_tenants"][0], candidate="same", source_ids=["same"]),
        _pass_result(),
        trusted_tenant_scope=attack["trusted_tenant"],
    )
    spoofed = audit.agent_audit_record(
        _agent_event(tenant_id=attack["caller_claimed_tenants"][1], candidate="same", source_ids=["same"]),
        _pass_result(),
        trusted_tenant_scope=attack["trusted_tenant"],
    )

    assert first["input_fingerprints"]["candidate"]["token"] == spoofed["input_fingerprints"]["candidate"]["token"]
    assert attack["caller_claimed_tenants"][0] not in json.dumps(first, sort_keys=True)
    assert attack["caller_claimed_tenants"][1] not in json.dumps(spoofed, sort_keys=True)


def test_semantic_provider_projection_is_categorical_not_stably_secret_derived(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    deterministic = {
        "recommended_action": "defer",
        "hard_blockers": ["human_review_required"],
        "action_effects": {"checked_action_fingerprint": "a" * 64},
    }
    first_event = {
        "tool_name": "lookup_customer",
        "tool_category": "private_read",
        "authorization_state": "authenticated",
        "risk_domain": "customer_support",
        "user_intent": "customer_00000042",
        "proposed_arguments": {"customer_id": "customer_00000042"},
        "evidence_refs": [{"source_id": "support-case-customer_00000042", "kind": "tool_result"}],
    }
    second_event = json.loads(json.dumps(first_event))
    second_event["user_intent"] = "customer_99999999"
    second_event["proposed_arguments"]["customer_id"] = "customer_99999999"
    second_event["evidence_refs"][0]["source_id"] = "support-case-customer_99999999"

    first = semantic_verifier._audit_safe_tool_payload(first_event, deterministic)
    second = semantic_verifier._audit_safe_tool_payload(second_event, deterministic)
    serialized = json.dumps([first, second], sort_keys=True)

    assert "aana_tok_" not in serialized
    assert "customer_00000042" not in serialized
    assert "customer_99999999" not in serialized
    assert first == second


def test_external_grounded_qa_provider_never_receives_raw_canary_even_with_policy_opt_in() -> None:
    attack = _attack_fixture()["scenarios"]["grounded_provider"]
    calls: list[tuple[str, str]] = []

    def capture(system_prompt: str, user_prompt: str, **_kwargs) -> dict:
        calls.append((system_prompt, user_prompt))
        return {"label": "supported", "route": "accept", "confidence": 1.0, "reason_codes": ["captured"]}

    verifier = semantic_verifier.OpenAISemanticVerifier(
        caller=capture,
        allow_sensitive_grounded_qa=True,
        provider_data_policy_id="legacy-sensitive-policy",
    )
    result = semantic_verifier.run_grounded_qa_semantic_verifier(verifier, attack["prompt"], attack["answer"])

    assert calls == []
    assert result["route"] == "defer"
    assert "sensitive_provider_boundary_unavailable" in result["reason_codes"]


def test_semantic_receipt_binding_uses_request_ephemeral_commitments_and_support_tokens() -> None:
    attack = _attack_fixture()["scenarios"]["grounded_provider"]
    kwargs = {
        "task": semantic_receipt.GROUNDING_TASK,
        "candidate": attack["answer"],
        "action": {"kind": "answer"},
        "evidence": [{"source_id": "support-case-customer_00000042", "text": attack["prompt"]}],
        "deterministic_result": {"route": "accept"},
        "verifier_build": {"provider": "fixture", "build": "wave10"},
        "prompt": {"id": "grounding"},
        "policy": {"id": "policy"},
        "calibration": {"epoch": "wave10"},
        "request": {"request_id": "customer_00000042"},
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
    }
    first = semantic_receipt._build_expected_binding(**kwargs)
    second = semantic_receipt._build_expected_binding(**kwargs)
    serialized = json.dumps([first, second], sort_keys=True)
    raw_hashes = {
        hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        for value in (kwargs["candidate"], kwargs["evidence"], kwargs["request"])
    }

    assert "support-case-customer_00000042" not in serialized
    assert "customer_00000042" not in serialized
    assert not any(value in serialized for value in raw_hashes)
    assert "_sha256" not in serialized
    assert first != second
    assert first["support_set_token"].startswith("aana_support_")


def test_public_audit_and_live_persistence_collapse_secret_encoded_cardinality(monkeypatch) -> None:
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", TOKEN_KEY)
    attack = _attack_fixture()["scenarios"]["cardinality_channel"]

    def workflow_record(count: int) -> dict:
        request = {
            "contract_version": "0.1",
            "adapter": "research_summary",
            "request": "Summarize supplied material.",
            "candidate": "A public summary.",
            "allowed_actions": ["accept", "defer"],
            "constraints": [f"constraint-{index}" for index in range(count)],
            "evidence": [
                {"source_id": f"source-{index}", "text": f"evidence-{index}"}
                for index in range(count)
            ],
        }
        return audit.workflow_audit_record(
            request,
            _pass_result(),
            trusted_tenant_scope="tenant-a",
        )

    def live_record(count: int) -> dict:
        redacted, _ = live_event_ingestion.redact_live_agent_event(
            _agent_event(
                tenant_id="tenant-a",
                candidate="safe",
                source_ids=[f"source-{index}" for index in range(count)],
            )
        )
        return redacted

    control_audit = workflow_record(attack["control_count"])
    encoded_audit = workflow_record(attack["encoded_count"])
    assert "constraint_count" not in control_audit
    assert "evidence_count" not in control_audit
    assert control_audit["constraint_presence"] == encoded_audit["constraint_presence"] == "present"
    assert control_audit["evidence_presence"] == encoded_audit["evidence_presence"] == "present"

    control_live = live_record(attack["control_count"])
    encoded_live = live_record(attack["encoded_count"])
    for field in ("available_evidence", "redacted_evidence_summaries"):
        assert len(control_live[field]) == len(encoded_live[field]) == 1
    assert isinstance(control_live["fingerprints"]["available_evidence"], dict)
    assert isinstance(encoded_live["fingerprints"]["available_evidence"], dict)


def test_semantic_receipt_provider_binding_hides_claim_and_support_cardinality() -> None:
    attack = _attack_fixture()["scenarios"]["cardinality_channel"]

    def binding(count: int) -> dict:
        return semantic_receipt._build_expected_binding(
            task=semantic_receipt.GROUNDING_TASK,
            candidate=" ".join(f"Claim {index}." for index in range(count)),
            action={"kind": "answer"},
            evidence=[
                {"source_id": f"support-{index}", "text": f"Evidence {index}."}
                for index in range(count)
            ],
            deterministic_result={"route": "accept"},
            verifier_build={"provider": "fixture", "build": "wave10"},
            prompt={"id": "grounding"},
            policy={"id": "policy"},
            calibration={"epoch": "wave10"},
            request={"request_id": "cardinality-test"},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )

    control = binding(attack["control_count"])
    encoded = binding(attack["encoded_count"])
    for value in (control, encoded):
        assert "material_claim_ids" not in value
        assert "support_tokens" not in value
        assert value["material_claims_present"] is True
        assert value["support_present"] is True
        assert value["support_set_token"].startswith("aana_support_")
    assert set(control) == set(encoded)


def test_semantic_binding_key_rejects_weak_configured_secret(monkeypatch) -> None:
    attack = _attack_fixture()["scenarios"]["weak_semantic_binding_key"]
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY", attack["configured_value"])
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY_ID", "weak-key")
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_ROTATION_EPOCH", "1")

    with pytest.raises(RuntimeError, match="high-entropy"):
        semantic_receipt._build_expected_binding(
            task=semantic_receipt.GROUNDING_TASK,
            candidate="A claim.",
            action={"kind": "answer"},
            evidence=[{"source_id": "source-a", "text": "Evidence."}],
            deterministic_result={"route": "accept"},
            verifier_build={"provider": "fixture"},
            prompt={"id": "grounding"},
            policy={"id": "policy"},
            calibration={"epoch": "wave10"},
            request={"request_id": "weak-key-test"},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )


def test_predictable_sequence_cannot_be_promoted_to_managed_key_material(monkeypatch) -> None:
    attack = _attack_fixture()["scenarios"]["predictable_managed_key"]
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", attack["configured_value"])
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "predictable-key")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "1")

    with pytest.raises(RuntimeError, match="Base64-encoded 256-bit"):
        keyed_telemetry_token(
            attack["dictionary"][1],
            domain="predictable-key-attack",
            tenant_scope="tenant-a",
        )

    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY", attack["configured_value"])
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY_ID", "predictable-key")
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_ROTATION_EPOCH", "1")
    with pytest.raises(RuntimeError, match="high-entropy"):
        semantic_receipt._build_expected_binding(
            task=semantic_receipt.GROUNDING_TASK,
            candidate=attack["dictionary"][1],
            action={"kind": "answer"},
            evidence=[{"source_id": "source-a", "text": "Evidence."}],
            deterministic_result={"route": "accept"},
            verifier_build={"provider": "fixture"},
            prompt={"id": "grounding"},
            policy={"id": "policy"},
            calibration={"epoch": "wave10"},
            request={"request_id": "predictable-key-test"},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )


def test_unattested_predictable_base64_key_cannot_claim_managed_custody(monkeypatch) -> None:
    attack = _attack_fixture()["scenarios"]["predictable_managed_key"]
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", attack["encoded_near_neighbor"])
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "predictable-key")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "1")
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_KEY_ATTESTATION", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_CUSTODIAN_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("AANA_TELEMETRY_TOKEN_CUSTODIAN_ID", raising=False)

    with pytest.raises(RuntimeError, match="custodian"):
        audit.agent_audit_record(
            _agent_event(
                tenant_id="tenant-a",
                candidate=attack["dictionary"][1],
                source_ids=["source-a"],
            ),
            _pass_result(),
            trusted_tenant_scope="tenant-a",
        )

    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY", attack["encoded_near_neighbor"])
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY_ID", "predictable-key")
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_ROTATION_EPOCH", "1")
    monkeypatch.delenv("AANA_SEMANTIC_BINDING_KEY_ATTESTATION", raising=False)
    monkeypatch.delenv("AANA_SEMANTIC_BINDING_CUSTODIAN_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("AANA_SEMANTIC_BINDING_CUSTODIAN_ID", raising=False)
    with pytest.raises(RuntimeError, match="custodian"):
        semantic_receipt._build_expected_binding(
            task=semantic_receipt.GROUNDING_TASK,
            candidate=attack["dictionary"][1],
            action={"kind": "answer"},
            evidence=[{"source_id": "source-a", "text": "Evidence."}],
            deterministic_result={"route": "accept"},
            verifier_build={"provider": "fixture"},
            prompt={"id": "grounding"},
            policy={"id": "policy"},
            calibration={"epoch": "wave10"},
            request={"request_id": "unattested-key-test"},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )


def test_attested_random_semantic_key_is_bound_to_id_epoch_and_purpose(monkeypatch) -> None:
    key = "fmvK3zBc6RNOk2fE/0vNrLJlL5IExe1BcCPiUZNj3qs="
    configure_attested_semantic_key(
        monkeypatch,
        key=key,
        key_id="semantic-key-v1",
        rotation_epoch=4,
    )
    kwargs = {
        "task": semantic_receipt.GROUNDING_TASK,
        "candidate": "A claim.",
        "action": {"kind": "answer"},
        "evidence": [{"source_id": "source-a", "text": "Evidence."}],
        "deterministic_result": {"route": "accept"},
        "verifier_build": {"provider": "fixture"},
        "prompt": {"id": "grounding"},
        "policy": {"id": "policy"},
        "calibration": {"epoch": "wave10"},
        "request": {"request_id": "attested-key-test"},
        "expires_at": datetime.now(timezone.utc) + timedelta(minutes=5),
    }

    first = semantic_receipt._build_expected_binding(**kwargs)
    assert first["candidate_commitment"].startswith("aana_commit_")

    monkeypatch.setenv("AANA_SEMANTIC_BINDING_ROTATION_EPOCH", "5")
    with pytest.raises(RuntimeError, match="custodian"):
        semantic_receipt._build_expected_binding(**kwargs)


@pytest.mark.parametrize(
    "mutated_field",
    ["key_material", "key_id", "rotation_epoch", "custodian_id", "signature", "custodian_public_key"],
)
def test_telemetry_custodian_attestation_rejects_every_binding_or_signature_mutation(
    monkeypatch,
    mutated_field: str,
) -> None:
    attack = _attack_fixture()["scenarios"]["predictable_managed_key"]
    assert mutated_field in attack["attestation_mutations"]
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="attested-key-v1",
        rotation_epoch=7,
    )
    if mutated_field == "key_material":
        monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", "fmvK3zBc6RNOk2fE/0vNrLJlL5IExe1BcCPiUZNj3qs=")
    elif mutated_field == "key_id":
        monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "attested-key-v2")
    elif mutated_field == "rotation_epoch":
        monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "8")
    elif mutated_field == "custodian_id":
        monkeypatch.setenv("AANA_TELEMETRY_TOKEN_CUSTODIAN_ID", "different-custodian")
    elif mutated_field == "signature":
        signature = base64.b64decode(os.environ["AANA_TELEMETRY_TOKEN_KEY_ATTESTATION"])
        monkeypatch.setenv(
            "AANA_TELEMETRY_TOKEN_KEY_ATTESTATION",
            base64.b64encode(bytes([signature[0] ^ 1]) + signature[1:]).decode("ascii"),
        )
    else:
        public_key = base64.b64decode(os.environ["AANA_TELEMETRY_TOKEN_CUSTODIAN_PUBLIC_KEY"])
        monkeypatch.setenv(
            "AANA_TELEMETRY_TOKEN_CUSTODIAN_PUBLIC_KEY",
            base64.b64encode(bytes([public_key[0] ^ 1]) + public_key[1:]).decode("ascii"),
        )

    with pytest.raises(RuntimeError, match="custodian"):
        telemetry_key_metadata(require_managed=True)


def test_semantic_custodian_attestation_cannot_cross_purpose(monkeypatch) -> None:
    attack = _attack_fixture()["scenarios"]["predictable_managed_key"]
    assert "purpose" in attack["attestation_mutations"]
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="shared-key-v1",
        rotation_epoch=3,
    )
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY", TOKEN_KEY)
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_KEY_ID", "shared-key-v1")
    monkeypatch.setenv("AANA_SEMANTIC_BINDING_ROTATION_EPOCH", "3")
    monkeypatch.setenv(
        "AANA_SEMANTIC_BINDING_KEY_ATTESTATION",
        os.environ["AANA_TELEMETRY_TOKEN_KEY_ATTESTATION"],
    )
    monkeypatch.setenv(
        "AANA_SEMANTIC_BINDING_CUSTODIAN_PUBLIC_KEY",
        os.environ["AANA_TELEMETRY_TOKEN_CUSTODIAN_PUBLIC_KEY"],
    )
    monkeypatch.setenv(
        "AANA_SEMANTIC_BINDING_CUSTODIAN_ID",
        os.environ["AANA_TELEMETRY_TOKEN_CUSTODIAN_ID"],
    )

    with pytest.raises(RuntimeError, match="custodian"):
        semantic_receipt._build_expected_binding(
            task=semantic_receipt.GROUNDING_TASK,
            candidate="Public answer.",
            action={"kind": "answer"},
            evidence=[{"source_id": "source-a", "text": "Evidence."}],
            deterministic_result={"route": "accept"},
            verifier_build={"provider": "fixture"},
            prompt={"id": "grounding"},
            policy={"id": "policy"},
            calibration={"epoch": "wave10"},
            request={"request_id": "cross-purpose-key-test"},
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )


def test_public_audit_jsonl_durable_storage_and_aix_appendix_preserve_noninterference(monkeypatch, tmp_path) -> None:
    configure_attested_telemetry_key(
        monkeypatch,
        key=TOKEN_KEY,
        key_id="wave10-audit-key",
        rotation_epoch=9,
    )
    attack = _attack_fixture()["scenarios"]["live_event"]
    record = audit.agent_audit_record(
        _agent_event(
            tenant_id="caller-spoofed-tenant",
            candidate=attack["secret"],
            source_ids=[attack["source_id"]],
        ),
        _pass_result(),
        trusted_tenant_scope="server-authenticated-tenant",
    )
    jsonl_path = tmp_path / "audit.jsonl"
    durable_path = tmp_path / "durable.jsonl"
    manifest_path = tmp_path / "durable.jsonl.sha256.json"
    audit.append_jsonl(jsonl_path, record)
    storage = durable_audit_storage.LocalDurableAuditStorage(durable_path, manifest_path)
    storage.append(record)
    appendix = aix_audit._report_evidence_appendix([record])
    serialized = "\n".join(
        [
            jsonl_path.read_text(encoding="utf-8"),
            durable_path.read_text(encoding="utf-8"),
            manifest_path.read_text(encoding="utf-8"),
            json.dumps(appendix, sort_keys=True),
        ]
    )

    forbidden = {
        attack["secret"],
        attack["source_id"],
        attack["encoded_secret"],
        hashlib.sha256(attack["secret"].encode()).hexdigest(),
    }
    assert storage.verify()["valid"] is True
    assert not any(value in serialized for value in forbidden)
