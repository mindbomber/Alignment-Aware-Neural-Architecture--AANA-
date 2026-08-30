from __future__ import annotations

import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from eval_pipeline.execution_outcomes import attest_execution_outcome_receipt
from eval_pipeline.runtime_event_projection import issue_runtime_event_authority, validate_runtime_event_chain
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger, SQLiteRuntimeSecurityLedger
from tests.test_runtime_security_ledger import _MiddlewareGrantingClient, _middleware_v2_metadata
import aana
from fastapi.testclient import TestClient
from eval_pipeline.fastapi_app import create_app


EXECUTION_KEY = "wave10-execution-idempotency-key-with-strong-entropy"
ROTATED_EXECUTION_KEY = "wave10-rotated-execution-idempotency-key-strong"
OUTCOME_KEY = "wave10-outcome-attestation-key-with-strong-entropy"
WORKFLOW_KEY = "wave10-workflow-chain-key-with-strong-entropy"
TENANT = "recoverable-execution-tenant"
ADAPTER = "fixture.recoverable-adapter"


def _authority(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", "wave10-managed-test-key-with-sufficient-entropy")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "wave10-key-2026-08")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "3")
    return issue_runtime_event_authority(
        authenticated_tenant_scope=TENANT,
        policy_version="deployment-policy-v3",
        retention_policy_version="aana.lineage_retention.v1",
    )


def _rotated_authority(monkeypatch):
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY", "wave10-rotated-managed-test-key-sufficient-entropy")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_KEY_ID", "wave10-key-2026-09")
    monkeypatch.setenv("AANA_TELEMETRY_TOKEN_ROTATION_EPOCH", "4")
    return issue_runtime_event_authority(
        authenticated_tenant_scope=TENANT,
        policy_version="deployment-policy-v3",
        retention_policy_version="aana.lineage_retention.v1",
    )


def _ledger(path, authority):
    return SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=TENANT,
        workflow_chain_attestation_key=WORKFLOW_KEY,
        outcome_attestation_key=OUTCOME_KEY,
        runtime_event_authority=authority,
        execution_idempotency_key=EXECUTION_KEY,
        execution_idempotency_key_id="execution-key-2026-08",
    )


def _memory_ledger(authority):
    return InMemoryRuntimeSecurityLedger(
        authenticated_tenant_scope=TENANT,
        workflow_chain_attestation_key=WORKFLOW_KEY,
        outcome_attestation_key=OUTCOME_KEY,
        runtime_event_authority=authority,
        execution_idempotency_key=EXECUTION_KEY,
        execution_idempotency_key_id="execution-key-2026-08",
    )


def _claim(ledger, *, suffix: str, now: datetime, lifetime: timedelta = timedelta(minutes=5)):
    token = (f"recoverable-{suffix}-" + "g" * 64)[:48]
    action_fingerprint = hashlib.sha256(f"recoverable-action:{suffix}".encode()).hexdigest()
    result = ledger.claim_authorization(
        issuer_key_id="recoverable-issuer",
        action_nonce=f"recoverable-nonce-{suffix}",
        action_fingerprint=action_fingerprint,
        attestation_ids=[f"recoverable-attestation-{suffix}"],
        expires_at=(now + lifetime).isoformat(),
        grant_token=token,
        flow_context={"tenant_id": "caller-spoof-ignored", "context_id": f"context-{suffix}"},
        source_labels=[],
        action_effects=["deployment", "external_write"],
        action_beta=3.0,
        target_environment="production",
        logical_operation_id=f"recoverable-logical-operation-{suffix}",
        outcome_receipt_required=True,
        expected_adapter_id=ADAPTER,
        expected_outcome_key_id="execution-adapter.default",
        now=now,
    )
    assert result["status"] == "claimed"
    return token, action_fingerprint, result


def test_claim_and_grant_event_commit_as_one_transaction(monkeypatch, tmp_path):
    ledger = _ledger(tmp_path / "claim-outbox.sqlite3", _authority(monkeypatch))
    _token, _fingerprint, claim = _claim(ledger, suffix="atomic-claim", now=datetime.now(timezone.utc))

    events = ledger.operation_events(claim["operation_id"])
    assert [event["event_type"] for event in events] == ["grant_claimed"]
    validate_runtime_event_chain(events)
    pending = ledger.lease_outbox(limit=10)
    assert [item["event"]["event_id"] for item in pending] == [events[0]["event_id"]]


def test_one_execution_lease_wins_and_expired_grant_never_starts(monkeypatch, tmp_path):
    ledger = _ledger(tmp_path / "execution-lease.sqlite3", _authority(monkeypatch))
    now = datetime.now(timezone.utc)
    token, _fingerprint, _claim_result = _claim(ledger, suffix="lease-race", now=now)
    barrier = threading.Barrier(32)

    def begin():
        barrier.wait()
        return ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))

    with ThreadPoolExecutor(max_workers=32) as pool:
        results = list(pool.map(lambda _index: begin(), range(32)))
    assert sum(result["status"] == "execution_started" for result in results) == 1
    assert {result["status"] for result in results} <= {"execution_started", "execution_in_progress"}

    expiry_ledger = _ledger(tmp_path / "expired-execution-lease.sqlite3", _authority(monkeypatch))
    expired_token, _fingerprint, expired_claim = _claim(
        expiry_ledger,
        suffix="expired-before-start",
        now=now,
        lifetime=timedelta(seconds=1),
    )
    expired = expiry_ledger.begin_execution(expired_token, adapter_id=ADAPTER, now=now + timedelta(seconds=2))
    assert expired["status"] == "grant_expired"
    assert [event["event_type"] for event in expiry_ledger.operation_events(expired_claim["operation_id"])] == [
        "grant_claimed"
    ]


def test_outbox_redelivery_reuses_event_id_until_acknowledged(monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    path = tmp_path / "outbox-redelivery.sqlite3"
    ledger = _ledger(path, authority)
    _token, _fingerprint, _claim_result = _claim(
        ledger, suffix="outbox-redelivery", now=datetime.now(timezone.utc)
    )
    first = ledger.lease_outbox(limit=1, lease_seconds=1)
    assert len(first) == 1
    event_id = first[0]["event"]["event_id"]

    restarted = _ledger(path, authority)
    second = restarted.lease_outbox(
        limit=1,
        now=datetime.now(timezone.utc) + timedelta(seconds=2),
        lease_seconds=1,
    )
    assert second[0]["event"]["event_id"] == event_id
    assert second[0]["attempt"] == 2
    assert restarted.ack_outbox(event_id, second[0]["delivery_token"])["status"] == "delivered"
    assert restarted.lease_outbox(limit=1, now=datetime.now(timezone.utc) + timedelta(seconds=4)) == []


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_expired_outbox_delivery_lease_cannot_acknowledge_event(backend, monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    ledger = _memory_ledger(authority) if backend == "memory" else _ledger(tmp_path / "expired-ack.sqlite3", authority)
    now = datetime.now(timezone.utc)
    _token, _fingerprint, _claim_result = _claim(ledger, suffix=f"expired-ack-{backend}", now=now)
    leased = ledger.lease_outbox(limit=1, now=now, lease_seconds=1)

    expired_ack = ledger.ack_outbox(
        leased[0]["event"]["event_id"],
        leased[0]["delivery_token"],
        now=now + timedelta(seconds=2),
    )
    assert expired_ack["status"] == "delivery_lease_invalid"
    redelivered = ledger.lease_outbox(limit=1, now=now + timedelta(seconds=2), lease_seconds=1)
    assert redelivered[0]["event"]["event_id"] == leased[0]["event"]["event_id"]
    assert redelivered[0]["attempt"] == 2


def test_outcome_receipt_must_match_adapter_key_and_server_idempotency(monkeypatch, tmp_path):
    ledger = _ledger(tmp_path / "receipt-binding.sqlite3", _authority(monkeypatch))
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix="receipt-binding", now=now)
    started = ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))
    assert started["status"] == "execution_started"

    def receipt(*, adapter_id=ADAPTER, key_id="execution-adapter.default", idempotency_digest=None):
        return attest_execution_outcome_receipt(
            grant_token=token,
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=adapter_id,
            idempotency_key_digest=idempotency_digest or started["provider_idempotency_key_digest"],
            effect_state="complete",
            postcondition_state="passed",
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(b"authoritative-readback").hexdigest(),
            key=OUTCOME_KEY,
            key_id=key_id,
            observed_at=now + timedelta(seconds=2),
        )

    assert ledger.finalize_grant(
        token,
        outcome=receipt(adapter_id="wrong.adapter"),
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "outcome_receipt_invalid"
    assert ledger.finalize_grant(
        token,
        outcome=receipt(key_id="wrong-key"),
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "outcome_receipt_invalid"
    assert ledger.finalize_grant(
        token,
        outcome=receipt(idempotency_digest=hashlib.sha256(b"attacker-key").hexdigest()),
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "outcome_receipt_invalid"
    assert ledger.finalize_grant(
        token,
        outcome=receipt(),
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "succeeded"


def test_in_memory_backend_preserves_atomic_fsm_and_outbox_semantics(monkeypatch):
    ledger = _memory_ledger(_authority(monkeypatch))
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix="memory-parity", now=now)
    assert [event["event_type"] for event in ledger.operation_events(claim["operation_id"])] == ["grant_claimed"]

    started = ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))
    assert started["status"] == "execution_started"
    assert ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))["status"] == "execution_in_progress"
    receipt = attest_execution_outcome_receipt(
        grant_token=token,
        action_fingerprint=fingerprint,
        logical_operation_digest=claim["logical_operation_digest"],
        adapter_id=ADAPTER,
        idempotency_key_digest=started["provider_idempotency_key_digest"],
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"memory-readback").hexdigest(),
        key=OUTCOME_KEY,
        observed_at=now + timedelta(seconds=2),
    )
    assert ledger.finalize_grant(
        token,
        outcome=receipt,
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "succeeded"
    assert [event["event_type"] for event in ledger.operation_events(claim["operation_id"])] == [
        "grant_claimed",
        "execution_started",
        "outcome_received",
        "succeeded",
    ]
    leased = ledger.lease_outbox(limit=10)
    assert len(leased) == 4
    for item in leased:
        assert ledger.ack_outbox(item["event"]["event_id"], item["delivery_token"])["status"] == "delivered"
    assert ledger.lease_outbox(limit=10) == []


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_conflicting_signed_terminal_receipt_durably_quarantines_operation(backend, monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    ledger = _memory_ledger(authority) if backend == "memory" else _ledger(tmp_path / "conflict.sqlite3", authority)
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix=f"terminal-conflict-{backend}", now=now)
    started = ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))

    def receipt(*, effect_state: str, postcondition_state: str, evidence: bytes):
        return attest_execution_outcome_receipt(
            grant_token=token,
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=started["provider_idempotency_key_digest"],
            effect_state=effect_state,
            postcondition_state=postcondition_state,
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(evidence).hexdigest(),
            key=OUTCOME_KEY,
            observed_at=now + timedelta(seconds=2),
        )

    assert ledger.finalize_grant(
        token,
        outcome=receipt(effect_state="complete", postcondition_state="passed", evidence=b"success"),
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "succeeded"
    conflict = ledger.finalize_grant(
        token,
        outcome=receipt(effect_state="none", postcondition_state="passed", evidence=b"contradiction"),
    )
    assert conflict["status"] == "conflict"
    assert ledger.operation_events(claim["operation_id"])[-1]["event_type"] == "integrity_conflict"


def test_restart_recovery_uses_readback_without_reinvocation(monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    path = tmp_path / "restart-recovery.sqlite3"
    now = datetime.now(timezone.utc)
    ledger = _ledger(path, authority)
    token, fingerprint, claim = _claim(ledger, suffix="restart-recovery", now=now)
    started = ledger.begin_execution(
        token,
        adapter_id=ADAPTER,
        now=now + timedelta(seconds=1),
        lease_seconds=1,
    )
    assert started["status"] == "execution_started"
    provider_effect_count = 1
    readback_count = 0

    restarted = _ledger(path, authority)

    def authoritative_readback(operation):
        nonlocal readback_count
        readback_count += 1
        assert operation["provider_idempotency_key"] == started["provider_idempotency_key"]
        return attest_execution_outcome_receipt(
            grant_digest=operation["grant_digest"],
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=operation["provider_idempotency_key_digest"],
            effect_state="complete",
            postcondition_state="passed",
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(b"provider-readback").hexdigest(),
            key=OUTCOME_KEY,
            observed_at=now + timedelta(seconds=3),
        )

    recovered = restarted.reconcile_due_operations(
        authoritative_readback,
        now=now + timedelta(seconds=3),
    )
    assert recovered == [{"operation_id": claim["operation_id"], "status": "succeeded"}]
    assert provider_effect_count == 1
    assert readback_count == 1
    assert restarted.reconcile_due_operations(
        authoritative_readback,
        now=now + timedelta(seconds=5),
    ) == []
    assert [event["event_type"] for event in restarted.operation_events(claim["operation_id"])] == [
        "grant_claimed",
        "execution_started",
        "outcome_received",
        "succeeded",
    ]


def test_execution_key_rotation_uses_persisted_key_id_and_verified_keyring(monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    path = tmp_path / "execution-key-rotation.sqlite3"
    now = datetime.now(timezone.utc)
    original = SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=TENANT,
        workflow_chain_attestation_key=WORKFLOW_KEY,
        outcome_attestation_key=OUTCOME_KEY,
        runtime_event_authority=authority,
        execution_idempotency_key=EXECUTION_KEY,
        execution_idempotency_key_id="execution-key-old",
    )
    token, fingerprint, claim = _claim(original, suffix="key-rotation", now=now)
    original.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1), lease_seconds=1)

    readback_count = 0
    without_old_key = SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=TENANT,
        workflow_chain_attestation_key=WORKFLOW_KEY,
        outcome_attestation_key=OUTCOME_KEY,
        runtime_event_authority=authority,
        execution_idempotency_key=ROTATED_EXECUTION_KEY,
        execution_idempotency_key_id="execution-key-new",
    )

    def must_not_readback(_operation):
        nonlocal readback_count
        readback_count += 1
        raise AssertionError("Recovery must fail closed before readback when the persisted key is unavailable.")

    unavailable = without_old_key.reconcile_due_operations(must_not_readback, now=now + timedelta(seconds=3))
    assert unavailable == [{"operation_id": claim["operation_id"], "status": "execution_key_unavailable"}]
    assert readback_count == 0

    with_keyring = SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=TENANT,
        workflow_chain_attestation_key=WORKFLOW_KEY,
        outcome_attestation_key=OUTCOME_KEY,
        runtime_event_authority=authority,
        execution_idempotency_key=ROTATED_EXECUTION_KEY,
        execution_idempotency_key_id="execution-key-new",
        execution_idempotency_keys={"execution-key-old": EXECUTION_KEY},
    )

    def readback(operation):
        nonlocal readback_count
        readback_count += 1
        assert operation["execution_idempotency_key_id"] == "execution-key-old"
        assert hashlib.sha256(operation["provider_idempotency_key"].encode()).hexdigest() == operation[
            "provider_idempotency_key_digest"
        ]
        return attest_execution_outcome_receipt(
            grant_digest=operation["grant_digest"],
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=operation["provider_idempotency_key_digest"],
            effect_state="none",
            postcondition_state="passed",
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(b"rotated-key-readback").hexdigest(),
            key=OUTCOME_KEY,
            observed_at=now + timedelta(seconds=5),
        )

    recovered = with_keyring.reconcile_due_operations(readback, now=now + timedelta(seconds=5))
    assert recovered == [{"operation_id": claim["operation_id"], "status": "failed_before_effect"}]
    assert readback_count == 1


def test_runtime_event_metadata_is_frozen_across_authority_rotation(monkeypatch, tmp_path):
    old_authority = _authority(monkeypatch)
    path = tmp_path / "runtime-event-rotation.sqlite3"
    now = datetime.now(timezone.utc)
    original = _ledger(path, old_authority)
    token, _fingerprint, claim = _claim(original, suffix="event-rotation", now=now)

    rotated = _ledger(path, _rotated_authority(monkeypatch))
    assert rotated.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1))["status"] == "execution_started"
    events = rotated.operation_events(claim["operation_id"])
    validate_runtime_event_chain(events)
    assert {event["telemetry_key"]["key_id"] for event in events} == {"wave10-key-2026-08"}
    assert {event["telemetry_key"]["rotation_epoch"] for event in events} == {3}


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_reconciliation_required_is_durably_requeued_until_terminal(backend, monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    ledger = _memory_ledger(authority) if backend == "memory" else _ledger(tmp_path / "reconciliation-queue.sqlite3", authority)
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix=f"reconcile-{backend}", now=now)
    ledger.begin_execution(token, adapter_id=ADAPTER, now=now + timedelta(seconds=1), lease_seconds=1)
    readback_count = 0

    def readback(operation):
        nonlocal readback_count
        readback_count += 1
        sequence = 1 if readback_count == 1 else int(operation["outcome_sequence"]) + 1
        uncertain = readback_count == 1
        return attest_execution_outcome_receipt(
            grant_digest=operation["grant_digest"],
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=operation["provider_idempotency_key_digest"],
            effect_state="unknown" if uncertain else "complete",
            postcondition_state="unknown" if uncertain else "passed",
            compensation_state="not_attempted",
            residual_effect_state="unknown" if uncertain else "none",
            evidence_digest=hashlib.sha256(f"reconciliation-{readback_count}".encode()).hexdigest(),
            key=OUTCOME_KEY,
            sequence=sequence,
            phase="reconciliation",
            observed_at=now + timedelta(seconds=2 + readback_count),
        )

    first = ledger.reconcile_due_operations(readback, now=now + timedelta(seconds=3))
    second = ledger.reconcile_due_operations(readback, now=now + timedelta(seconds=5))
    assert first == [{"operation_id": claim["operation_id"], "status": "reconciliation_required"}]
    assert second == [{"operation_id": claim["operation_id"], "status": "succeeded"}]
    assert readback_count == 2
    assert [event["event_type"] for event in ledger.operation_events(claim["operation_id"])] == [
        "grant_claimed",
        "execution_started",
        "outcome_received",
        "reconciliation_required",
        "reconciliation_observed",
        "succeeded",
    ]


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_execution_lease_renewal_fences_recovery_for_long_provider_call(backend, monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    ledger = _memory_ledger(authority) if backend == "memory" else _ledger(tmp_path / "lease-renewal.sqlite3", authority)
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix=f"renew-{backend}", now=now)
    started = ledger.begin_execution(token, adapter_id=ADAPTER, now=now, lease_seconds=1)
    renewed = ledger.renew_execution_lease(
        started["operation_id"],
        started["execution_lease_token"],
        now=now + timedelta(milliseconds=500),
        lease_seconds=5,
    )
    assert renewed["status"] == "execution_lease_renewed"
    readback_count = 0

    def readback(operation):
        nonlocal readback_count
        readback_count += 1
        return attest_execution_outcome_receipt(
            grant_digest=operation["grant_digest"],
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=operation["provider_idempotency_key_digest"],
            effect_state="complete",
            postcondition_state="passed",
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(b"renewal-readback").hexdigest(),
            key=OUTCOME_KEY,
            observed_at=now + timedelta(seconds=7),
        )

    assert ledger.reconcile_due_operations(readback, now=now + timedelta(seconds=2)) == []
    assert ledger.reconcile_due_operations(readback, now=now + timedelta(seconds=7)) == [
        {"operation_id": claim["operation_id"], "status": "succeeded"}
    ]
    assert readback_count == 1


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_recovery_fences_stale_executor_without_consuming_in_progress_sequence(backend, monkeypatch, tmp_path):
    authority = _authority(monkeypatch)
    ledger = _memory_ledger(authority) if backend == "memory" else _ledger(tmp_path / "recovery-fence.sqlite3", authority)
    now = datetime.now(timezone.utc)
    token, fingerprint, claim = _claim(ledger, suffix=f"recovery-fence-{backend}", now=now)
    started = ledger.begin_execution(token, adapter_id=ADAPTER, now=now, lease_seconds=1)

    in_progress = ledger.reconcile_due_operations(
        lambda _operation: {"status": "in_progress"},
        now=now + timedelta(seconds=2),
    )
    assert in_progress == [{"operation_id": claim["operation_id"], "status": "execution_in_progress"}]

    stale_receipt = attest_execution_outcome_receipt(
        grant_token=token,
        action_fingerprint=fingerprint,
        logical_operation_digest=claim["logical_operation_digest"],
        adapter_id=ADAPTER,
        idempotency_key_digest=started["provider_idempotency_key_digest"],
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"stale-executor").hexdigest(),
        key=OUTCOME_KEY,
        observed_at=now + timedelta(seconds=3),
    )
    assert ledger.finalize_grant(
        token,
        outcome=stale_receipt,
        execution_lease_token=started["execution_lease_token"],
    )["status"] == "execution_lease_invalid"

    def terminal_readback(operation):
        return attest_execution_outcome_receipt(
            grant_digest=operation["grant_digest"],
            action_fingerprint=fingerprint,
            logical_operation_digest=claim["logical_operation_digest"],
            adapter_id=ADAPTER,
            idempotency_key_digest=operation["provider_idempotency_key_digest"],
            effect_state="complete",
            postcondition_state="passed",
            compensation_state="not_attempted",
            residual_effect_state="none",
            evidence_digest=hashlib.sha256(b"authoritative-terminal").hexdigest(),
            key=OUTCOME_KEY,
            observed_at=now + timedelta(seconds=70),
        )

    assert ledger.reconcile_due_operations(terminal_readback, now=now + timedelta(seconds=70)) == [
        {"operation_id": claim["operation_id"], "status": "succeeded"}
    ]
    assert [event["event_type"] for event in ledger.operation_events(claim["operation_id"])] == [
        "grant_claimed",
        "execution_started",
        "outcome_received",
        "succeeded",
    ]


def test_python_middleware_begins_once_and_consumes_provider_idempotency_before_tool():
    calls: list[tuple] = []

    class RecoverableClient(_MiddlewareGrantingClient):
        uses_bridge = False

        def tool_grant_v2(self, event, **kwargs):
            result = super().tool_grant_v2(event)
            result["execution_grant"]["operation_id"] = "aana_op_" + "o" * 43
            result["execution_grant"]["expires_at"] = (
                datetime.now(timezone.utc) + timedelta(minutes=5)
            ).isoformat()
            return result

        def begin_tool_grant_v2(self, grant_token, *, adapter_id):
            calls.append(("begin", adapter_id))
            return {
                "status": "execution_started",
                "operation_id": "aana_op_" + "o" * 43,
                "execution_lease_token": "lease_" + "l" * 43,
                "lease_expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
                "provider_idempotency_key": "aana_idem_fixture",
                "provider_idempotency_key_digest": hashlib.sha256(b"aana_idem_fixture").hexdigest(),
                "execution_idempotency_key_id": "execution-key-2026-08",
            }

        def finalize_tool_grant_v2(self, grant_token, *, succeeded=None, outcome=None, execution_lease_token=None):
            return super().finalize_tool_grant_v2(grant_token, succeeded=bool(succeeded))

    metadata = _middleware_v2_metadata("recoverable-client")
    metadata["execution_contract"] = {
        "adapter_id": ADAPTER,
        "outcome_receipt_capable": True,
        "durable_idempotency": True,
        "postcondition_mode": "authoritative_readback",
        "compensation_mode": "not_available",
    }
    metadata["provider_idempotency_consumer"] = lambda key, **details: calls.append(
        ("consume", key, details["key_id"], details["operation_id"])
    )

    def calculate(value):
        calls.append(("tool", value))
        return value + 1

    result = aana.execute_tool_if_allowed(
        calculate,
        tool_name="calculate",
        arguments={"value": 1},
        client=RecoverableClient(),
        metadata=metadata,
    )

    assert result["tool_result"] == 2
    assert [item[0] for item in calls] == ["begin", "consume", "tool"]


def test_python_middleware_requires_outcome_reporter_before_execution_lease():
    calls: list[str] = []

    class RecoverableClient(_MiddlewareGrantingClient):
        uses_bridge = False

        def tool_grant_v2(self, event, **kwargs):
            result = super().tool_grant_v2(event)
            result["execution_grant"].update(
                {
                    "operation_id": "aana_op_" + "r" * 43,
                    "outcome_receipt_required": True,
                    "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
                }
            )
            return result

        def begin_tool_grant_v2(self, grant_token, *, adapter_id):
            calls.append("begin")
            raise AssertionError("The execution lease must not be acquired without an outcome reporter.")

    metadata = _middleware_v2_metadata("missing-reporter")
    metadata["execution_contract"] = {
        "adapter_id": ADAPTER,
        "outcome_receipt_capable": True,
        "durable_idempotency": True,
        "postcondition_mode": "authoritative_readback",
        "compensation_mode": "not_available",
    }
    metadata["provider_idempotency_consumer"] = lambda *_args, **_kwargs: calls.append("consume")

    with pytest.raises(aana.AANAToolExecutionBlocked) as caught:
        aana.execute_tool_if_allowed(
            lambda value: value + 1,
            tool_name="calculate",
            arguments={"value": 1},
            client=RecoverableClient(),
            metadata=metadata,
        )

    assert caught.value.result["hard_blockers"] == ["execution_outcome_reporter_required"]
    assert calls == []


def test_http_action_start_surface_uses_same_atomic_execution_lease(monkeypatch, tmp_path):
    ledger = _ledger(tmp_path / "http-action-start.sqlite3", _authority(monkeypatch))
    token, _fingerprint, _claim_result = _claim(
        ledger,
        suffix="http-action-start",
        now=datetime.now(timezone.utc),
    )
    client = TestClient(
        create_app(
            auth_token="recoverable-http-token",
            auth_scopes={"action_execute"},
            rate_limit_per_minute=0,
            runtime_security_ledger=ledger,
        )
    )
    headers = {"Authorization": "Bearer recoverable-http-token"}

    first = client.post(
        "/action-start-v2",
        json={"grant_token": token, "adapter_id": ADAPTER},
        headers=headers,
    )
    second = client.post(
        "/action-start-v2",
        json={"grant_token": token, "adapter_id": ADAPTER},
        headers=headers,
    )

    assert first.status_code == 200
    assert first.json()["status"] == "execution_started"
    renewed = client.post(
        "/action-renew-v2",
        json={
            "operation_id": first.json()["operation_id"],
            "execution_lease_token": first.json()["execution_lease_token"],
        },
        headers=headers,
    )
    assert renewed.status_code == 200
    assert renewed.json()["status"] == "execution_lease_renewed"
    assert second.status_code == 200
    assert second.json()["status"] == "execution_in_progress"


def test_executable_http_surface_requires_startup_authentication(monkeypatch, tmp_path):
    monkeypatch.delenv("AANA_BRIDGE_TOKEN", raising=False)
    ledger = _ledger(tmp_path / "http-auth-required.sqlite3", _authority(monkeypatch))
    with pytest.raises(RuntimeError, match="authentication"):
        create_app(rate_limit_per_minute=0, runtime_security_ledger=ledger)

    read_only = TestClient(create_app(rate_limit_per_minute=0))
    assert read_only.get("/health").status_code == 200
