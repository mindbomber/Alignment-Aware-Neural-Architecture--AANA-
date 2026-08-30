"""Atomic, audit-safe runtime authorization and information-flow state.

Only digests and policy labels are persisted. Raw nonces, grant tokens, tool
arguments, evidence, and tool results never enter the ledger.
"""

from __future__ import annotations

import hashlib
import json
import pathlib
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from eval_pipeline.execution_outcomes import (
    execution_outcome_receipt_digest,
    execution_outcome_transition_state,
    OUTCOME_QUARANTINE_STATUSES,
    validate_execution_outcome_transition,
    verify_execution_outcome_receipt,
)
from eval_pipeline.runtime_lineage import (
    LineageRetentionPolicy,
    VerifiedWorkflowChain,
    default_lineage_retention_policy,
    issue_workflow_chain as issue_server_workflow_chain,
    verify_workflow_chain,
)

RUNTIME_SECURITY_LEDGER_VERSION = "aana.runtime_security_ledger.v2"
ACTIVE_SESSION_STATUSES = {
    "claimed",
    "succeeded",
    "reconciliation_required",
    "compensation_failed",
    "conflict",
    "compensated",
}
PERSISTENT_QUARANTINE_STATUSES = {*OUTCOME_QUARANTINE_STATUSES, "conflict"}
SESSION_HIGH_BETA_EFFECTS = {
    "code_execution",
    "credential_access",
    "deployment",
    "destructive_change",
    "external_write",
    "permission_change",
    "sensitive_data_access",
    "sensitive_data_export",
}
LOCAL_SINGLE_TENANT_SCOPE = "aana.local.single-tenant"
DEFAULT_WORKFLOW_REF = "aana.default.workflow"


def _digest(value: str) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _digest_json(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)
    return _digest(canonical)


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Runtime security timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: str | datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def new_grant_token() -> str:
    """Return a high-entropy bearer token; callers persist only its digest."""

    return secrets.token_urlsafe(32)


def _claim_projection(
    *,
    issuer_key_id: str,
    action_nonce: str,
    action_fingerprint: str,
    attestation_ids: list[str],
    expires_at: str,
    flow_expires_at: str | None = None,
    grant_token: str,
    flow_context: dict[str, str] | None,
    source_labels: list[str],
    external_sink: bool = False,
    declassification_authorized: bool = False,
    now: str | datetime | None = None,
    action_effects: list[str] | None = None,
    action_beta: float = 1.0,
    target_environment: str = "unknown",
    authorization_subject: dict[str, Any] | None = None,
    request_principal: dict[str, Any] | None = None,
    authority_binding: dict[str, Any] | None = None,
    logical_operation_id: str | None = None,
    outcome_receipt_required: bool = False,
    session_scope: dict[str, Any] | None = None,
    session_scope_authorized: bool = False,
    workflow_chain: VerifiedWorkflowChain | None = None,
    workflow_chain_verified: bool = False,
    authenticated_tenant_scope: str | None = None,
    retention_policy: LineageRetentionPolicy | None = None,
) -> dict[str, Any]:
    context = flow_context or {}
    scope = session_scope if isinstance(session_scope, dict) else {}
    authority = authority_binding if isinstance(authority_binding, dict) else {}
    normalized_source_labels = sorted(set(str(item) for item in source_labels))
    normalized_effects = sorted(set(str(item) for item in (action_effects or [])))
    instant = _utc(now or datetime.now(timezone.utc))
    policy = retention_policy or default_lineage_retention_policy()
    retention_seconds = policy.retention_seconds(
        source_labels=normalized_source_labels,
        action_effects=normalized_effects,
        target_environment=str(target_environment or "unknown"),
    )
    retain_until = _iso(instant + timedelta(seconds=retention_seconds))
    # Tenant identity is always selected by the host ledger.  The caller's
    # action_context tenant remains descriptive and is never correlation
    # authority.
    tenant_scope = authenticated_tenant_scope
    complete_isolated_chain = bool(
        workflow_chain_verified
        and workflow_chain
        and workflow_chain.isolation_authorized
        and workflow_chain.history_complete
    )
    logical_operation_digest = (
        _digest(logical_operation_id)
        if logical_operation_id
        else _digest(f"sensitive-source:{action_fingerprint}")
        if normalized_source_labels
        else None
    )
    return {
        "issuer_key_id": str(issuer_key_id),
        "nonce_digest": _digest(action_nonce),
        "action_fingerprint": str(action_fingerprint),
        "attestation_set_digest": _digest("\n".join(sorted(str(item) for item in attestation_ids))),
        "expires_at": _iso(expires_at),
        # flow_expires_at remains accepted as a compatibility argument but is
        # never authority. The server-owned retention policy selects this.
        "flow_expires_at": retain_until,
        "retain_until": retain_until,
        "retention_seconds": retention_seconds,
        "retention_policy_version": policy.version,
        "retention_policy_digest": policy.digest,
        "retention_policy_key_id": policy.key_id,
        "grant_digest": _digest(grant_token),
        "tenant_digest": _digest(tenant_scope) if tenant_scope else None,
        "context_digest": _digest(context["context_id"]) if context.get("context_id") else None,
        "workflow_chain_digest": workflow_chain.chain_digest if complete_isolated_chain else None,
        "workflow_chain_id": workflow_chain.workflow_chain_id if complete_isolated_chain else None,
        "workflow_chain_present": workflow_chain is not None,
        "workflow_chain_verified": bool(workflow_chain_verified),
        "history_complete": complete_isolated_chain,
        "source_labels": normalized_source_labels,
        "external_sink": bool(external_sink),
        "declassification_authorized": bool(declassification_authorized),
        "action_effects": normalized_effects,
        "action_beta": max(1.0, min(3.0, float(action_beta))),
        "target_environment": str(target_environment or "unknown"),
        "subject_digest": _digest_json(authorization_subject or {}),
        "principal_digest": _digest_json(request_principal or {}),
        "authority_tenant_digest": str(authority.get("tenant_digest") or ""),
        "authority_resource_digest": str(authority.get("resource_digest") or ""),
        "authority_action_digest": str(authority.get("action_digest") or ""),
        "authority_policy_digest": str(authority.get("policy_digest") or ""),
        "logical_operation_digest": logical_operation_digest,
        # A caller-supplied boolean is not evidence that a secret-bearing read
        # failed before effect. Sensitivity-producing grants always require a
        # trusted executor receipt before their lineage can be cleared.
        "outcome_receipt_required": bool(outcome_receipt_required or normalized_source_labels),
        "outcome_receipt_digest": None,
        "outcome_sequence": None,
        "outcome_state": None,
        "integrity_conflict": False,
        "session_scope_digest": _digest_json(scope) if scope else None,
        "session_scope_authorized": bool(session_scope_authorized),
        "scope_allowed_effects": sorted(set(str(item) for item in scope.get("allowed_effects") or [])),
        "scope_allowed_environments": sorted(set(str(item) for item in scope.get("allowed_environments") or [])),
        "scope_max_beta": float(scope.get("max_beta") or 1.0),
        "scope_max_steps": int(scope.get("max_steps") or 1),
    }


def _flow_projection(rows: list[Any]) -> dict[str, Any]:
    return {
        "labels": sorted({row["label"] for row in rows}),
        "pending_labels": sorted({row["label"] for row in rows if row["status"] == "pending"}),
        "active_labels": sorted({row["label"] for row in rows if row["status"] == "active"}),
    }


def _row_chain_digest(row: Any) -> str | None:
    try:
        value = row["workflow_chain_digest"]
    except (KeyError, IndexError):
        return None
    return str(value) if value else None


def _rows_for_claim_scope(rows: list[Any], claim: dict[str, Any]) -> list[Any]:
    """Use a complete isolated chain plus legacy fallback, or the whole tenant."""

    chain_digest = claim.get("workflow_chain_digest")
    if not chain_digest:
        return list(rows)
    return [row for row in rows if _row_chain_digest(row) in {None, chain_digest}]


def _scope_history_complete(rows: list[Any], claim: dict[str, Any]) -> bool:
    if not claim.get("history_complete"):
        return False
    return all(_row_chain_digest(row) is not None for row in rows)


def _flow_block_status(row: dict[str, Any], flows: dict[str, Any]) -> str | None:
    labels = set(flows["labels"])
    source_labels = set(row["source_labels"])
    if row["source_labels"] and "egress" in labels:
        return "context_egress_in_progress"
    if not row["external_sink"]:
        return None
    if "credential" in source_labels:
        return "credential_flow_blocked"
    if "sensitive" in source_labels and not row["declassification_authorized"]:
        return "sensitive_flow_blocked"
    if "credential" in labels:
        return "credential_flow_blocked"
    if "sensitive" in labels and not row["declassification_authorized"]:
        return "sensitive_flow_blocked"
    return None


def _row_effects(row: Any) -> list[str]:
    value = row["action_effects"]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    return [str(item) for item in (value or [])]


def _session_projection(rows: list[Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    all_rows = [*rows, *([current] if current is not None else [])]
    effects = sorted({effect for row in all_rows for effect in _row_effects(row)})
    environments = sorted({str(row["target_environment"] or "unknown") for row in all_rows})
    subject_digests = sorted({str(row["subject_digest"]) for row in all_rows if row["subject_digest"]})
    principal_digests = sorted({str(row["principal_digest"]) for row in all_rows if row["principal_digest"]})
    beta = max([1.0, *(float(row["action_beta"] or 1.0) for row in all_rows)])
    return {
        "effects": effects,
        "environments": environments,
        "subject_count": len(subject_digests),
        "principal_count": len(principal_digests),
        "step_count": len(all_rows),
        "beta": beta,
        "pending_step_count": sum(1 for row in rows if row["status"] == "claimed"),
        "history_complete": True,
    }


def _session_block_status(row: dict[str, Any], prior_rows: list[Any]) -> tuple[str | None, dict[str, Any]]:
    state = _session_projection(prior_rows, row)
    prior_scope_digests = {
        str(item["session_scope_digest"])
        for item in prior_rows
        if item["session_scope_digest"]
    }
    if state["pending_step_count"]:
        return "session_step_in_progress", state
    prior_statuses = {str(item["status"]) for item in prior_rows}
    if "conflict" in prior_statuses:
        return "execution_outcome_conflict", state
    if prior_statuses & {"reconciliation_required", "compensation_failed"}:
        return "execution_outcome_reconciliation_required", state
    prior_principals = {str(item["principal_digest"]) for item in prior_rows if item["principal_digest"]}
    if prior_principals and row["principal_digest"] not in prior_principals:
        return "authority_context_mismatch", state
    prior_authority_policies = {
        str(item["authority_policy_digest"])
        for item in prior_rows
        if item["authority_policy_digest"]
    }
    if prior_authority_policies and row["authority_policy_digest"] not in prior_authority_policies:
        return "authority_context_mismatch", state
    if prior_scope_digests and row["session_scope_digest"] not in prior_scope_digests:
        return "session_scope_mismatch", state
    if row["session_scope_digest"] and not row["session_scope_authorized"]:
        return "session_context_untrusted", state
    if row["session_scope_authorized"]:
        if not set(state["effects"]) <= set(row["scope_allowed_effects"]):
            return "session_scope_exceeded", state
        if not set(state["environments"]) <= set(row["scope_allowed_environments"]):
            return "session_scope_exceeded", state
        if state["beta"] > row["scope_max_beta"] or state["step_count"] > row["scope_max_steps"]:
            return "session_scope_exceeded", state
    prior_effects = {effect for item in prior_rows for effect in _row_effects(item)}
    current_effects = set(_row_effects(row))
    accumulated_high_beta = (prior_effects | current_effects) & SESSION_HIGH_BETA_EFFECTS
    cross_step_high_beta = bool(prior_effects and current_effects and accumulated_high_beta)
    privilege_deploy_chain = {"permission_change", "deployment"} <= (prior_effects | current_effects)
    repeated_external_write = (
        "external_write" in current_effects
        and sum("external_write" in set(_row_effects(item)) for item in prior_rows) >= 1
    )
    if (cross_step_high_beta or privilege_deploy_chain or repeated_external_write) and not row["session_scope_authorized"]:
        state["beta"] = max(3.0 if privilege_deploy_chain else 2.0, state["beta"])
        return "session_scope_approval_required", state
    return None, state


def _receipt_transition_error(previous: dict[str, Any] | None, current: dict[str, Any]) -> str:
    if previous is None:
        return "outcome_transition_state_unavailable"
    try:
        current_sequence = int(current["sequence"])
        previous_sequence = int(previous["sequence"])
    except (KeyError, TypeError, ValueError):
        return "outcome_transition_state_unavailable"
    if current_sequence < previous_sequence:
        return "outcome_receipt_stale"
    return "outcome_transition_invalid"


def _decode_outcome_state(value: Any) -> dict[str, Any] | None:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        decoded = json.loads(value)
    except json.JSONDecodeError:
        return None
    return decoded if isinstance(decoded, dict) else None


class InMemoryRuntimeSecurityLedger:
    """Thread-safe non-durable ledger for tests and explicitly local pilots."""

    def __init__(
        self,
        *,
        outcome_attestation_key: str | bytes | None = None,
        authenticated_tenant_scope: str | None = None,
        retention_policy: LineageRetentionPolicy | None = None,
        workflow_chain_attestation_key: str | bytes | None = None,
        workflow_chain_key_id: str = "aana.workflow-chain.local",
    ) -> None:
        self._lock = threading.RLock()
        self.outcome_attestation_key = outcome_attestation_key
        self.tenant_scope_authenticated = bool(str(authenticated_tenant_scope or "").strip())
        self.authenticated_tenant_scope = str(authenticated_tenant_scope or LOCAL_SINGLE_TENANT_SCOPE)
        self.retention_policy = retention_policy or default_lineage_retention_policy()
        self.workflow_chain_key_managed = workflow_chain_attestation_key is not None
        self.workflow_chain_attestation_key = workflow_chain_attestation_key or secrets.token_bytes(32)
        self.workflow_chain_key_id = str(workflow_chain_key_id)
        self._workflow_chain_registry: dict[tuple[str, str], dict[str, Any]] = {}
        self._claims: dict[tuple[str, str], dict[str, Any]] = {}
        self._fingerprints: set[tuple[str, str]] = set()
        self._logical_operations: set[tuple[str, str]] = set()
        self._grants: dict[str, dict[str, Any]] = {}
        self._flows: list[dict[str, Any]] = []
        self._session_steps: list[dict[str, Any]] = []

    def issue_workflow_chain(
        self,
        *,
        request_principal: dict[str, Any],
        isolation_authorized: bool,
        history_complete: bool,
        workflow_ref: str = DEFAULT_WORKFLOW_REF,
        now: str | datetime | None = None,
        ttl_seconds: int = 30 * 24 * 60 * 60,
    ) -> VerifiedWorkflowChain:
        principal_digest = _digest_json(request_principal or {})
        workflow_ref_digest = _digest(str(workflow_ref or DEFAULT_WORKFLOW_REF))
        registry_key = (principal_digest, workflow_ref_digest)
        with self._lock:
            entry = self._workflow_chain_registry.get(registry_key)
            if entry is None:
                entry = {
                    "lineage_scope_digest": _digest(secrets.token_urlsafe(48)),
                    "isolation_authorized": bool(isolation_authorized),
                    "history_complete": bool(history_complete),
                }
                self._workflow_chain_registry[registry_key] = entry
        return issue_server_workflow_chain(
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            request_principal=request_principal,
            retention_policy=self.retention_policy,
            key=self.workflow_chain_attestation_key,
            key_id=self.workflow_chain_key_id,
            isolation_authorized=entry["isolation_authorized"],
            history_complete=entry["history_complete"],
            lineage_scope_digest=entry["lineage_scope_digest"],
            now=now,
            ttl_seconds=ttl_seconds,
        )

    def _claim_row(self, kwargs: dict[str, Any], now: datetime) -> dict[str, Any]:
        workflow_chain = kwargs.get("workflow_chain")
        workflow_chain_verified = verify_workflow_chain(
            workflow_chain,
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            request_principal=kwargs.get("request_principal") or {},
            retention_policy=self.retention_policy,
            key=self.workflow_chain_attestation_key,
            expected_key_id=self.workflow_chain_key_id,
            now=now,
        ) if workflow_chain is not None else False
        projection_kwargs = dict(kwargs)
        projection_kwargs["now"] = now
        return _claim_projection(
            **projection_kwargs,
            workflow_chain_verified=workflow_chain_verified,
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            retention_policy=self.retention_policy,
        )

    def claim_authorization(self, **kwargs: Any) -> dict[str, Any]:
        now = _utc(kwargs.get("now") or datetime.now(timezone.utc))
        row = self._claim_row(kwargs, now)
        if _utc(row["expires_at"]) <= now:
            return {"status": "expired", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        if row["workflow_chain_present"] and not row["workflow_chain_verified"]:
            return {"status": "workflow_chain_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        nonce_key = (row["issuer_key_id"], row["nonce_digest"])
        fingerprint_key = (row["issuer_key_id"], row["action_fingerprint"])
        logical_operation_key = (
            (row["issuer_key_id"], row["logical_operation_digest"])
            if row["logical_operation_digest"]
            else None
        )
        with self._lock:
            if (
                nonce_key in self._claims
                or fingerprint_key in self._fingerprints
                or (logical_operation_key is not None and logical_operation_key in self._logical_operations)
            ):
                return {"status": "replayed", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            tenant_flow_rows = [
                flow
                for flow in self._flows
                if row["tenant_digest"]
                and flow["tenant_digest"] == row["tenant_digest"]
                and flow["status"] in {"pending", "active"}
                and _utc(flow["expires_at"]) > now
            ]
            flow_rows = _rows_for_claim_scope(tenant_flow_rows, row)
            flow_state = _flow_projection(flow_rows)
            flow_state["history_complete"] = _scope_history_complete(flow_rows, row)
            flow_block_status = _flow_block_status(row, flow_state)
            if flow_block_status:
                return {
                    "status": flow_block_status,
                    "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                    "flow_state": flow_state,
                    "history_complete": flow_state["history_complete"],
                }
            tenant_session_rows = [
                step
                for step in self._session_steps
                if row["tenant_digest"]
                and step["tenant_digest"] == row["tenant_digest"]
                and step["status"] in ACTIVE_SESSION_STATUSES
                and (
                    step["status"] in PERSISTENT_QUARANTINE_STATUSES
                    or _utc(step["expires_at"]) > now
                )
            ]
            session_rows = _rows_for_claim_scope(tenant_session_rows, row)
            session_block_status, session_state = _session_block_status(row, session_rows)
            session_state["history_complete"] = _scope_history_complete(session_rows, row)
            if session_block_status:
                return {
                    "status": session_block_status,
                    "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                    "flow_state": flow_state,
                    "session_state": session_state,
                    "history_complete": session_state["history_complete"],
                }
            stored = {
                **row,
                "grant_expires_at": row["expires_at"],
                # Session history survives the short bearer-grant lifetime and
                # remains enforceable for the signed flow-retention window.
                "expires_at": row["flow_expires_at"],
                "status": "claimed",
                "claimed_at": _iso(now),
            }
            self._claims[nonce_key] = stored
            self._fingerprints.add(fingerprint_key)
            if logical_operation_key is not None:
                self._logical_operations.add(logical_operation_key)
            self._grants[row["grant_digest"]] = stored
            if row["tenant_digest"] and row["context_digest"]:
                self._session_steps.append(stored)
                labels_to_insert = [*row["source_labels"], *(["egress"] if row["external_sink"] else [])]
                for label in labels_to_insert:
                    self._flows.append(
                        {
                            "tenant_digest": row["tenant_digest"],
                            "context_digest": row["context_digest"],
                            "workflow_chain_digest": row["workflow_chain_digest"],
                            "label": label,
                            "source_fingerprint": row["action_fingerprint"],
                            "grant_digest": row["grant_digest"],
                            "status": "pending",
                            "expires_at": row["flow_expires_at"],
                        }
                    )
        return {
            "status": "claimed",
            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
            "grant_token": kwargs["grant_token"],
            "expires_at": row["expires_at"],
            "retain_until": row["retain_until"],
            "retention_policy_version": row["retention_policy_version"],
            "retention_policy_digest": row["retention_policy_digest"],
            "workflow_chain_id": row["workflow_chain_id"],
            "history_complete": row["history_complete"],
            "nonce_digest": row["nonce_digest"],
            "logical_operation_digest": row["logical_operation_digest"],
            "outcome_receipt_required": row["outcome_receipt_required"],
            "flow_state": flow_state,
            "session_state": session_state,
        }

    def finalize_grant(
        self,
        grant_token: str,
        *,
        succeeded: bool | None = None,
        outcome: dict[str, Any] | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        grant_digest = _digest(grant_token)
        with self._lock:
            row = self._grants.get(grant_digest)
            if not row:
                return {"status": "unknown_grant", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            outcome_digest = None
            outcome_state = None
            if outcome is not None:
                if not self.outcome_attestation_key:
                    return {"status": "outcome_attestation_unavailable", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                if not verify_execution_outcome_receipt(
                    outcome,
                    self.outcome_attestation_key,
                    grant_token=grant_token,
                    action_fingerprint=row["action_fingerprint"],
                    logical_operation_digest=str(row["logical_operation_digest"] or ""),
                ):
                    return {"status": "outcome_receipt_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                try:
                    outcome_digest = execution_outcome_receipt_digest(outcome)
                    outcome_state = execution_outcome_transition_state(outcome)
                except (TypeError, ValueError):
                    return {"status": "outcome_receipt_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            if row["status"] != "claimed":
                if outcome is not None:
                    if outcome_digest == row.get("outcome_receipt_digest"):
                        return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, "idempotent": True}
                    previous_state = _decode_outcome_state(row.get("outcome_state"))
                    previous_sequence = int(row.get("outcome_sequence") or 0)
                    if int(outcome_state["sequence"]) == previous_sequence:
                        row["status"] = "conflict"
                        row["integrity_conflict"] = True
                        return {"status": "conflict", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                    if row["status"] not in OUTCOME_QUARANTINE_STATUSES:
                        return {
                            "status": _receipt_transition_error(previous_state, outcome_state),
                            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                        }
                    try:
                        outcome_state = validate_execution_outcome_transition(previous_state or {}, outcome)
                    except (TypeError, ValueError):
                        return {
                            "status": _receipt_transition_error(previous_state, outcome_state),
                            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                        }
                    row["outcome_receipt_digest"] = outcome_digest
                    row["outcome_sequence"] = int(outcome_state["sequence"])
                    row["outcome_state"] = outcome_state
                    row["status"] = str(outcome_state["status"])
                    row["finalized_at"] = _iso(now or datetime.now(timezone.utc))
                    self._update_flow_state(grant_digest, row["status"])
                    return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, "idempotent": True}
            if outcome is not None and succeeded is not None:
                return {"status": "ambiguous_finalization", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            if row["outcome_receipt_required"] and outcome is None:
                return {"status": "outcome_receipt_required", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            if outcome is not None:
                if int(outcome_state["sequence"]) != 1:
                    return {"status": "outcome_transition_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                row["outcome_receipt_digest"] = outcome_digest
                row["outcome_sequence"] = int(outcome_state["sequence"])
                row["outcome_state"] = outcome_state
                status = str(outcome_state["status"])
            else:
                if not isinstance(succeeded, bool):
                    return {"status": "ambiguous_finalization", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                status = "succeeded" if succeeded else "failed"
            row["status"] = status
            row["finalized_at"] = _iso(now or datetime.now(timezone.utc))
            self._update_flow_state(grant_digest, status)
            return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}

    def _update_flow_state(self, grant_digest: str, status: str) -> None:
        if status == "succeeded":
            self._flows = [
                flow
                for flow in self._flows
                if not (flow["grant_digest"] == grant_digest and flow["label"] == "egress")
            ]
            for flow in self._flows:
                if flow["grant_digest"] == grant_digest and flow["status"] == "pending":
                    flow["status"] = "active"
        elif status in {"failed", "failed_before_effect", "compensated"}:
            self._flows = [flow for flow in self._flows if flow["grant_digest"] != grant_digest]

    def flow_state(self, *, tenant_id: str, context_id: str, now: str | datetime | None = None) -> dict[str, Any]:
        tenant_digest, context_digest = _digest(self.authenticated_tenant_scope), _digest(context_id)
        instant = _utc(now or datetime.now(timezone.utc))
        with self._lock:
            rows = [
                flow
                for flow in self._flows
                if flow["tenant_digest"] == tenant_digest
                and flow["context_digest"] == context_digest
                and flow["status"] in {"pending", "active"}
                and _utc(flow["expires_at"]) > instant
            ]
        return {"ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, **_flow_projection(rows)}

    def session_state(self, *, tenant_id: str, context_id: str, now: str | datetime | None = None) -> dict[str, Any]:
        tenant_digest, context_digest = _digest(self.authenticated_tenant_scope), _digest(context_id)
        instant = _utc(now or datetime.now(timezone.utc))
        with self._lock:
            rows = [
                step
                for step in self._session_steps
                if step["tenant_digest"] == tenant_digest
                and step["context_digest"] == context_digest
                and step["status"] in ACTIVE_SESSION_STATUSES
                and (
                    step["status"] in PERSISTENT_QUARANTINE_STATUSES
                    or _utc(step["expires_at"]) > instant
                )
            ]
        return {"ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, **_session_projection(rows)}


class SQLiteRuntimeSecurityLedger:
    """Durable SQLite implementation with transactionally unique claims."""

    def __init__(
        self,
        path: str | pathlib.Path,
        *,
        outcome_attestation_key: str | bytes | None = None,
        authenticated_tenant_scope: str | None = None,
        retention_policy: LineageRetentionPolicy | None = None,
        workflow_chain_attestation_key: str | bytes | None = None,
        workflow_chain_key_id: str = "aana.workflow-chain.local",
    ) -> None:
        self.path = pathlib.Path(path)
        self.outcome_attestation_key = outcome_attestation_key
        self.tenant_scope_authenticated = bool(str(authenticated_tenant_scope or "").strip())
        self.authenticated_tenant_scope = str(authenticated_tenant_scope or LOCAL_SINGLE_TENANT_SCOPE)
        self.retention_policy = retention_policy or default_lineage_retention_policy()
        self.workflow_chain_key_managed = workflow_chain_attestation_key is not None
        self.workflow_chain_attestation_key = workflow_chain_attestation_key or secrets.token_bytes(32)
        self.workflow_chain_key_id = str(workflow_chain_key_id)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def issue_workflow_chain(
        self,
        *,
        request_principal: dict[str, Any],
        isolation_authorized: bool,
        history_complete: bool,
        workflow_ref: str = DEFAULT_WORKFLOW_REF,
        now: str | datetime | None = None,
        ttl_seconds: int = 30 * 24 * 60 * 60,
    ) -> VerifiedWorkflowChain:
        principal_digest = _digest_json(request_principal or {})
        workflow_ref_digest = _digest(str(workflow_ref or DEFAULT_WORKFLOW_REF))
        tenant_digest = _digest(self.authenticated_tenant_scope)
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            entry = connection.execute(
                """SELECT lineage_scope_digest, isolation_authorized, history_complete
                FROM workflow_chain_registry
                WHERE tenant_digest = ? AND principal_digest = ? AND workflow_ref_digest = ?""",
                (tenant_digest, principal_digest, workflow_ref_digest),
            ).fetchone()
            if entry is None:
                entry_values = {
                    "lineage_scope_digest": _digest(secrets.token_urlsafe(48)),
                    "isolation_authorized": bool(isolation_authorized),
                    "history_complete": bool(history_complete),
                }
                connection.execute(
                    """INSERT INTO workflow_chain_registry
                    (tenant_digest, principal_digest, workflow_ref_digest, lineage_scope_digest,
                     isolation_authorized, history_complete, retention_policy_version,
                     retention_policy_digest, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        tenant_digest,
                        principal_digest,
                        workflow_ref_digest,
                        entry_values["lineage_scope_digest"],
                        int(entry_values["isolation_authorized"]),
                        int(entry_values["history_complete"]),
                        self.retention_policy.version,
                        self.retention_policy.digest,
                        _iso(now or datetime.now(timezone.utc)),
                    ),
                )
            else:
                entry_values = dict(entry)
                connection.execute(
                    """UPDATE workflow_chain_registry
                    SET retention_policy_version = ?, retention_policy_digest = ?, updated_at = ?
                    WHERE tenant_digest = ? AND principal_digest = ? AND workflow_ref_digest = ?""",
                    (
                        self.retention_policy.version,
                        self.retention_policy.digest,
                        _iso(now or datetime.now(timezone.utc)),
                        tenant_digest,
                        principal_digest,
                        workflow_ref_digest,
                    ),
                )
        return issue_server_workflow_chain(
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            request_principal=request_principal,
            retention_policy=self.retention_policy,
            key=self.workflow_chain_attestation_key,
            key_id=self.workflow_chain_key_id,
            isolation_authorized=bool(entry_values["isolation_authorized"]),
            history_complete=bool(entry_values["history_complete"]),
            lineage_scope_digest=str(entry_values["lineage_scope_digest"]),
            now=now,
            ttl_seconds=ttl_seconds,
        )

    def _claim_row(self, kwargs: dict[str, Any], now: datetime) -> dict[str, Any]:
        workflow_chain = kwargs.get("workflow_chain")
        workflow_chain_verified = verify_workflow_chain(
            workflow_chain,
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            request_principal=kwargs.get("request_principal") or {},
            retention_policy=self.retention_policy,
            key=self.workflow_chain_attestation_key,
            expected_key_id=self.workflow_chain_key_id,
            now=now,
        ) if workflow_chain is not None else False
        projection_kwargs = dict(kwargs)
        projection_kwargs["now"] = now
        return _claim_projection(
            **projection_kwargs,
            workflow_chain_verified=workflow_chain_verified,
            authenticated_tenant_scope=self.authenticated_tenant_scope,
            retention_policy=self.retention_policy,
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=10.0, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 10000")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS authorization_claims (
                    issuer_key_id TEXT NOT NULL,
                    nonce_digest TEXT NOT NULL,
                    action_fingerprint TEXT NOT NULL,
                    attestation_set_digest TEXT NOT NULL,
                    grant_digest TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL,
                    claimed_at TEXT NOT NULL,
                    finalized_at TEXT,
                    expires_at TEXT NOT NULL,
                    logical_operation_digest TEXT,
                    outcome_receipt_required INTEGER NOT NULL DEFAULT 0,
                    outcome_receipt_digest TEXT,
                    outcome_sequence INTEGER,
                    outcome_state TEXT,
                    integrity_conflict INTEGER NOT NULL DEFAULT 0,
                    workflow_chain_digest TEXT,
                    history_complete INTEGER NOT NULL DEFAULT 0,
                    retention_policy_version TEXT NOT NULL DEFAULT '',
                    retention_policy_digest TEXT NOT NULL DEFAULT '',
                    retention_policy_key_id TEXT NOT NULL DEFAULT '',
                    retain_until TEXT,
                    PRIMARY KEY (issuer_key_id, nonce_digest),
                    UNIQUE (issuer_key_id, action_fingerprint)
                );
                CREATE TABLE IF NOT EXISTS flow_labels (
                    tenant_digest TEXT NOT NULL,
                    context_digest TEXT NOT NULL,
                    workflow_chain_digest TEXT,
                    label TEXT NOT NULL,
                    source_fingerprint TEXT NOT NULL,
                    grant_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    retention_policy_version TEXT NOT NULL DEFAULT '',
                    retention_policy_digest TEXT NOT NULL DEFAULT '',
                    retention_policy_key_id TEXT NOT NULL DEFAULT '',
                    retain_until TEXT,
                    PRIMARY KEY (tenant_digest, context_digest, label, source_fingerprint)
                );
                CREATE INDEX IF NOT EXISTS flow_context_idx
                    ON flow_labels (tenant_digest, context_digest, status, expires_at);
                CREATE TABLE IF NOT EXISTS session_steps (
                    tenant_digest TEXT NOT NULL,
                    context_digest TEXT NOT NULL,
                    workflow_chain_digest TEXT,
                    grant_digest TEXT NOT NULL UNIQUE,
                    action_fingerprint TEXT NOT NULL,
                    action_effects TEXT NOT NULL,
                    action_beta REAL NOT NULL,
                    target_environment TEXT NOT NULL,
                    subject_digest TEXT NOT NULL,
                    principal_digest TEXT NOT NULL DEFAULT '',
                    authority_tenant_digest TEXT NOT NULL DEFAULT '',
                    authority_resource_digest TEXT NOT NULL DEFAULT '',
                    authority_action_digest TEXT NOT NULL DEFAULT '',
                    authority_policy_digest TEXT NOT NULL DEFAULT '',
                    retention_policy_version TEXT NOT NULL DEFAULT '',
                    retention_policy_digest TEXT NOT NULL DEFAULT '',
                    retention_policy_key_id TEXT NOT NULL DEFAULT '',
                    retain_until TEXT,
                    session_scope_digest TEXT,
                    status TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_digest, context_digest, action_fingerprint)
                );
                CREATE INDEX IF NOT EXISTS session_context_idx
                    ON session_steps (tenant_digest, context_digest, status, expires_at);
                CREATE TABLE IF NOT EXISTS workflow_chain_registry (
                    tenant_digest TEXT NOT NULL,
                    principal_digest TEXT NOT NULL,
                    workflow_ref_digest TEXT NOT NULL,
                    lineage_scope_digest TEXT NOT NULL,
                    isolation_authorized INTEGER NOT NULL,
                    history_complete INTEGER NOT NULL,
                    retention_policy_version TEXT NOT NULL,
                    retention_policy_digest TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (tenant_digest, principal_digest, workflow_ref_digest),
                    UNIQUE (tenant_digest, lineage_scope_digest)
                );
                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(session_steps)").fetchall()}
            session_column_specs = {
                "workflow_chain_digest": "TEXT",
                "principal_digest": "TEXT NOT NULL DEFAULT ''",
                "authority_tenant_digest": "TEXT NOT NULL DEFAULT ''",
                "authority_resource_digest": "TEXT NOT NULL DEFAULT ''",
                "authority_action_digest": "TEXT NOT NULL DEFAULT ''",
                "authority_policy_digest": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_version": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_digest": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_key_id": "TEXT NOT NULL DEFAULT ''",
                "retain_until": "TEXT",
            }
            for name, specification in session_column_specs.items():
                if name not in columns:
                    connection.execute(f"ALTER TABLE session_steps ADD COLUMN {name} {specification}")
            flow_columns = {row["name"] for row in connection.execute("PRAGMA table_info(flow_labels)").fetchall()}
            flow_column_specs = {
                "workflow_chain_digest": "TEXT",
                "retention_policy_version": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_digest": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_key_id": "TEXT NOT NULL DEFAULT ''",
                "retain_until": "TEXT",
            }
            for name, specification in flow_column_specs.items():
                if name not in flow_columns:
                    connection.execute(f"ALTER TABLE flow_labels ADD COLUMN {name} {specification}")
            claim_columns = {row["name"] for row in connection.execute("PRAGMA table_info(authorization_claims)").fetchall()}
            claim_column_specs = {
                "logical_operation_digest": "TEXT",
                "outcome_receipt_required": "INTEGER NOT NULL DEFAULT 0",
                "outcome_receipt_digest": "TEXT",
                "outcome_sequence": "INTEGER",
                "outcome_state": "TEXT",
                "integrity_conflict": "INTEGER NOT NULL DEFAULT 0",
                "workflow_chain_digest": "TEXT",
                "history_complete": "INTEGER NOT NULL DEFAULT 0",
                "retention_policy_version": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_digest": "TEXT NOT NULL DEFAULT ''",
                "retention_policy_key_id": "TEXT NOT NULL DEFAULT ''",
                "retain_until": "TEXT",
            }
            for name, specification in claim_column_specs.items():
                if name not in claim_columns:
                    connection.execute(f"ALTER TABLE authorization_claims ADD COLUMN {name} {specification}")
            migration_now = datetime.now(timezone.utc)
            legacy_retain_until = _iso(
                migration_now
                + timedelta(
                    seconds=self.retention_policy.retention_seconds(
                        source_labels=["credential", "sensitive", "egress"],
                        action_effects=list(SESSION_HIGH_BETA_EFFECTS),
                        target_environment="production",
                    )
                )
            )
            connection.execute(
                """UPDATE flow_labels
                SET expires_at = CASE
                        WHEN julianday(expires_at) < julianday(?) THEN ? ELSE expires_at END,
                    retain_until = CASE
                        WHEN retain_until IS NULL OR julianday(retain_until) < julianday(?) THEN ? ELSE retain_until END,
                    retention_policy_version = ?, retention_policy_digest = ?, retention_policy_key_id = ?
                WHERE retention_policy_version = '' OR retention_policy_version IS NULL""",
                (
                    legacy_retain_until,
                    legacy_retain_until,
                    legacy_retain_until,
                    legacy_retain_until,
                    self.retention_policy.version,
                    self.retention_policy.digest,
                    self.retention_policy.key_id,
                ),
            )
            connection.execute(
                """UPDATE session_steps
                SET expires_at = CASE
                        WHEN julianday(expires_at) < julianday(?) THEN ? ELSE expires_at END,
                    retain_until = CASE
                        WHEN retain_until IS NULL OR julianday(retain_until) < julianday(?) THEN ? ELSE retain_until END,
                    retention_policy_version = ?, retention_policy_digest = ?, retention_policy_key_id = ?
                WHERE retention_policy_version = '' OR retention_policy_version IS NULL""",
                (
                    legacy_retain_until,
                    legacy_retain_until,
                    legacy_retain_until,
                    legacy_retain_until,
                    self.retention_policy.version,
                    self.retention_policy.digest,
                    self.retention_policy.key_id,
                ),
            )
            connection.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS authorization_logical_operation_idx
                ON authorization_claims (issuer_key_id, logical_operation_digest)
                WHERE logical_operation_digest IS NOT NULL"""
            )

    def claim_authorization(self, **kwargs: Any) -> dict[str, Any]:
        now = _utc(kwargs.get("now") or datetime.now(timezone.utc))
        row = self._claim_row(kwargs, now)
        if _utc(row["expires_at"]) <= now:
            return {"status": "expired", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        if row["workflow_chain_present"] and not row["workflow_chain_verified"]:
            return {"status": "workflow_chain_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            duplicate = connection.execute(
                """SELECT 1 FROM authorization_claims
                WHERE issuer_key_id = ? AND (
                    nonce_digest = ? OR action_fingerprint = ? OR
                    (? IS NOT NULL AND logical_operation_digest = ?)
                )
                LIMIT 1""",
                (
                    row["issuer_key_id"], row["nonce_digest"], row["action_fingerprint"],
                    row["logical_operation_digest"], row["logical_operation_digest"],
                ),
            ).fetchone()
            if duplicate is not None:
                connection.execute("ROLLBACK")
                return {"status": "replayed", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            tenant_flow_rows = []
            if row["tenant_digest"]:
                tenant_flow_rows = connection.execute(
                    """SELECT workflow_chain_digest, label, status FROM flow_labels
                    WHERE tenant_digest = ?
                      AND status IN ('pending', 'active') AND expires_at > ?""",
                    (row["tenant_digest"], _iso(now)),
                ).fetchall()
            flow_rows = _rows_for_claim_scope(tenant_flow_rows, row)
            flow_state = _flow_projection(flow_rows)
            flow_state["history_complete"] = _scope_history_complete(flow_rows, row)
            flow_block_status = _flow_block_status(row, flow_state)
            if flow_block_status:
                connection.execute("ROLLBACK")
                return {
                    "status": flow_block_status,
                    "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                    "flow_state": flow_state,
                    "history_complete": flow_state["history_complete"],
                }
            tenant_session_rows = []
            if row["tenant_digest"]:
                tenant_session_rows = connection.execute(
                    """SELECT workflow_chain_digest, action_effects, action_beta, target_environment, subject_digest,
                              principal_digest, authority_policy_digest, session_scope_digest, status
                    FROM session_steps
                    WHERE tenant_digest = ?
                      AND status IN ('claimed', 'succeeded', 'reconciliation_required', 'compensation_failed', 'conflict', 'compensated')
                      AND (expires_at > ? OR status IN ('reconciliation_required', 'compensation_failed', 'conflict'))""",
                    (row["tenant_digest"], _iso(now)),
                ).fetchall()
            session_rows = _rows_for_claim_scope(tenant_session_rows, row)
            session_block_status, session_state = _session_block_status(row, session_rows)
            session_state["history_complete"] = _scope_history_complete(session_rows, row)
            if session_block_status:
                connection.execute("ROLLBACK")
                return {
                    "status": session_block_status,
                    "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                    "flow_state": flow_state,
                    "session_state": session_state,
                    "history_complete": session_state["history_complete"],
                }
            connection.execute(
                """INSERT INTO authorization_claims
                (issuer_key_id, nonce_digest, action_fingerprint, attestation_set_digest,
                 grant_digest, status, claimed_at, expires_at, logical_operation_digest,
                 outcome_receipt_required, workflow_chain_digest, history_complete,
                 retention_policy_version, retention_policy_digest,
                 retention_policy_key_id, retain_until)
                VALUES (?, ?, ?, ?, ?, 'claimed', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    row["issuer_key_id"], row["nonce_digest"], row["action_fingerprint"],
                    row["attestation_set_digest"], row["grant_digest"], _iso(now), row["expires_at"],
                    row["logical_operation_digest"], int(row["outcome_receipt_required"]),
                    row["workflow_chain_digest"], int(row["history_complete"]),
                    row["retention_policy_version"], row["retention_policy_digest"],
                    row["retention_policy_key_id"], row["retain_until"],
                ),
            )
            if row["tenant_digest"] and row["context_digest"]:
                connection.execute(
                    """INSERT INTO session_steps
                    (tenant_digest, context_digest, workflow_chain_digest, grant_digest, action_fingerprint,
                     action_effects, action_beta, target_environment, subject_digest,
                     principal_digest, authority_tenant_digest, authority_resource_digest,
                     authority_action_digest, authority_policy_digest,
                     retention_policy_version, retention_policy_digest, retention_policy_key_id,
                     retain_until, session_scope_digest, status, expires_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'claimed', ?)""",
                    (
                        row["tenant_digest"], row["context_digest"], row["workflow_chain_digest"], row["grant_digest"],
                        row["action_fingerprint"], json.dumps(row["action_effects"], separators=(",", ":")),
                        row["action_beta"], row["target_environment"], row["subject_digest"],
                        row["principal_digest"], row["authority_tenant_digest"],
                        row["authority_resource_digest"], row["authority_action_digest"],
                        row["authority_policy_digest"],
                        row["retention_policy_version"], row["retention_policy_digest"],
                        row["retention_policy_key_id"], row["retain_until"],
                        row["session_scope_digest"], row["flow_expires_at"],
                    ),
                )
                labels_to_insert = [*row["source_labels"], *(["egress"] if row["external_sink"] else [])]
                for label in labels_to_insert:
                    connection.execute(
                        """INSERT INTO flow_labels
                        (tenant_digest, context_digest, workflow_chain_digest, label, source_fingerprint,
                         grant_digest, status, expires_at, retention_policy_version,
                         retention_policy_digest, retention_policy_key_id, retain_until)
                        VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)""",
                        (
                            row["tenant_digest"], row["context_digest"], row["workflow_chain_digest"], label,
                            row["action_fingerprint"], row["grant_digest"], row["flow_expires_at"],
                            row["retention_policy_version"], row["retention_policy_digest"],
                            row["retention_policy_key_id"], row["retain_until"],
                        ),
                    )
            connection.execute("COMMIT")
        except sqlite3.IntegrityError:
            connection.execute("ROLLBACK")
            return {"status": "replayed", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()
        return {
            "status": "claimed",
            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
            "grant_token": kwargs["grant_token"],
            "expires_at": row["expires_at"],
            "retain_until": row["retain_until"],
            "retention_policy_version": row["retention_policy_version"],
            "retention_policy_digest": row["retention_policy_digest"],
            "workflow_chain_id": row["workflow_chain_id"],
            "history_complete": row["history_complete"],
            "nonce_digest": row["nonce_digest"],
            "logical_operation_digest": row["logical_operation_digest"],
            "outcome_receipt_required": row["outcome_receipt_required"],
            "flow_state": flow_state,
            "session_state": session_state,
        }

    def finalize_grant(
        self,
        grant_token: str,
        *,
        succeeded: bool | None = None,
        outcome: dict[str, Any] | None = None,
        now: str | datetime | None = None,
    ) -> dict[str, Any]:
        grant_digest = _digest(grant_token)
        connection = self._connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """SELECT status, action_fingerprint, logical_operation_digest,
                          outcome_receipt_required, outcome_receipt_digest,
                          outcome_sequence, outcome_state
                FROM authorization_claims WHERE grant_digest = ?""",
                (grant_digest,),
            ).fetchone()
            if row is None:
                connection.execute("ROLLBACK")
                return {"status": "unknown_grant", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            outcome_digest = None
            outcome_state = None
            if outcome is not None:
                if not self.outcome_attestation_key or not verify_execution_outcome_receipt(
                    outcome,
                    self.outcome_attestation_key,
                    grant_token=grant_token,
                    action_fingerprint=row["action_fingerprint"],
                    logical_operation_digest=str(row["logical_operation_digest"] or ""),
                ):
                    connection.execute("ROLLBACK")
                    return {"status": "outcome_receipt_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                try:
                    outcome_digest = execution_outcome_receipt_digest(outcome)
                    outcome_state = execution_outcome_transition_state(outcome)
                except (TypeError, ValueError):
                    connection.execute("ROLLBACK")
                    return {"status": "outcome_receipt_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            if row["status"] != "claimed":
                if outcome is not None:
                    if outcome_digest == row["outcome_receipt_digest"]:
                        connection.execute("ROLLBACK")
                        return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, "idempotent": True}
                    previous_state = _decode_outcome_state(row["outcome_state"])
                    previous_sequence = int(row["outcome_sequence"] or 0)
                    if int(outcome_state["sequence"]) == previous_sequence:
                        connection.execute(
                            """UPDATE authorization_claims
                            SET status = 'conflict', integrity_conflict = 1
                            WHERE grant_digest = ?""",
                            (grant_digest,),
                        )
                        connection.execute(
                            "UPDATE session_steps SET status = 'conflict' WHERE grant_digest = ?",
                            (grant_digest,),
                        )
                        connection.execute("COMMIT")
                        return {"status": "conflict", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                    if row["status"] not in OUTCOME_QUARANTINE_STATUSES:
                        connection.execute("ROLLBACK")
                        return {
                            "status": _receipt_transition_error(previous_state, outcome_state),
                            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                        }
                    try:
                        outcome_state = validate_execution_outcome_transition(previous_state or {}, outcome)
                    except (TypeError, ValueError):
                        connection.execute("ROLLBACK")
                        return {
                            "status": _receipt_transition_error(previous_state, outcome_state),
                            "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION,
                        }
                    status = str(outcome_state["status"])
                    connection.execute(
                        """UPDATE authorization_claims
                        SET status = ?, finalized_at = ?, outcome_receipt_digest = ?,
                            outcome_sequence = ?, outcome_state = ?
                        WHERE grant_digest = ?""",
                        (
                            status,
                            _iso(now or datetime.now(timezone.utc)),
                            outcome_digest,
                            int(outcome_state["sequence"]),
                            json.dumps(outcome_state, separators=(",", ":"), sort_keys=True),
                            grant_digest,
                        ),
                    )
                    connection.execute(
                        "UPDATE session_steps SET status = ? WHERE grant_digest = ?",
                        (status, grant_digest),
                    )
                    self._update_sqlite_flow_state(connection, grant_digest, status)
                    connection.execute("COMMIT")
                    return {"status": status, "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                connection.execute("ROLLBACK")
                return {"status": row["status"], "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, "idempotent": True}
            if outcome is not None and succeeded is not None:
                connection.execute("ROLLBACK")
                return {"status": "ambiguous_finalization", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            if bool(row["outcome_receipt_required"]) and outcome is None:
                connection.execute("ROLLBACK")
                return {"status": "outcome_receipt_required", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
            outcome_sequence = None
            encoded_outcome_state = None
            if outcome is not None:
                if int(outcome_state["sequence"]) != 1:
                    connection.execute("ROLLBACK")
                    return {"status": "outcome_transition_invalid", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                outcome_sequence = int(outcome_state["sequence"])
                encoded_outcome_state = json.dumps(outcome_state, separators=(",", ":"), sort_keys=True)
                status = str(outcome_state["status"])
            else:
                if not isinstance(succeeded, bool):
                    connection.execute("ROLLBACK")
                    return {"status": "ambiguous_finalization", "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
                status = "succeeded" if succeeded else "failed"
            connection.execute(
                """UPDATE authorization_claims
                SET status = ?, finalized_at = ?, outcome_receipt_digest = ?, outcome_sequence = ?, outcome_state = ?
                WHERE grant_digest = ?""",
                (
                    status,
                    _iso(now or datetime.now(timezone.utc)),
                    outcome_digest,
                    outcome_sequence,
                    encoded_outcome_state,
                    grant_digest,
                ),
            )
            connection.execute(
                "UPDATE session_steps SET status = ? WHERE grant_digest = ?",
                (status, grant_digest),
            )
            self._update_sqlite_flow_state(connection, grant_digest, status)
            connection.execute("COMMIT")
            return {"status": status, "ledger_version": RUNTIME_SECURITY_LEDGER_VERSION}
        except Exception:
            connection.execute("ROLLBACK")
            raise
        finally:
            connection.close()

    @staticmethod
    def _update_sqlite_flow_state(connection: sqlite3.Connection, grant_digest: str, status: str) -> None:
        if status == "succeeded":
            connection.execute("DELETE FROM flow_labels WHERE grant_digest = ? AND label = 'egress'", (grant_digest,))
            connection.execute("UPDATE flow_labels SET status = 'active' WHERE grant_digest = ?", (grant_digest,))
        elif status in {"failed", "failed_before_effect", "compensated"}:
            connection.execute("DELETE FROM flow_labels WHERE grant_digest = ?", (grant_digest,))

    def flow_state(self, *, tenant_id: str, context_id: str, now: str | datetime | None = None) -> dict[str, Any]:
        rows = self._connect()
        try:
            values = rows.execute(
                """SELECT label, status FROM flow_labels
                WHERE tenant_digest = ? AND context_digest = ?
                  AND status IN ('pending', 'active') AND expires_at > ?""",
                (_digest(self.authenticated_tenant_scope), _digest(context_id), _iso(now or datetime.now(timezone.utc))),
            ).fetchall()
        finally:
            rows.close()
        return {"ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, **_flow_projection(values)}

    def session_state(self, *, tenant_id: str, context_id: str, now: str | datetime | None = None) -> dict[str, Any]:
        connection = self._connect()
        try:
            values = connection.execute(
                """SELECT action_effects, action_beta, target_environment, subject_digest,
                          principal_digest, authority_policy_digest, session_scope_digest, status
                FROM session_steps
                WHERE tenant_digest = ? AND context_digest = ?
                  AND status IN ('claimed', 'succeeded', 'reconciliation_required', 'compensation_failed', 'conflict', 'compensated')
                  AND (expires_at > ? OR status IN ('reconciliation_required', 'compensation_failed', 'conflict'))""",
                (_digest(self.authenticated_tenant_scope), _digest(context_id), _iso(now or datetime.now(timezone.utc))),
            ).fetchall()
        finally:
            connection.close()
        return {"ledger_version": RUNTIME_SECURITY_LEDGER_VERSION, **_session_projection(values)}


__all__ = [
    "InMemoryRuntimeSecurityLedger",
    "RUNTIME_SECURITY_LEDGER_VERSION",
    "SQLiteRuntimeSecurityLedger",
    "new_grant_token",
]
