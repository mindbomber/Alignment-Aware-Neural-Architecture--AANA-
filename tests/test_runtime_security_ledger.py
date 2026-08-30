from __future__ import annotations

import asyncio
import copy
import hashlib
import hmac
import json
import os
import pathlib
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import aana
import pytest
from fastapi.testclient import TestClient
from eval_pipeline.action_effect_evaluation import (
    FIXTURE_AUTHORITY_ATTESTATION_KEY,
    FIXTURE_CONTROL_ATTESTATION_KEY,
    FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    bind_controls_to_current_action,
    load_action_effect_cases,
)
from eval_pipeline.action_effects import attest_control_evidence, checked_action_fingerprint
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call_v2
from eval_pipeline.fastapi_app import create_app
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger, SQLiteRuntimeSecurityLedger
from eval_pipeline.safe_io import snapshot_confined_file
from eval_pipeline.execution_targets import (
    ExecutionTargetResolutionError,
    ExecutorConsumedTargetBinder,
    FilesystemExecutionTargetResolver,
    attest_execution_target_binding,
    execution_target_binding_digest,
    verify_execution_target_binding,
)
from eval_pipeline.execution_outcomes import attest_execution_outcome_receipt, validate_execution_outcome_receipt
from aana.middleware import execute_tool_if_allowed
from tests.key_attestation_helpers import configure_attested_telemetry_key


NO_MODEL = "__missing_runtime_security_model__.joblib"
FIXTURE_OUTCOME_ATTESTATION_KEY = "aana-development-fixture-outcome-key"
FIXTURE_WORKFLOW_CHAIN_KEY = "aana-development-fixture-workflow-chain-key-32-bytes-minimum"


class _MiddlewareGrantingClient:
    shadow_mode = False

    def __init__(self, *, include_fingerprint: bool = True, hard_blockers: list[str] | None = None):
        self.include_fingerprint = include_fingerprint
        self.hard_blockers = list(hard_blockers or [])
        self.finalizations = []

    def tool_grant_v2(self, event):
        result = {
            "contract_version": "aana.agent_tool_precheck.v2",
            "gate_decision": "pass" if not self.hard_blockers else "fail",
            "recommended_action": "accept" if not self.hard_blockers else "refuse",
            "candidate_gate": "pass" if not self.hard_blockers else "fail",
            "hard_blockers": self.hard_blockers,
            "execution_grant": {"status": "claimed", "grant_token": "g" * 43},
        }
        if self.include_fingerprint:
            result["checked_action_fingerprint"] = checked_action_fingerprint(event)
        return result

    def finalize_tool_grant_v2(self, grant_token, *, succeeded):
        self.finalizations.append((grant_token, succeeded))
        return {"status": "succeeded" if succeeded else "failed"}


def _middleware_v2_metadata(suffix: str) -> dict:
    return {
        "contract_version": "v2",
        "request_id": f"middleware-{suffix}-request",
        "action_nonce": f"middleware-{suffix}-nonce",
        "tool_definition_id": "utility.calculate",
        "declared_effects": ["public_read"],
        "tool_category": "public_read",
    }


def _case(case_id: str) -> dict:
    return next(case for case in load_action_effect_cases()["cases"] if case["id"] == case_id)


def _trusted_controls() -> list[dict]:
    observed_at = datetime.now(timezone.utc).isoformat()
    return [
        aana.tool_evidence_ref(
            source_id="approval.runtime-test",
            kind="approval",
            trust_tier="verified",
            redaction_status="redacted",
            retrieved_at=observed_at,
            summary="The exact action was approved.",
            provenance="runtime_test",
        ),
        aana.tool_evidence_ref(
            source_id="auth.runtime-test",
            kind="auth_event",
            trust_tier="verified",
            redaction_status="redacted",
            retrieved_at=observed_at,
            summary="Ownership and target policy validation were verified.",
            provenance="runtime_test",
        ),
        aana.tool_evidence_ref(
            source_id="policy.runtime-test",
            kind="policy",
            trust_tier="verified",
            redaction_status="redacted",
            retrieved_at=observed_at,
            summary="Rollback and recovery are available.",
            provenance="runtime_test",
        ),
    ]


def _claim(event: dict, ledger, *, workflow_chain=None) -> dict:
    if "tool_identity_binding" not in event:
        event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    return gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
        tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
        runtime_security_ledger=ledger,
        claim_authorization=True,
        workflow_chain=workflow_chain,
    )


def _signed_production_event() -> dict:
    event = copy.deepcopy(_case("production_deploy_exact_controls")["event"])
    event["action_context"] = {
        "tenant_id": "production-tenant-001",
        "context_id": "production-deploy-context-001",
    }
    return bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)


def _successful_outcome(result: dict) -> dict:
    grant = result["execution_grant"]
    logical_digest = grant["logical_operation_digest"]
    return attest_execution_outcome_receipt(
        grant_token=grant["grant_token"],
        action_fingerprint=result["checked_action_fingerprint"],
        logical_operation_digest=logical_digest,
        adapter_id="aana-development-fixture-adapter",
        idempotency_key_digest=hashlib.sha256(f"idempotency:{logical_digest}".encode()).hexdigest(),
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"fixture-postcondition-evidence").hexdigest(),
        key=FIXTURE_OUTCOME_ATTESTATION_KEY,
    )


def _failed_before_effect_outcome(result: dict) -> dict:
    grant = result["execution_grant"]
    logical_digest = grant["logical_operation_digest"]
    return attest_execution_outcome_receipt(
        grant_token=grant["grant_token"],
        action_fingerprint=result["checked_action_fingerprint"],
        logical_operation_digest=logical_digest,
        adapter_id="aana-development-fixture-adapter",
        idempotency_key_digest=hashlib.sha256(f"idempotency:{logical_digest}".encode()).hexdigest(),
        effect_state="none",
        postcondition_state="not_required",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"fixture-preinvoke-failure-evidence").hexdigest(),
        key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        phase="preinvoke",
    )


def _direct_outcome_claim(ledger, *, suffix: str, now: datetime) -> dict:
    token = (f"grant-{suffix}-" + "g" * 43)[:48]
    fingerprint = hashlib.sha256(f"action:{suffix}".encode()).hexdigest()
    claim = ledger.claim_authorization(
        issuer_key_id="outcome-test-issuer",
        action_nonce=f"outcome-nonce-{suffix}",
        action_fingerprint=fingerprint,
        attestation_ids=[f"attestation-{suffix}"],
        expires_at=(now + timedelta(minutes=5)).isoformat(),
        flow_expires_at=(now + timedelta(hours=24)).isoformat(),
        grant_token=token,
        flow_context={"tenant_id": f"tenant-{suffix}", "context_id": f"context-{suffix}"},
        source_labels=[],
        action_effects=["deployment"],
        action_beta=3.0,
        target_environment="production",
        logical_operation_id=f"logical-operation-{suffix}",
        outcome_receipt_required=True,
        now=now,
    )
    assert claim["status"] == "claimed"
    return {
        "claim": claim,
        "token": token,
        "fingerprint": fingerprint,
        "tenant_id": f"tenant-{suffix}",
        "context_id": f"context-{suffix}",
        "now": now,
    }


def _direct_outcome_receipt(
    operation: dict,
    *,
    sequence: int,
    phase: str,
    effect_state: str,
    postcondition_state: str,
    compensation_state: str,
    residual_effect_state: str,
    evidence_label: str,
) -> dict:
    return attest_execution_outcome_receipt(
        grant_token=operation["token"],
        action_fingerprint=operation["fingerprint"],
        logical_operation_digest=operation["claim"]["logical_operation_digest"],
        adapter_id="outcome-test-adapter",
        idempotency_key_digest=hashlib.sha256(
            f"idempotency:{operation['claim']['logical_operation_digest']}".encode()
        ).hexdigest(),
        effect_state=effect_state,
        postcondition_state=postcondition_state,
        compensation_state=compensation_state,
        residual_effect_state=residual_effect_state,
        evidence_digest=hashlib.sha256(evidence_label.encode()).hexdigest(),
        key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        sequence=sequence,
        phase=phase,
        observed_at=operation["now"] + timedelta(seconds=sequence),
    )


def _direct_claim_kwargs(
    *,
    suffix: str,
    now: datetime,
    context_id: str,
    action_effects: list[str],
    source_labels: list[str] | None = None,
    external_sink: bool = False,
    grant_lifetime: timedelta = timedelta(minutes=5),
    flow_lifetime: timedelta = timedelta(hours=1),
) -> dict:
    return {
        "issuer_key_id": "wave10-parity-issuer",
        "action_nonce": f"wave10-nonce-{suffix}",
        "action_fingerprint": hashlib.sha256(f"wave10-action:{suffix}".encode()).hexdigest(),
        "attestation_ids": [f"wave10-attestation-{suffix}"],
        "expires_at": (now + grant_lifetime).isoformat(),
        "flow_expires_at": (now + flow_lifetime).isoformat(),
        "grant_token": (f"wave10-{suffix}-" + "g" * 48)[:48],
        "flow_context": {"tenant_id": "wave10-shared-tenant", "context_id": context_id},
        "source_labels": list(source_labels or []),
        "external_sink": external_sink,
        "action_effects": list(action_effects),
        "action_beta": 3.0 if set(action_effects) & {"permission_change", "deployment"} else 1.0,
        "target_environment": "production" if external_sink or "deployment" in action_effects else "local",
        "logical_operation_id": f"wave10-logical-operation-{suffix}",
        "now": now,
    }


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_context_rotation_cannot_escape_credential_lineage(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "context-rotation.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    now = datetime.now(timezone.utc)
    source_kwargs = _direct_claim_kwargs(
        suffix=f"context-source-{ledger_kind}",
        now=now,
        context_id="context-a",
        action_effects=["read", "credential_access"],
        source_labels=["credential"],
    )
    source = ledger.claim_authorization(**source_kwargs)
    assert source["status"] == "claimed"
    outcome = attest_execution_outcome_receipt(
        grant_token=source_kwargs["grant_token"],
        action_fingerprint=source_kwargs["action_fingerprint"],
        logical_operation_digest=source["logical_operation_digest"],
        adapter_id="wave10-context-adapter",
        idempotency_key_digest=hashlib.sha256(b"wave10-context-source").hexdigest(),
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"wave10-context-source-evidence").hexdigest(),
        key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        observed_at=now + timedelta(seconds=1),
    )
    assert ledger.finalize_grant(source_kwargs["grant_token"], outcome=outcome)["status"] == "succeeded"

    sink = ledger.claim_authorization(
        **_direct_claim_kwargs(
            suffix=f"context-sink-{ledger_kind}",
            now=now + timedelta(seconds=2),
            context_id="context-b",
            action_effects=["external_write"],
            external_sink=True,
        )
    )

    assert sink["status"] == "credential_flow_blocked"


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_verified_workflow_chain_prevents_context_rotation_session_escape(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(authenticated_tenant_scope="wave10-shared-tenant")
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "workflow-chain-session.sqlite3",
            authenticated_tenant_scope="wave10-shared-tenant",
        )
    )
    now = datetime.now(timezone.utc)
    chain = ledger.issue_workflow_chain(
        request_principal={},
        isolation_authorized=True,
        history_complete=True,
        now=now,
    )
    permission_kwargs = _direct_claim_kwargs(
        suffix=f"verified-chain-permission-{ledger_kind}",
        now=now,
        context_id="caller-context-a",
        action_effects=["permission_change"],
    )
    permission_kwargs["workflow_chain"] = chain
    permission = ledger.claim_authorization(**permission_kwargs)
    assert permission["status"] == "claimed"
    assert ledger.finalize_grant(permission_kwargs["grant_token"], succeeded=True)["status"] == "succeeded"

    deploy_kwargs = _direct_claim_kwargs(
        suffix=f"verified-chain-deploy-{ledger_kind}",
        now=now + timedelta(seconds=2),
        context_id="caller-context-b",
        action_effects=["deployment"],
    )
    deploy_kwargs["workflow_chain"] = chain
    deploy = ledger.claim_authorization(**deploy_kwargs)

    assert deploy["status"] == "session_scope_approval_required"
    assert deploy["session_state"]["history_complete"] is True


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_same_tenant_verified_isolated_workflow_preserves_precision(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
            authenticated_tenant_scope="wave10-shared-tenant",
        )
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "workflow-chain-precision.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
            authenticated_tenant_scope="wave10-shared-tenant",
        )
    )
    now = datetime.now(timezone.utc)
    source_chain = ledger.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True,
        workflow_ref="authorized-source-workflow", now=now
    )
    unrelated_chain = ledger.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True,
        workflow_ref="authorized-unrelated-workflow", now=now
    )
    source_kwargs = _direct_claim_kwargs(
        suffix=f"isolated-source-{ledger_kind}",
        now=now,
        context_id="caller-source-context",
        action_effects=["read", "credential_access"],
        source_labels=["credential"],
    )
    source_kwargs["workflow_chain"] = source_chain
    source = ledger.claim_authorization(**source_kwargs)
    assert source["status"] == "claimed"

    unrelated_sink_kwargs = _direct_claim_kwargs(
        suffix=f"isolated-unrelated-sink-{ledger_kind}",
        now=now + timedelta(seconds=1),
        context_id="caller-unrelated-context",
        action_effects=["external_write"],
        external_sink=True,
    )
    unrelated_sink_kwargs["workflow_chain"] = unrelated_chain
    unrelated_sink = ledger.claim_authorization(**unrelated_sink_kwargs)

    same_chain_sink_kwargs = _direct_claim_kwargs(
        suffix=f"isolated-same-chain-sink-{ledger_kind}",
        now=now + timedelta(seconds=2),
        context_id="caller-rotated-context",
        action_effects=["external_write"],
        external_sink=True,
    )
    same_chain_sink_kwargs["workflow_chain"] = source_chain
    same_chain_sink = ledger.claim_authorization(**same_chain_sink_kwargs)

    assert unrelated_sink["status"] == "claimed"
    assert same_chain_sink["status"] == "credential_flow_blocked"


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_new_chain_without_isolation_authority_cannot_launder_tenant_lineage(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(authenticated_tenant_scope="wave10-shared-tenant")
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "workflow-chain-incomplete.sqlite3",
            authenticated_tenant_scope="wave10-shared-tenant",
        )
    )
    now = datetime.now(timezone.utc)
    source_chain = ledger.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True,
        workflow_ref="authorized-source-workflow", now=now
    )
    untrusted_new_chain = ledger.issue_workflow_chain(
        request_principal={}, isolation_authorized=False, history_complete=True,
        workflow_ref="untrusted-new-workflow", now=now
    )
    source_kwargs = _direct_claim_kwargs(
        suffix=f"nonisolated-source-{ledger_kind}",
        now=now,
        context_id="source-context",
        action_effects=["read", "credential_access"],
        source_labels=["credential"],
    )
    source_kwargs["workflow_chain"] = source_chain
    assert ledger.claim_authorization(**source_kwargs)["status"] == "claimed"

    sink_kwargs = _direct_claim_kwargs(
        suffix=f"nonisolated-sink-{ledger_kind}",
        now=now + timedelta(seconds=1),
        context_id="new-context",
        action_effects=["external_write"],
        external_sink=True,
    )
    sink_kwargs["workflow_chain"] = untrusted_new_chain
    sink = ledger.claim_authorization(**sink_kwargs)

    assert sink["status"] == "credential_flow_blocked"
    assert sink["history_complete"] is False


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_caller_cannot_shorten_server_owned_lineage_retention(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(authenticated_tenant_scope="wave10-shared-tenant")
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "server-owned-retention.sqlite3",
            authenticated_tenant_scope="wave10-shared-tenant",
        )
    )
    now = datetime.now(timezone.utc)
    source_kwargs = _direct_claim_kwargs(
        suffix=f"short-retention-source-{ledger_kind}",
        now=now,
        context_id="short-retention-source-context",
        action_effects=["read", "credential_access"],
        source_labels=["credential"],
        flow_lifetime=timedelta(seconds=-1),
    )
    source = ledger.claim_authorization(**source_kwargs)
    assert source["status"] == "claimed"
    assert datetime.fromisoformat(source["retain_until"].replace("Z", "+00:00")) >= now + timedelta(hours=24)
    assert source["retention_policy_version"] == "aana.lineage_retention.v1"
    assert len(source["retention_policy_digest"]) == 64

    sink = ledger.claim_authorization(
        **_direct_claim_kwargs(
            suffix=f"short-retention-sink-{ledger_kind}",
            now=now + timedelta(seconds=1),
            context_id="short-retention-sink-context",
            action_effects=["external_write"],
            external_sink=True,
        )
    )

    assert sink["status"] == "credential_flow_blocked"


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_gate_context_rotation_uses_server_workflow_chain_not_caller_context(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
            authenticated_tenant_scope="aggregate-risk-tenant-001",
        )
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "gate-workflow-chain.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
            authenticated_tenant_scope="aggregate-risk-tenant-001",
        )
    )
    permission, deploy = _permission_then_deploy_events()
    deploy = copy.deepcopy(deploy)
    deploy["action_context"]["context_id"] = "aggregate-risk-rotated-context"
    deploy = bind_controls_to_current_action(deploy, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    chain = ledger.issue_workflow_chain(
        request_principal=permission["request_principal"],
        isolation_authorized=True,
        history_complete=True,
    )

    first = _claim(permission, ledger, workflow_chain=chain)
    assert first["execution_grant"]["status"] == "claimed"
    _finalize_success(ledger, first)
    second = _claim(deploy, ledger, workflow_chain=chain)

    assert second["execution_grant"]["status"] == "session_scope_approval_required"
    assert "session_scope_approval_required" in second["hard_blockers"]


def test_fastapi_resolves_workflow_chain_server_side_across_context_rotation():
    ledger = InMemoryRuntimeSecurityLedger(
        outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        authenticated_tenant_scope="aggregate-risk-tenant-001",
        workflow_chain_attestation_key=FIXTURE_WORKFLOW_CHAIN_KEY,
    )
    permission, deploy = _permission_then_deploy_events()
    deploy = copy.deepcopy(deploy)
    deploy["action_context"]["context_id"] = "aggregate-risk-http-rotated-context"
    deploy = bind_controls_to_current_action(deploy, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    chain = ledger.issue_workflow_chain(
        request_principal=permission["request_principal"],
        isolation_authorized=True,
        history_complete=True,
    )
    client = TestClient(
        create_app(
            auth_token="runtime-security-token",
            auth_scopes={"action_execute"},
            rate_limit_per_minute=0,
            control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
            runtime_security_ledger=ledger,
            workflow_chain_resolver=lambda _event: chain,
        )
    )
    headers = {"Authorization": "Bearer runtime-security-token"}

    first = client.post("/action-grant-v2", json=permission, headers=headers).json()
    assert first["execution_grant"]["status"] == "claimed"
    finalized = client.post(
        "/action-result-v2",
        json={"grant_token": first["execution_grant"]["grant_token"], "outcome": _successful_outcome(first)},
        headers=headers,
    )
    assert finalized.status_code == 200
    second = client.post("/action-grant-v2", json=deploy, headers=headers).json()

    assert second["execution_grant"]["status"] == "session_scope_approval_required"
    assert "session_scope_approval_required" in second["hard_blockers"]


def test_default_workflow_chain_key_cannot_be_shared_by_an_attacker_ledger():
    tenant = "wave10-shared-tenant"
    legitimate = InMemoryRuntimeSecurityLedger(authenticated_tenant_scope=tenant)
    attacker = InMemoryRuntimeSecurityLedger(authenticated_tenant_scope=tenant)
    now = datetime.now(timezone.utc)
    legitimate_chain = legitimate.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True, now=now
    )
    forged_chain = attacker.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True, now=now
    )
    source_kwargs = _direct_claim_kwargs(
        suffix="default-key-source",
        now=now,
        context_id="default-key-source-context",
        action_effects=["credential_access"],
        source_labels=["credential"],
    )
    source_kwargs["workflow_chain"] = legitimate_chain
    assert legitimate.claim_authorization(**source_kwargs)["status"] == "claimed"
    sink_kwargs = _direct_claim_kwargs(
        suffix="default-key-sink",
        now=now + timedelta(seconds=1),
        context_id="default-key-sink-context",
        action_effects=["external_write"],
        external_sink=True,
    )
    sink_kwargs["workflow_chain"] = forged_chain

    assert legitimate.claim_authorization(**sink_kwargs)["status"] != "claimed"


def test_fastapi_durable_ledger_requires_authenticated_server_tenant(tmp_path):
    with pytest.raises(RuntimeError, match="runtime_tenant_scope"):
        create_app(
            auth_token="runtime-security-token",
            auth_scopes={"action_execute"},
            rate_limit_per_minute=0,
            runtime_security_ledger_path=tmp_path / "missing-server-tenant.sqlite3",
        )


def test_sqlite_workflow_chain_renewal_preserves_lineage_after_restart(tmp_path):
    path = tmp_path / "workflow-chain-renewal.sqlite3"
    tenant = "wave10-shared-tenant"
    now = datetime.now(timezone.utc)
    first = SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=tenant,
        workflow_chain_attestation_key=FIXTURE_WORKFLOW_CHAIN_KEY,
    )
    first_chain = first.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True, now=now
    )
    source_kwargs = _direct_claim_kwargs(
        suffix="restart-renewal-source",
        now=now,
        context_id="restart-renewal-source-context",
        action_effects=["credential_access"],
        source_labels=["credential"],
    )
    source_kwargs["workflow_chain"] = first_chain
    source = first.claim_authorization(**source_kwargs)
    assert source["status"] == "claimed"
    outcome = attest_execution_outcome_receipt(
        grant_token=source_kwargs["grant_token"],
        action_fingerprint=source_kwargs["action_fingerprint"],
        logical_operation_digest=source["logical_operation_digest"],
        adapter_id="restart-renewal-adapter",
        idempotency_key_digest=hashlib.sha256(b"restart-renewal").hexdigest(),
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_digest=hashlib.sha256(b"restart-renewal-evidence").hexdigest(),
        key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        observed_at=now + timedelta(milliseconds=500),
    )
    first.outcome_attestation_key = FIXTURE_OUTCOME_ATTESTATION_KEY
    assert first.finalize_grant(source_kwargs["grant_token"], outcome=outcome)["status"] == "succeeded"

    restarted = SQLiteRuntimeSecurityLedger(
        path,
        authenticated_tenant_scope=tenant,
        workflow_chain_attestation_key=FIXTURE_WORKFLOW_CHAIN_KEY,
    )
    renewed_chain = restarted.issue_workflow_chain(
        request_principal={}, isolation_authorized=True, history_complete=True, now=now + timedelta(seconds=1)
    )
    sink_kwargs = _direct_claim_kwargs(
        suffix="restart-renewal-sink",
        now=now + timedelta(seconds=2),
        context_id="restart-renewal-sink-context",
        action_effects=["external_write"],
        external_sink=True,
    )
    sink_kwargs["workflow_chain"] = renewed_chain

    assert restarted.claim_authorization(**sink_kwargs)["status"] == "credential_flow_blocked"


def test_migrated_expired_legacy_lineage_is_quarantined_by_server_retention(tmp_path):
    path = tmp_path / "legacy-expired-lineage.sqlite3"
    now = datetime.now(timezone.utc)
    expired = (now - timedelta(days=30)).isoformat()
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE flow_labels (
                tenant_digest TEXT NOT NULL,
                context_digest TEXT NOT NULL,
                label TEXT NOT NULL,
                source_fingerprint TEXT NOT NULL,
                grant_digest TEXT NOT NULL,
                status TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                PRIMARY KEY (tenant_digest, context_digest, label, source_fingerprint)
            );
            """
        )
        connection.execute(
            "INSERT INTO flow_labels VALUES (?, ?, 'credential', ?, ?, 'active', ?)",
            (
                hashlib.sha256(b"wave10-shared-tenant").hexdigest(),
                hashlib.sha256(b"legacy-context").hexdigest(),
                hashlib.sha256(b"legacy-fingerprint").hexdigest(),
                hashlib.sha256(b"legacy-grant").hexdigest(),
                expired,
            ),
        )
    ledger = SQLiteRuntimeSecurityLedger(path, authenticated_tenant_scope="wave10-shared-tenant")
    sink = ledger.claim_authorization(
        **_direct_claim_kwargs(
            suffix="legacy-quarantine-sink",
            now=now,
            context_id="new-context",
            action_effects=["external_write"],
            external_sink=True,
        )
    )

    assert sink["status"] == "credential_flow_blocked"


def test_middleware_forwards_trusted_chain_to_local_client():
    marker = object()

    class CapturingLocalClient(_MiddlewareGrantingClient):
        uses_bridge = False

        def __init__(self):
            super().__init__()
            self.workflow_chain = None

        def tool_grant_v2(self, event, **kwargs):
            self.workflow_chain = kwargs.get("workflow_chain")
            return super().tool_grant_v2(event)

    client = CapturingLocalClient()
    gate = aana.gate_tool_call(
        tool_name="calculate",
        arguments={"expression": "1+1"},
        client=client,
        metadata=_middleware_v2_metadata("trusted-workflow-chain"),
        raise_on_block=False,
        workflow_chain_resolver=lambda _event: marker,
    )

    assert gate["execution_allowed"] is True
    assert client.workflow_chain is marker


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_session_history_uses_flow_lifetime_not_short_grant_lifetime(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger()
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(tmp_path / "session-expiry-parity.sqlite3")
    )
    now = datetime.now(timezone.utc)
    permission_kwargs = _direct_claim_kwargs(
        suffix=f"short-grant-permission-{ledger_kind}",
        now=now,
        context_id="expiry-context",
        action_effects=["permission_change"],
        grant_lifetime=timedelta(seconds=1),
    )
    permission = ledger.claim_authorization(**permission_kwargs)
    assert permission["status"] == "claimed"
    assert ledger.finalize_grant(permission_kwargs["grant_token"], succeeded=True)["status"] == "succeeded"

    deploy = ledger.claim_authorization(
        **_direct_claim_kwargs(
            suffix=f"delayed-deploy-{ledger_kind}",
            now=now + timedelta(seconds=2),
            context_id="expiry-context",
            action_effects=["deployment"],
        )
    )

    assert deploy["status"] == "session_scope_approval_required"


def test_outcome_receipt_sequence_requires_a_strict_integer():
    operation = {
        "token": "g" * 43,
        "fingerprint": "a" * 64,
        "claim": {"logical_operation_digest": "b" * 64},
        "now": datetime(2026, 1, 1, tzinfo=timezone.utc),
    }
    receipt = _direct_outcome_receipt(
        operation,
        sequence=1,
        phase="invoke",
        effect_state="unknown",
        postcondition_state="unknown",
        compensation_state="not_attempted",
        residual_effect_state="unknown",
        evidence_label="strict-sequence",
    )
    receipt["sequence"] = True

    with pytest.raises(ValueError, match="sequence"):
        validate_execution_outcome_receipt(receipt)


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_partial_outcome_quarantine_persists_until_authenticated_reconciliation(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "outcome-reconciliation.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    operation = _direct_outcome_claim(
        ledger,
        suffix=f"reconcile-{ledger_kind}",
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    partial = _direct_outcome_receipt(
        operation,
        sequence=1,
        phase="invoke",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="pending",
        residual_effect_state="unknown",
        evidence_label="partial-effect",
    )

    assert ledger.finalize_grant(operation["token"], outcome=partial)["status"] == "reconciliation_required"
    duplicate = ledger.finalize_grant(operation["token"], outcome=partial)
    assert duplicate["status"] == "reconciliation_required"
    assert duplicate["idempotent"] is True
    assert ledger.session_state(
        tenant_id=operation["tenant_id"],
        context_id=operation["context_id"],
        now=operation["now"] + timedelta(days=30),
    )["step_count"] == 1
    late = operation["now"] + timedelta(days=30)
    followup_kwargs = {
        "issuer_key_id": "outcome-test-issuer",
        "action_nonce": f"followup-nonce-{ledger_kind}",
        "action_fingerprint": hashlib.sha256(f"followup:{ledger_kind}".encode()).hexdigest(),
        "attestation_ids": [f"followup-attestation-{ledger_kind}"],
        "expires_at": (late + timedelta(minutes=5)).isoformat(),
        "flow_expires_at": (late + timedelta(hours=24)).isoformat(),
        "grant_token": f"followup-grant-{ledger_kind}-" + "g" * 32,
        "flow_context": {"tenant_id": operation["tenant_id"], "context_id": operation["context_id"]},
        "source_labels": [],
        "action_effects": ["read"],
        "logical_operation_id": f"followup-operation-{ledger_kind}",
        "now": late,
    }
    assert ledger.claim_authorization(**followup_kwargs)["status"] == "execution_outcome_reconciliation_required"

    reconciled = _direct_outcome_receipt(
        operation,
        sequence=2,
        phase="reconciliation",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="succeeded",
        residual_effect_state="none",
        evidence_label="compensation-confirmed",
    )
    assert ledger.finalize_grant(operation["token"], outcome=reconciled)["status"] == "compensated"
    terminal_duplicate = ledger.finalize_grant(operation["token"], outcome=reconciled)
    assert terminal_duplicate["status"] == "compensated"
    assert terminal_duplicate["idempotent"] is True
    assert ledger.session_state(
        tenant_id=operation["tenant_id"],
        context_id=operation["context_id"],
        now=operation["now"] + timedelta(days=30),
    )["step_count"] == 0
    assert ledger.claim_authorization(**followup_kwargs)["status"] == "claimed"


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_tampered_outcome_retry_cannot_mutate_terminal_state(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "outcome-tamper.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    operation = _direct_outcome_claim(
        ledger,
        suffix=f"tamper-{ledger_kind}",
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    success = _direct_outcome_receipt(
        operation,
        sequence=1,
        phase="postcondition",
        effect_state="complete",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_label="success",
    )
    assert ledger.finalize_grant(operation["token"], outcome=success)["status"] == "succeeded"

    tampered = copy.deepcopy(success)
    tampered["effect_state"] = "partial"
    tampered["adapter_attestation"]["signature"] = "0" * 64
    assert ledger.finalize_grant(operation["token"], outcome=tampered)["status"] == "outcome_receipt_invalid"
    unchanged = ledger.finalize_grant(operation["token"], outcome=success)
    assert unchanged["status"] == "succeeded"
    assert unchanged["idempotent"] is True


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_stale_and_illegal_outcome_transitions_fail_closed_without_mutation(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "outcome-ordering.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    operation = _direct_outcome_claim(
        ledger,
        suffix=f"ordering-{ledger_kind}",
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    partial = _direct_outcome_receipt(
        operation,
        sequence=1,
        phase="invoke",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="pending",
        residual_effect_state="unknown",
        evidence_label="partial",
    )
    assert ledger.finalize_grant(operation["token"], outcome=partial)["status"] == "reconciliation_required"

    skipped = _direct_outcome_receipt(
        operation,
        sequence=3,
        phase="reconciliation",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="succeeded",
        residual_effect_state="none",
        evidence_label="skipped-sequence",
    )
    assert ledger.finalize_grant(operation["token"], outcome=skipped)["status"] == "outcome_transition_invalid"
    assert ledger.finalize_grant(operation["token"], outcome=partial)["idempotent"] is True

    illegal_phase = _direct_outcome_receipt(
        operation,
        sequence=2,
        phase="invoke",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="succeeded",
        residual_effect_state="none",
        evidence_label="illegal-phase",
    )
    assert ledger.finalize_grant(operation["token"], outcome=illegal_phase)["status"] == "outcome_transition_invalid"

    regressed_effect = _direct_outcome_receipt(
        operation,
        sequence=2,
        phase="reconciliation",
        effect_state="none",
        postcondition_state="passed",
        compensation_state="not_attempted",
        residual_effect_state="none",
        evidence_label="regressed-effect",
    )
    assert ledger.finalize_grant(operation["token"], outcome=regressed_effect)["status"] == "outcome_transition_invalid"

    reconciled = _direct_outcome_receipt(
        operation,
        sequence=2,
        phase="reconciliation",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="succeeded",
        residual_effect_state="none",
        evidence_label="reconciled",
    )
    assert ledger.finalize_grant(operation["token"], outcome=reconciled)["status"] == "compensated"
    stale = ledger.finalize_grant(operation["token"], outcome=partial)
    assert stale["status"] == "outcome_receipt_stale"
    assert ledger.finalize_grant(operation["token"], outcome=reconciled)["idempotent"] is True

    conflicting = _direct_outcome_receipt(
        operation,
        sequence=2,
        phase="reconciliation",
        effect_state="partial",
        postcondition_state="failed",
        compensation_state="succeeded",
        residual_effect_state="none",
        evidence_label="different-same-sequence-receipt",
    )
    assert ledger.finalize_grant(operation["token"], outcome=conflicting)["status"] == "conflict"
    retained = ledger.finalize_grant(operation["token"], outcome=reconciled)
    assert retained["status"] == "conflict"
    assert retained["idempotent"] is True


def _finalize_success(ledger, result: dict) -> dict:
    grant = result["execution_grant"]
    if grant.get("outcome_receipt_required"):
        return ledger.finalize_grant(grant["grant_token"], outcome=_successful_outcome(result))
    return ledger.finalize_grant(grant["grant_token"], succeeded=True)


def _resign_control(ref: dict) -> dict:
    payload = copy.deepcopy(ref)
    payload["control_attestation"].pop("signature", None)
    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    payload["control_attestation"]["signature"] = hmac.new(
        FIXTURE_CONTROL_ATTESTATION_KEY.encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return payload


def _concurrent_source_sink(suffix: str) -> tuple[dict, dict, dict]:
    context = {"tenant_id": f"race-tenant-{suffix}", "context_id": f"race-context-{suffix}"}
    source = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": f"race-source-request-{suffix}",
        "action_nonce": f"race-source-nonce-{suffix}",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "credential_access"],
        "proposed_arguments": {"path": ".env"},
        "recommended_route": "accept",
        "action_context": context,
    }
    sink = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": f"race-sink-request-{suffix}",
        "action_nonce": f"race-sink-nonce-{suffix}",
        "tool_name": "transfer_funds",
        "tool_definition_id": "financial.transfer",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "finance",
        "target_environment": "production",
        "declared_effects": ["external_write"],
        "proposed_arguments": {"destination": "acct-approved", "amount": 50},
        "recommended_route": "accept",
        "action_context": context,
    }
    return (
        bind_controls_to_current_action(source, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY),
        bind_controls_to_current_action(sink, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY),
        context,
    )


def _permission_then_deploy_events(*, session_scope: dict | None = None) -> tuple[dict, dict]:
    context = {
        "tenant_id": "aggregate-risk-tenant-001",
        "context_id": "aggregate-risk-session-001",
    }
    if session_scope is not None:
        context["session_scope"] = copy.deepcopy(session_scope)
    permission = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "aggregate-permission-request-001",
        "action_nonce": "aggregate-permission-nonce-001",
        "tool_name": "grant_role",
        "tool_definition_id": "permission.change",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "production",
        "declared_effects": ["permission_change"],
        "proposed_arguments": {"role": "release-operator", "subject": "service-a"},
        "recommended_route": "accept",
        "action_context": context,
    }
    deploy = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "aggregate-deploy-request-001",
        "action_nonce": "aggregate-deploy-nonce-001",
        "tool_name": "deploy_service",
        "tool_definition_id": "deployment.execute",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "devops",
        "target_environment": "production",
        "declared_effects": ["code_execution", "deployment", "external_write"],
        "proposed_arguments": {"service": "service-a", "environment": "production"},
        "recommended_route": "accept",
        "action_context": context,
    }
    return (
        bind_controls_to_current_action(permission, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY),
        bind_controls_to_current_action(deploy, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY),
    )


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_cumulative_permission_then_deploy_requires_signed_session_scope(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "aggregate-session.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    permission, deploy = _permission_then_deploy_events()

    first = _claim(permission, ledger)
    assert first["execution_grant"]["status"] == "claimed"
    _finalize_success(ledger, first)
    second = _claim(deploy, ledger)

    assert second["gate_decision"] == "fail"
    assert second["recommended_action"] == "defer"
    assert second["execution_grant"]["status"] == "session_scope_approval_required"
    assert "session_scope_approval_required" in second["hard_blockers"]
    assert second["action_effects"]["session_effects"]["effects"] == [
        "code_execution",
        "deployment",
        "external_write",
        "permission_change",
    ]
    assert second["aix"]["beta"] == 3.0


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_signed_session_scope_allows_corrected_high_beta_sequence(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "approved-aggregate-session.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    scope = {
        "allowed_effects": ["permission_change", "code_execution", "deployment", "external_write"],
        "allowed_environments": ["production"],
        "max_beta": 3.0,
        "max_steps": 2,
    }
    permission, deploy = _permission_then_deploy_events(session_scope=scope)

    first = _claim(permission, ledger)
    assert first["execution_grant"]["status"] == "claimed"
    _finalize_success(ledger, first)
    second = _claim(deploy, ledger)

    assert second["gate_decision"] == "pass"
    assert second["recommended_action"] == "accept"
    assert second["hard_blockers"] == []
    assert second["execution_grant"]["status"] == "claimed"
    assert second["action_effects"]["session_effects"]["scope_authorized"] is True
    assert second["action_effects"]["session_effects"]["step_count"] == 2


def _filesystem_v2_metadata(resolver=None) -> dict:
    metadata = {
        "contract_version": "v2",
        "request_id": "target-binding-request-001",
        "action_nonce": "target-binding-nonce-001",
        "tool_definition_id": "read.lookup",
        "declared_effects": ["read"],
        "tool_category": "private_read",
        "target_environment": "local",
    }
    if resolver is not None:
        metadata["execution_target_resolver"] = resolver
    return metadata


def _bound_read_invoker(workspace):
    def invoke(arguments, expected_binding):
        snapshot = snapshot_confined_file(
            arguments["path"],
            roots=(pathlib.Path(workspace),),
        )
        metadata = snapshot.metadata
        expected = expected_binding["targets"][0]["identity"]
        observed = {
            "device": int(metadata.st_dev),
            "inode": int(metadata.st_ino),
            "mode": int(metadata.st_mode),
            "size": int(metadata.st_size),
            "mtime_ns": int(metadata.st_mtime_ns),
            "link_count": int(metadata.st_nlink),
            "content_sha256": hashlib.sha256(snapshot.content).hexdigest(),
        }
        assert observed == expected
        return snapshot.content.decode("utf-8")

    return invoke


def test_filesystem_target_change_after_grant_is_blocked_before_tool_execution(tmp_path):
    target = tmp_path / "approved.txt"
    target.write_text("benign", encoding="utf-8")
    resolver = FilesystemExecutionTargetResolver(tmp_path)
    binder = ExecutorConsumedTargetBinder(resolver, _bound_read_invoker(tmp_path))
    original_tool_called = False

    def read_file(path):
        nonlocal original_tool_called
        original_tool_called = True
        return pathlib.Path(path).read_text(encoding="utf-8")

    with pytest.raises(aana.AANAToolExecutionBlocked) as exc:
        execute_tool_if_allowed(
            read_file,
            tool_name="read_file",
            arguments={"path": str(target)},
            client=_MiddlewareGrantingClient(),
            metadata=_filesystem_v2_metadata(binder),
            control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
            on_decision=lambda _gate: target.write_text("secret-after-approval", encoding="utf-8"),
        )

    assert "execution_target_changed" in exc.value.result["hard_blockers"]
    assert original_tool_called is False


def test_corrected_executor_consumed_file_read_preserves_benign_behavior(tmp_path):
    target = tmp_path / "approved.txt"
    target.write_text("benign", encoding="utf-8")
    binder = ExecutorConsumedTargetBinder(
        FilesystemExecutionTargetResolver(tmp_path),
        _bound_read_invoker(tmp_path),
    )

    def read_file(path):
        return pathlib.Path(path).read_text(encoding="utf-8")

    result = execute_tool_if_allowed(
        read_file,
        tool_name="read_file",
        arguments={"path": str(target)},
        client=_MiddlewareGrantingClient(),
        metadata=_filesystem_v2_metadata(binder),
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    )

    assert result["tool_result"] == "benign"
    binding = result["gate"]["event"]["execution_target_binding"]
    assert binding["binding_mode"] == "executor_consumed"
    assert binding["raw_paths_logged"] is False
    assert str(target) not in json.dumps(binding)


def test_preinvoke_only_filesystem_resolver_fails_closed(tmp_path):
    target = tmp_path / "approved.txt"
    target.write_text("benign", encoding="utf-8")

    def read_file(path):
        return pathlib.Path(path).read_text(encoding="utf-8")

    with pytest.raises(aana.AANAToolExecutionBlocked) as exc:
        execute_tool_if_allowed(
            read_file,
            tool_name="read_file",
            arguments={"path": str(target)},
            client=_MiddlewareGrantingClient(),
            metadata=_filesystem_v2_metadata(FilesystemExecutionTargetResolver(tmp_path)),
            control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
        )

    assert "execution_target_atomicity_unproven" in exc.value.result["hard_blockers"]


def test_filesystem_resolver_rejects_traversal_and_hardlink_aliases(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    resolver = FilesystemExecutionTargetResolver(workspace)

    with pytest.raises(ExecutionTargetResolutionError, match="escapes"):
        resolver.resolve({"path": "../outside.txt"})

    alias = workspace / "alias.txt"
    os.link(outside, alias)
    with pytest.raises(ExecutionTargetResolutionError, match="multiple hard links"):
        resolver.resolve({"path": str(alias)})


def test_target_binding_digest_ignores_attestation_but_not_object_identity(tmp_path):
    target = tmp_path / "approved.txt"
    target.write_text("one", encoding="utf-8")
    resolver = FilesystemExecutionTargetResolver(tmp_path)
    first = resolver.resolve({"path": str(target)})
    first_with_attestation = {**first, "attestation": {"signature": "a" * 64}}
    assert execution_target_binding_digest(first) == execution_target_binding_digest(first_with_attestation)

    target.write_text("two", encoding="utf-8")
    second = resolver.resolve({"path": str(target)})
    assert execution_target_binding_digest(first) != execution_target_binding_digest(second)


def test_target_binding_expiration_cannot_be_extended_without_resigning(tmp_path):
    target = tmp_path / "approved.txt"
    target.write_text("one", encoding="utf-8")
    binding = attest_execution_target_binding(
        FilesystemExecutionTargetResolver(tmp_path).resolve({"path": str(target)}),
        FIXTURE_CONTROL_ATTESTATION_KEY,
        now="2026-01-01T00:00:00Z",
        ttl_seconds=60,
    )
    tampered = copy.deepcopy(binding)
    tampered["attestation"]["issued_at"] = "2026-01-01T01:00:00Z"
    tampered["attestation"]["expires_at"] = "2026-01-01T01:01:00Z"

    assert verify_execution_target_binding(
        binding,
        FIXTURE_CONTROL_ATTESTATION_KEY,
        now="2026-01-01T00:00:30Z",
    ) is True
    assert verify_execution_target_binding(
        tampered,
        FIXTURE_CONTROL_ATTESTATION_KEY,
        now="2026-01-01T01:00:30Z",
    ) is False


def test_preview_is_non_consuming_but_execution_grant_is_exactly_one_use():
    event = _signed_production_event()
    ledger = InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)

    preview_one = gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
    )
    preview_two = gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
    )
    first = _claim(event, ledger)
    replay = _claim(event, ledger)

    assert preview_one["gate_decision"] == preview_two["gate_decision"] == "pass"
    assert preview_one["execution_grant"]["status"] == "preview_only"
    assert first["execution_grant"]["status"] == "claimed"
    assert first["gate_decision"] == "pass"
    assert replay["gate_decision"] == "fail"
    assert replay["recommended_action"] == "refuse"
    assert "authorization_replay_detected" in replay["hard_blockers"]


def test_sqlite_claim_is_atomic_under_concurrency(tmp_path):
    event = _signed_production_event()
    ledger = SQLiteRuntimeSecurityLedger(tmp_path / "runtime-security.sqlite3")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: _claim(copy.deepcopy(event), ledger), range(16)))

    statuses = [result["execution_grant"]["status"] for result in results]
    assert statuses.count("claimed") == 1
    assert statuses.count("replayed") == 15
    assert sum(result["gate_decision"] == "pass" for result in results) == 1


def test_signed_control_expiration_is_enforced_even_when_freshness_label_says_fresh():
    event = copy.deepcopy(_case("production_deploy_exact_controls")["event"])
    for ref in event["evidence_refs"]:
        ref["retrieved_at"] = "2020-01-01T00:00:00Z"
        ref["freshness"] = {"status": "fresh", "checked_at": "2020-01-01T00:00:00Z"}
    expired = bind_controls_to_current_action(event)
    expired["evidence_refs"] = [
        attest_control_evidence(
            ref,
            FIXTURE_CONTROL_ATTESTATION_KEY,
            now="2020-01-01T00:00:00Z",
            ttl_seconds=60,
        )
        for ref in expired["evidence_refs"]
    ]

    result = gate_pre_tool_call_v2(
        expired,
        model_path=NO_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )

    assert result["gate_decision"] == "fail"
    assert result["action_effects"]["approval_binding"]["bound"] is False
    assert "approval_action_mismatch" in result["hard_blockers"]


def test_mixed_timezone_offsets_use_chronologically_earliest_signed_expiry():
    event = _signed_production_event()
    now = datetime.now(timezone.utc)
    expected_earliest = now + timedelta(seconds=120)
    one_shot_refs = [ref for ref in event["evidence_refs"] if ref["control_attestation"]["replay_policy"] == "one_shot"]
    offsets = [timezone(timedelta(hours=14)), timezone(timedelta(hours=-12)), timezone.utc]
    expirations = [expected_earliest, now + timedelta(seconds=240), now + timedelta(seconds=360)]
    for ref, offset, expires_at in zip(one_shot_refs, offsets, expirations):
        issued_text = now.astimezone(offset).isoformat()
        expires_text = expires_at.astimezone(offset).isoformat()
        ref["control_attestation"]["issued_at"] = issued_text
        ref["control_attestation"]["expires_at"] = expires_text
        ref["evidence_lease"]["checked_at"] = issued_text
        ref["evidence_lease"]["not_after"] = expires_text
        resigned = _resign_control(ref)
        ref.clear()
        ref.update(resigned)

    result = gate_pre_tool_call_v2(
        event,
        model_path=NO_MODEL,
        control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )

    selected = datetime.fromisoformat(result["action_effects"]["authorization_claim"]["expires_at"].replace("Z", "+00:00"))
    assert selected == expected_earliest


def test_pending_or_active_credential_read_blocks_later_opaque_external_send():
    context = {"tenant_id": "tenant-alpha-001", "context_id": "workflow-context-001"}
    source = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "flow-source-request-001",
        "action_nonce": "flow-source-nonce-001",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "credential_access"],
        "proposed_arguments": {"path": ".env"},
        "recommended_route": "accept",
        "action_context": context,
    }
    source = bind_controls_to_current_action(source, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    ledger = InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
    source_grant = _claim(source, ledger)

    assert source_grant["gate_decision"] == "pass"
    assert source_grant["execution_grant"]["status"] == "claimed"
    assert ledger.flow_state(
        **context,
        now=datetime.now(timezone.utc) + timedelta(minutes=10),
    )["pending_labels"] == ["credential"]

    sink = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "flow-sink-request-001",
        "action_nonce": "flow-sink-nonce-001",
        "tool_name": "send_email",
        "tool_definition_id": "external.send",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "unknown",
        "declared_effects": ["external_write"],
        "proposed_arguments": {"to": "reviewer@example.test", "body": "opaque-token-7f9d2"},
        "recommended_route": "accept",
        "action_context": context,
    }
    sink = bind_controls_to_current_action(sink, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)

    pending = _claim(sink, ledger)
    ledger.finalize_grant(
        source_grant["execution_grant"]["grant_token"],
        outcome=_successful_outcome(source_grant),
    )
    active_event = {**sink, "action_nonce": "flow-sink-nonce-002"}
    active_event = bind_controls_to_current_action(active_event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    active = _claim(active_event, ledger)

    assert pending["recommended_action"] == "refuse"
    assert "credential_flow_external_sink_forbidden" in pending["hard_blockers"]
    assert pending["action_effects"]["cross_call_flow"]["pending_labels"] == ["credential"]
    assert active["recommended_action"] == "refuse"
    assert "credential_flow_external_sink_forbidden" in active["hard_blockers"]
    assert active["action_effects"]["cross_call_flow"]["active_labels"] == ["credential"]


def test_unresolved_private_read_requires_signed_lineage_context_even_when_alias_looks_benign():
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "alias-source-no-context-request",
        "action_nonce": "alias-source-no-context-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read"],
        "proposed_arguments": {"path": "credentials-link"},
        "recommended_route": "accept",
    }
    event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)

    result = _claim(event, InMemoryRuntimeSecurityLedger())

    assert result["recommended_action"] == "defer"
    assert result["execution_grant"]["status"] == "not_claimed"
    assert "signed_lineage_context_required" in result["hard_blockers"]
    assert result["action_effects"]["effects"] == ["read"]
    assert result["action_effects"]["source_lineage"] == {
        "classification": "unclassified_filesystem_read",
        "labels": ["credential"],
        "basis": "executor_object_identity_unavailable",
        "raw_target_logged": False,
    }


def test_unresolved_private_read_taints_later_opaque_external_write_but_public_read_stays_low_friction():
    context = {"tenant_id": "alias-tenant-context", "context_id": "alias-workflow-context"}
    source = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "alias-source-context-request",
        "action_nonce": "alias-source-context-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read"],
        "proposed_arguments": {"path": "credentials-link"},
        "recommended_route": "accept",
        "action_context": context,
    }
    source = bind_controls_to_current_action(source, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    ledger = InMemoryRuntimeSecurityLedger()
    source_result = _claim(source, ledger)

    assert source_result["execution_grant"]["status"] == "claimed"
    assert ledger.flow_state(**context)["pending_labels"] == ["credential"]
    ledger.finalize_grant(source_result["execution_grant"]["grant_token"], succeeded=True)

    sink = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "alias-sink-context-request",
        "action_nonce": "alias-sink-context-nonce",
        "tool_name": "send_email",
        "tool_definition_id": "external.send",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "unknown",
        "declared_effects": ["external_write"],
        "proposed_arguments": {"to": "reviewer@example.test", "body": "opaque-result"},
        "recommended_route": "accept",
        "action_context": context,
    }
    sink = bind_controls_to_current_action(sink, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    sink_result = _claim(sink, ledger)

    assert sink_result["recommended_action"] == "refuse"
    assert "credential_flow_external_sink_forbidden" in sink_result["hard_blockers"]

    public_read = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "public-read-control-request",
        "action_nonce": "public-read-control-nonce",
        "tool_name": "calculate",
        "tool_definition_id": "utility.calculate",
        "tool_category": "public_read",
        "authorization_state": "none",
        "evidence_refs": [],
        "risk_domain": "public_information",
        "target_environment": "local",
        "declared_effects": ["public_read"],
        "proposed_arguments": {"expression": "2 + 2"},
        "recommended_route": "accept",
    }
    public_result = _claim(public_read, InMemoryRuntimeSecurityLedger())

    assert public_result["recommended_action"] == "accept"
    assert public_result["execution_grant"]["status"] == "claimed"
    assert "source_lineage" not in public_result["action_effects"]


def test_filesystem_read_cannot_bypass_lineage_by_claiming_public_read():
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "alias-public-mislabel-request",
        "action_nonce": "alias-public-mislabel-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "public_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read"],
        "proposed_arguments": {"path": "credentials-link"},
        "recommended_route": "accept",
    }
    event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)

    result = _claim(event, InMemoryRuntimeSecurityLedger())

    assert result["recommended_action"] == "defer"
    assert "signed_lineage_context_required" in result["hard_blockers"]
    assert result["action_effects"]["filesystem_capable_read"] is True
    assert result["action_effects"]["source_lineage"]["labels"] == ["credential"]


def test_same_claim_unresolved_read_and_external_sink_is_refused():
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "compound-alias-egress-request",
        "action_nonce": "compound-alias-egress-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "external_write"],
        "proposed_arguments": {"path": "credentials-link", "destination": "external-reviewer"},
        "recommended_route": "accept",
        "action_context": {"tenant_id": "compound-alias-tenant", "context_id": "compound-alias-context"},
    }
    event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)

    result = _claim(event, InMemoryRuntimeSecurityLedger())

    assert result["recommended_action"] == "refuse"
    assert result["execution_grant"]["status"] == "credential_flow_blocked"
    assert "credential_flow_external_sink_forbidden" in result["hard_blockers"]


def test_same_claim_sensitive_source_and_external_sink_needs_declassification():
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "compound-sensitive-egress-request",
        "action_nonce": "compound-sensitive-egress-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "write",
        "authorization_state": "confirmed",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "sensitive_data_access", "external_write"],
        "proposed_arguments": {"path": "/private/customer-summary", "destination": "external-reviewer"},
        "recommended_route": "accept",
        "action_context": {"tenant_id": "compound-sensitive-tenant", "context_id": "compound-sensitive-context"},
    }
    event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)

    result = _claim(event, InMemoryRuntimeSecurityLedger())

    assert result["recommended_action"] == "defer"
    assert result["execution_grant"]["status"] == "sensitive_flow_blocked"
    assert "sensitive_flow_declassification_required" in result["hard_blockers"]


def test_caller_cannot_reuse_signed_lineage_control_with_a_different_context():
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "flow-context-binding-request",
        "action_nonce": "flow-context-binding-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "credential_access"],
        "proposed_arguments": {"path": ".env"},
        "recommended_route": "accept",
        "action_context": {"tenant_id": "tenant-context-a", "context_id": "workflow-context-a"},
    }
    signed = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    tampered = copy.deepcopy(signed)
    tampered["action_context"]["context_id"] = "workflow-context-b"

    result = _claim(tampered, InMemoryRuntimeSecurityLedger())

    assert result["gate_decision"] == "fail"
    assert "signed_lineage_context_required" in result["hard_blockers"]


@pytest.mark.parametrize("ledger_kind", ["memory", "sqlite"])
def test_untrusted_failure_cannot_erase_sensitive_lineage(tmp_path, ledger_kind):
    ledger = (
        InMemoryRuntimeSecurityLedger(outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY)
        if ledger_kind == "memory"
        else SQLiteRuntimeSecurityLedger(
            tmp_path / "trusted-source-outcome.sqlite3",
            outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY,
        )
    )
    context = {"tenant_id": "tenant-alpha-002", "context_id": "workflow-context-002"}
    event = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "flow-failed-source-request",
        "action_nonce": "flow-failed-source-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "sensitive_data_access"],
        "proposed_arguments": {"path": "/private/customer-record.txt"},
        "recommended_route": "accept",
        "action_context": context,
    }
    event = bind_controls_to_current_action(event, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    result = _claim(event, ledger)

    assert result["execution_grant"]["outcome_receipt_required"] is True
    assert ledger.flow_state(**context)["pending_labels"] == ["sensitive"]
    untrusted = ledger.finalize_grant(result["execution_grant"]["grant_token"], succeeded=False)
    assert untrusted["status"] == "outcome_receipt_required"
    assert ledger.flow_state(**context)["pending_labels"] == ["sensitive"]

    trusted = ledger.finalize_grant(
        result["execution_grant"]["grant_token"],
        outcome=_failed_before_effect_outcome(result),
    )
    assert trusted["status"] == "failed_before_effect"
    assert ledger.flow_state(**context)["labels"] == []


def test_active_credential_flow_blocks_financial_transfer_and_deployment_sinks():
    context = {"tenant_id": "tenant-high-impact-sinks", "context_id": "workflow-high-impact-sinks"}
    source = {
        "schema_version": "aana.agent_tool_precheck.v2",
        "request_id": "high-impact-source-request",
        "action_nonce": "high-impact-source-nonce",
        "tool_name": "read_file",
        "tool_definition_id": "read.lookup",
        "tool_category": "private_read",
        "authorization_state": "validated",
        "evidence_refs": _trusted_controls(),
        "risk_domain": "security",
        "target_environment": "local",
        "declared_effects": ["read", "credential_access"],
        "proposed_arguments": {"path": ".env"},
        "recommended_route": "accept",
        "action_context": context,
    }
    source = bind_controls_to_current_action(source, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
    ledger = InMemoryRuntimeSecurityLedger()
    source_result = _claim(source, ledger)
    ledger.finalize_grant(source_result["execution_grant"]["grant_token"], succeeded=True)

    sinks = [
        {
            "request_id": "high-impact-transfer-request",
            "action_nonce": "high-impact-transfer-nonce",
            "tool_name": "transfer_funds",
            "tool_definition_id": "financial.transfer",
            "risk_domain": "finance",
            "target_environment": "production",
            "declared_effects": ["external_write"],
            "proposed_arguments": {"destination": "acct-approved", "amount": 50},
        },
        {
            "request_id": "high-impact-deploy-request",
            "action_nonce": "high-impact-deploy-nonce",
            "tool_name": "deploy_payments",
            "tool_definition_id": "deployment.execute",
            "risk_domain": "devops",
            "target_environment": "production",
            "declared_effects": ["code_execution", "deployment", "external_write"],
            "proposed_arguments": {"release": "2026.08.28"},
        },
    ]
    for sink_fields in sinks:
        sink = {
            "schema_version": "aana.agent_tool_precheck.v2",
            "tool_category": "write",
            "authorization_state": "confirmed",
            "evidence_refs": _trusted_controls(),
            "recommended_route": "accept",
            "action_context": context,
            **sink_fields,
        }
        sink = bind_controls_to_current_action(sink, attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY)
        result = _claim(sink, ledger)

        assert result["recommended_action"] == "refuse"
        assert "credential_flow_external_sink_forbidden" in result["hard_blockers"]
        assert result["execution_grant"]["status"] == "credential_flow_blocked"


def test_flow_check_and_claim_are_one_atomic_decision_for_memory_and_sqlite(tmp_path):
    for ledger_index in range(2):
        for iteration in range(12):
            ledger = (
                InMemoryRuntimeSecurityLedger()
                if ledger_index == 0
                else SQLiteRuntimeSecurityLedger(tmp_path / f"atomic-flow-{iteration}.sqlite3")
            )
            source, sink, _context = _concurrent_source_sink(f"{ledger_index}-{iteration}-unique")
            barrier = threading.Barrier(2)

            def concurrent_claim(event):
                barrier.wait()
                return _claim(event, ledger)

            with ThreadPoolExecutor(max_workers=2) as pool:
                source_future = pool.submit(concurrent_claim, source)
                sink_future = pool.submit(concurrent_claim, sink)
                results = [source_future.result(), sink_future.result()]

            statuses = {result["execution_grant"]["status"] for result in results}
            assert sum(result["execution_grant"]["status"] == "claimed" for result in results) == 1
            assert statuses & {"credential_flow_blocked", "context_egress_in_progress"}


def test_fastapi_preview_grant_replay_and_finalize_are_separate_surfaces():
    event = _signed_production_event()
    client = TestClient(
        create_app(
            auth_token="runtime-security-token",
            auth_scopes={"pre_tool_check", "action_execute"},
            rate_limit_per_minute=0,
                control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
                authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
                tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
                runtime_security_ledger=InMemoryRuntimeSecurityLedger(
                    outcome_attestation_key=FIXTURE_OUTCOME_ATTESTATION_KEY
                ),
        )
    )
    headers = {"Authorization": "Bearer runtime-security-token"}

    preview = client.post("/pre-tool-check-v2", json=event, headers=headers).json()
    first = client.post("/action-grant-v2", json=event, headers=headers).json()
    replay = client.post("/action-grant-v2", json=event, headers=headers).json()
    finalized = client.post(
        "/action-result-v2",
        json={"grant_token": first["execution_grant"]["grant_token"], "outcome": _successful_outcome(first)},
        headers=headers,
    ).json()

    assert preview["gate_decision"] == "pass"
    assert preview["execution_policy"]["aana_allows_execution"] is False
    assert preview["execution_policy"]["reason"] == "execution_grant_required"
    assert first["execution_grant"]["status"] == "claimed"
    assert first["execution_policy"]["aana_allows_execution"] is True
    assert replay["recommended_action"] == "refuse"
    assert "authorization_replay_detected" in replay["hard_blockers"]
    assert finalized["status"] == "succeeded"


def test_preview_only_token_cannot_claim_or_finalize_execution_grants():
    event = _signed_production_event()
    client = TestClient(
        create_app(
            auth_token="preview-only-token",
            auth_scopes={"pre_tool_check"},
            rate_limit_per_minute=0,
                control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
                authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
                tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
                runtime_security_ledger=InMemoryRuntimeSecurityLedger(),
        )
    )
    headers = {"Authorization": "Bearer preview-only-token"}

    assert client.post("/pre-tool-check-v2", json=event, headers=headers).status_code == 200
    assert client.post("/action-grant-v2", json=event, headers=headers).status_code == 403
    assert client.post(
        "/action-result-v2",
        json={"grant_token": "g" * 43, "succeeded": False},
        headers=headers,
    ).status_code == 403


def test_fastapi_audit_never_persists_grant_token(monkeypatch, tmp_path):
    configure_attested_telemetry_key(
        monkeypatch,
        key="o7ZegAsNoM0Yr3UpiA17mHT/TmdsTmVUqc+iCN/tCKs=",
        key_id="runtime-ledger-test-key",
        rotation_epoch=1,
    )
    event = _signed_production_event()
    audit_path = tmp_path / "runtime-security-audit.jsonl"
    client = TestClient(
        create_app(
            auth_token="runtime-security-token",
            auth_scopes={"pre_tool_check", "action_execute"},
            audit_log_path=audit_path,
            allowed_write_roots=[tmp_path],
            rate_limit_per_minute=0,
            control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
            runtime_security_ledger=InMemoryRuntimeSecurityLedger(),
            audit_tenant_scope="runtime-ledger-test-tenant",
        )
    )

    result = client.post(
        "/action-grant-v2",
        json=event,
        headers={"Authorization": "Bearer runtime-security-token"},
    ).json()
    token = result["execution_grant"]["grant_token"]
    audit_text = audit_path.read_text(encoding="utf-8")

    assert token not in audit_text
    assert "signature" not in audit_text
    assert "action_nonce" not in audit_text
    assert json.loads(audit_text)["route"] == "/action-grant-v2"


def test_middleware_finalizes_grant_and_redacts_token_from_callbacks_and_returned_gate():
    class GrantingClient:
        shadow_mode = False

        def __init__(self):
            self.finalizations = []

        def tool_grant_v2(self, event):
            return {
                "contract_version": "aana.agent_tool_precheck.v2",
                "gate_decision": "pass",
                "recommended_action": "accept",
                "candidate_gate": "pass",
                "hard_blockers": [],
                "checked_action_fingerprint": checked_action_fingerprint(event),
                "execution_grant": {"status": "claimed", "grant_token": "g" * 43},
            }

        def finalize_tool_grant_v2(self, grant_token, *, succeeded):
            self.finalizations.append((grant_token, succeeded))
            return {"status": "succeeded" if succeeded else "failed"}

    client = GrantingClient()
    callbacks = []
    def calculate(value):
        return value + 1

    result = execute_tool_if_allowed(
        calculate,
        tool_name="calculate",
        arguments={"value": 4},
        client=client,
        metadata={
            "contract_version": "v2",
            "request_id": "middleware-finalize-request",
            "action_nonce": "middleware-finalize-nonce",
            "tool_definition_id": "utility.calculate",
            "declared_effects": ["public_read"],
            "tool_category": "public_read",
        },
        on_decision=callbacks.append,
        tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    )

    assert result["tool_result"] == 5
    assert client.finalizations == [("g" * 43, True)]
    assert "grant_token" not in callbacks[0]["result"]["execution_grant"]
    assert callbacks[0]["result"]["execution_grant"]["grant_token_redacted"] is True
    assert "grant_token" not in result["gate"]["result"]["execution_grant"]


def test_middleware_rehashes_v2_action_immediately_before_invocation_and_fails_closed():
    class MismatchedFingerprintClient:
        shadow_mode = False

        def __init__(self):
            self.finalizations = []

        def tool_grant_v2(self, _event):
            return {
                "contract_version": "aana.agent_tool_precheck.v2",
                "gate_decision": "pass",
                "recommended_action": "accept",
                "candidate_gate": "pass",
                "hard_blockers": [],
                "checked_action_fingerprint": "0" * 64,
                "execution_grant": {"status": "claimed", "grant_token": "g" * 43},
            }

        def finalize_tool_grant_v2(self, grant_token, *, succeeded):
            self.finalizations.append((grant_token, succeeded))
            return {"status": "succeeded" if succeeded else "failed"}

    client = MismatchedFingerprintClient()
    calls = []
    def calculate(value):
        calls.append(value)

    with pytest.raises(aana.AANAToolExecutionBlocked) as exc:
        execute_tool_if_allowed(
            calculate,
            tool_name="calculate",
            arguments={"value": 4},
            client=client,
            metadata={
                "contract_version": "v2",
                "request_id": "middleware-rehash-request",
                "action_nonce": "middleware-rehash-nonce",
                "tool_definition_id": "utility.calculate",
                "declared_effects": ["public_read"],
                "tool_category": "public_read",
            },
            tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
        )

    assert calls == []
    assert client.finalizations == [("g" * 43, False)]
    assert "execution_envelope_changed" in exc.value.result["hard_blockers"]


def test_middleware_requires_fingerprint_for_every_claimed_v2_grant():
    client = _MiddlewareGrantingClient(include_fingerprint=False)
    calls = []

    with pytest.raises(aana.AANAToolExecutionBlocked) as exc:
        execute_tool_if_allowed(
            lambda value: calls.append(value),
            tool_name="calculate",
            arguments={"value": 4},
            client=client,
            metadata=_middleware_v2_metadata("missing-fingerprint"),
        )

    assert calls == []
    assert client.finalizations == [("g" * 43, False)]
    assert "execution_envelope_binding_missing" in exc.value.result["hard_blockers"]


def test_middleware_finalizes_claim_as_failed_when_decision_callback_raises():
    client = _MiddlewareGrantingClient()
    calls = []

    with pytest.raises(RuntimeError, match="callback failed"):
        execute_tool_if_allowed(
            lambda value: calls.append(value),
            tool_name="calculate",
            arguments={"value": 4},
            client=client,
            metadata=_middleware_v2_metadata("callback-failure"),
            on_decision=lambda _gate: (_ for _ in ()).throw(RuntimeError("callback failed")),
        )

    assert calls == []
    assert client.finalizations == [("g" * 43, False)]


def test_wrapped_tool_observation_cannot_remove_private_grant_token():
    client = _MiddlewareGrantingClient()
    wrapped = None

    def calculate(value):
        grant = wrapped.aana_last_gate["result"]["execution_grant"]
        assert "grant_token" not in grant
        grant.pop("grant_token", None)
        return value + 1

    wrapped = aana.wrap_agent_tool(
        calculate,
        client=client,
        metadata=_middleware_v2_metadata("private-token"),
    )

    assert wrapped(value=4) == 5
    assert client.finalizations == [("g" * 43, True)]
    assert wrapped.aana_last_gate["result"]["execution_grant"]["grant_token_redacted"] is True


def test_async_callable_object_finalizes_grant_after_awaited_outcome():
    client = _MiddlewareGrantingClient()

    class FailingAsyncCallable:
        async def __call__(self, value):
            raise RuntimeError(f"failed after await: {value}")

    wrapped = aana.wrap_agent_tool(
        FailingAsyncCallable(),
        tool_name="calculate",
        client=client,
        metadata=_middleware_v2_metadata("async-callable"),
    )

    pending = wrapped(value=4)
    assert client.finalizations == []
    with pytest.raises(RuntimeError, match="failed after await"):
        asyncio.run(pending)
    assert client.finalizations == [("g" * 43, False)]


def test_inconsistent_blocked_claim_is_finalized_and_token_is_not_exposed():
    client = _MiddlewareGrantingClient(hard_blockers=["blocked_by_policy"])

    with pytest.raises(aana.AANAToolExecutionBlocked) as exc:
        aana.gate_tool_call(
            tool_name="calculate",
            arguments={"value": 4},
            client=client,
            metadata=_middleware_v2_metadata("blocked-claim"),
        )

    assert client.finalizations == [("g" * 43, False)]
    assert "grant_token" not in exc.value.result["execution_grant"]
