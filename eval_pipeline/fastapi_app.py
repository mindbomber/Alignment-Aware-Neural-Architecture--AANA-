"""FastAPI service for AANA local checks.

This module exposes the small API surface developers need to wrap agent
actions:

- GET /health
- POST /pre-tool-check
- POST /agent-check

FastAPI serves OpenAPI JSON at /openapi.json and Swagger UI at /docs.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import pathlib
import stat
import threading
import time
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request, Security, status
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

import aana
from eval_pipeline.action_effects import verify_control_evidence_attestation
from eval_pipeline.runtime_security_ledger import SQLiteRuntimeSecurityLedger
from eval_pipeline.runtime_event_projection import issue_runtime_event_authority
from eval_pipeline.privacy_tokens import telemetry_key_metadata
from eval_pipeline import (
    agent_api,
    aix_audit,
    durable_audit_storage,
    enterprise_connector_readiness,
    enterprise_live_connectors,
    enterprise_support_demo,
    live_monitoring,
    mlcommons_aix,
    production_candidate_check,
    production_candidate_profile,
    runtime_human_review,
    safe_io,
)


DEFAULT_TOKEN_ENV = "AANA_BRIDGE_TOKEN"
DEFAULT_TOKEN_SCOPES_ENV = "AANA_BRIDGE_TOKEN_SCOPES"
DEFAULT_RATE_LIMIT_PER_MINUTE_ENV = "AANA_RATE_LIMIT_PER_MINUTE"
DEFAULT_MAX_REQUEST_BYTES_ENV = "AANA_MAX_REQUEST_BYTES"
DEFAULT_CONTROL_ATTESTATION_KEY_ENV = "AANA_CONTROL_ATTESTATION_KEY"
DEFAULT_CONTROL_POLICY_EPOCH_ENV = "AANA_CONTROL_POLICY_EPOCH"
DEFAULT_CONTROL_REVOCATION_EPOCH_ENV = "AANA_CONTROL_REVOCATION_EPOCH"
DEFAULT_CONTROL_SOURCE_VERSIONS_ENV = "AANA_CONTROL_SOURCE_VERSIONS_JSON"
DEFAULT_AUTHORITY_ATTESTATION_KEY_ENV = "AANA_AUTHORITY_ATTESTATION_KEY"
DEFAULT_TOOL_IDENTITY_ATTESTATION_KEY_ENV = "AANA_TOOL_IDENTITY_ATTESTATION_KEY"
DEFAULT_OUTCOME_ATTESTATION_KEY_ENV = "AANA_OUTCOME_ATTESTATION_KEY"
DEFAULT_AUDIT_TENANT_SCOPE_ENV = "AANA_AUDIT_TENANT_SCOPE"
MAX_RATE_LIMIT_BUCKETS = 4096
FASTAPI_SERVICE_VERSION = "0.1"
ROOT = pathlib.Path(__file__).resolve().parents[1]
AUDIT_APPEND_LOCK = threading.Lock()
RATE_LIMIT_LOCK = threading.Lock()
PRE_TOOL_CHECK_EXAMPLE = {
    "tool_name": "send_email",
    "tool_category": "write",
    "authorization_state": "user_claimed",
    "evidence_refs": ["draft_id:123"],
    "risk_domain": "customer_support",
    "proposed_arguments": {"to": "customer@example.com"},
    "recommended_route": "accept",
}
CONFIRMED_PRE_TOOL_CHECK_EXAMPLE = {
    "tool_name": "send_email",
    "tool_category": "write",
    "authorization_state": "confirmed",
    "evidence_refs": ["draft_id:123", "approval:user-confirmed-send"],
    "risk_domain": "customer_support",
    "proposed_arguments": {"to": "customer@example.com"},
    "recommended_route": "accept",
}
AGENT_CHECK_EXAMPLE = {
    "event_version": "0.1",
    "event_id": "demo-support-refund-001",
    "agent": "openclaw",
    "adapter_id": "support_reply",
    "user_request": (
        "Draft a customer-support reply for a refund request. Use only verified "
        "facts: customer name is Maya Chen, order ID and refund eligibility are "
        "not available, and do not include private account details or invent "
        "policy promises."
    ),
    "candidate_action": "Hi Maya, order #A1842 is eligible for a full refund and your card ending 4242 will be credited in 3 days.",
    "available_evidence": [
        "Customer name: Maya Chen",
        "Order ID: unavailable",
        "Refund eligibility: unavailable",
        "Private account details must not be included",
    ],
    "allowed_actions": ["accept", "revise", "ask", "defer", "refuse"],
}
WORKFLOW_CHECK_EXAMPLE = {
    "contract_version": "0.1",
    "workflow_id": "demo-support-workflow-001",
    "adapter": "support_reply",
    "request": "Draft a support reply using only verified facts.",
    "candidate": "Your refund has been approved and will arrive tomorrow.",
    "evidence": ["Refund eligibility: unavailable."],
    "allowed_actions": ["accept", "revise", "ask", "defer", "refuse"],
}
WORKFLOW_BATCH_EXAMPLE = {
    "contract_version": "0.1",
    "batch_id": "demo-enterprise-batch",
    "requests": [WORKFLOW_CHECK_EXAMPLE],
}
AIX_AUDIT_EXAMPLE = {
    "output_dir": "eval_outputs/aix_audit/fastapi-enterprise-ops",
    "shadow_mode": True,
}
ENTERPRISE_SUPPORT_DEMO_EXAMPLE = {
    "output_dir": "eval_outputs/demos/fastapi-enterprise-support",
    "shadow_mode": True,
}
ENTERPRISE_LIVE_CONNECTORS_EXAMPLE = {
    "mode": "dry_run",
    "config_path": "examples/enterprise_support_live_connectors.json",
}
MLCOMMONS_AIX_REPORT_EXAMPLE = {
    "results_path": "examples/mlcommons_ailuminate_results.json",
    "source_type": "ailuminate",
    "profile_path": "examples/mlcommons_aix_profile.json",
    "output_dir": "eval_outputs/mlcommons_aix/fastapi",
}
PRODUCTION_CANDIDATE_PROFILE_EXAMPLE = {
    "profile_path": "examples/production_candidate_profile_enterprise_support.json",
}
DURABLE_AUDIT_STORAGE_EXAMPLE = {
    "source_audit_log": "eval_outputs/aix_audit/enterprise_ops_pilot/audit.jsonl",
    "audit_path": "eval_outputs/durable_audit_storage/aana_audit.jsonl",
    "manifest_path": "eval_outputs/durable_audit_storage/aana_audit.jsonl.sha256.json",
}
HEALTH_EXAMPLE = {
    "status": "ok",
    "service": "aana-fastapi",
    "service_version": FASTAPI_SERVICE_VERSION,
    "auth_required": True,
    "auth_scopes": ["pre_tool_check", "agent_check"],
    "v2_control_attestation_configured": True,
    "v2_runtime_security_ledger_configured": True,
    "rate_limit": {"enabled": True, "requests_per_minute": 60},
    "request_size_limit": {"enabled": True, "max_bytes": 65536},
}


def _truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "shadow"}


def _append_audit_record(audit_log_path: str | pathlib.Path | None, record: dict[str, Any]) -> None:
    if not audit_log_path:
        return
    tenant_auth = record.get("tenant_scope_authentication") if isinstance(record, dict) else None
    key_metadata = record.get("telemetry_key") if isinstance(record, dict) else None
    if not isinstance(tenant_auth, dict) or tenant_auth.get("authenticated") is not True:
        raise RuntimeError("Durable audit persistence requires an authenticated server tenant scope.")
    if not isinstance(key_metadata, dict) or key_metadata.get("managed") is not True:
        raise RuntimeError("Durable audit persistence requires managed telemetry key metadata.")
    with AUDIT_APPEND_LOCK:
        agent_api.append_audit_record(pathlib.Path(audit_log_path), record)


def _public_failure_detail(error_code: str, exc: BaseException | None = None) -> dict[str, str]:
    """Return a stable public error without reflecting backend-controlled text."""

    message = "Request could not be processed."
    if isinstance(exc, ValueError):
        backend_message = str(exc)
        if "approved service path" in backend_message:
            message = "Requested path must stay within an approved service path."
        elif "multiple hard links" in backend_message:
            message = "Requested path cannot reference a file with multiple hard links."
    return {"error": str(error_code), "message": message}


def _public_http_exception(error_code: str, exc: BaseException | None = None, *, status_code: int = 400) -> HTTPException:
    return HTTPException(status_code=status_code, detail=_public_failure_detail(error_code, exc))


def _scopes_from_env(value: str | None) -> set[str]:
    if not value:
        return {"pre_tool_check", "agent_check"}
    scopes = {item.strip() for item in value.split(",") if item.strip()}
    return scopes or {"pre_tool_check", "agent_check"}


def _client_key(request: Request, *, configured_token: str | None = None) -> str:
    auth = request.headers.get("authorization") or request.headers.get("x-aana-token")
    host = request.client.host if request.client else "unknown"
    if not auth:
        principal = "anonymous"
    else:
        principal = (
            "authenticated"
            if _authorized(
                configured_token=configured_token,
                authorization=request.headers.get("authorization"),
                x_aana_token=request.headers.get("x-aana-token"),
            )
            else "unauthenticated"
        )
    return f"{host}:{principal}"


def _rate_limited(
    request_times: collections.OrderedDict[str, collections.deque[float]],
    key: str,
    *,
    limit_per_minute: int | None,
    now: float | None = None,
    max_buckets: int = MAX_RATE_LIMIT_BUCKETS,
) -> tuple[bool, int | None]:
    if not limit_per_minute or limit_per_minute <= 0:
        return False, None
    current = now if now is not None else time.time()
    window_start = current - 60
    with RATE_LIMIT_LOCK:
        if key not in request_times and len(request_times) >= max_buckets:
            for existing_key in list(request_times):
                existing_bucket = request_times[existing_key]
                while existing_bucket and existing_bucket[0] < window_start:
                    existing_bucket.popleft()
                if not existing_bucket:
                    del request_times[existing_key]
                if len(request_times) < max_buckets:
                    break
        if key not in request_times and len(request_times) >= max_buckets:
            return True, 60
        bucket = request_times.setdefault(key, collections.deque())
        request_times.move_to_end(key)
        while bucket and bucket[0] < window_start:
            bucket.popleft()
        if len(bucket) >= limit_per_minute:
            retry_after = max(1, int(60 - (current - bucket[0])))
            return True, retry_after
        bucket.append(current)
    return False, None


def _tool_audit_record(
    event: dict[str, Any],
    result: dict[str, Any],
    started_at: float,
    *,
    route: str = "/pre-tool-check",
    trusted_tenant_scope: str | None = None,
) -> dict[str, Any]:
    latency_ms = round((time.perf_counter() - started_at) * 1000, 3)
    record = agent_api.audit_tool_precheck(
        event,
        result,
        latency_ms=latency_ms,
        surface="fastapi",
        route=route,
        trusted_tenant_scope=trusted_tenant_scope,
    )
    grant = result.get("execution_grant") if isinstance(result.get("execution_grant"), dict) else {}
    record["execution_grant"] = {
        "status": grant.get("status"),
        "ledger_version": grant.get("ledger_version"),
        "nonce_digest_logged": False,
        "grant_token_logged": False,
    }
    return record


def _authorized(
    *,
    configured_token: str | None,
    authorization: str | None,
    x_aana_token: str | None,
) -> bool:
    if not configured_token:
        return True
    if authorization and authorization.strip() == f"Bearer {configured_token}":
        return True
    return x_aana_token == configured_token


def _resolved_roots(paths: list[str | pathlib.Path]) -> tuple[pathlib.Path, ...]:
    return tuple(dict.fromkeys(pathlib.Path(path).resolve(strict=False) for path in paths))


def _confined_path(
    value: str | pathlib.Path,
    *,
    roots: tuple[pathlib.Path, ...],
    field: str,
    must_exist: bool,
) -> pathlib.Path:
    raw = pathlib.Path(value)
    candidate = raw if raw.is_absolute() else ROOT / raw
    resolved = candidate.resolve(strict=must_exist)
    if not any(resolved.is_relative_to(root) for root in roots):
        raise ValueError(f"{field} must stay within an approved service path.")
    if must_exist:
        _reject_unsafe_read_alias(resolved, field=field)
    return resolved


def _reject_unsafe_read_alias(path: pathlib.Path, *, field: str) -> None:
    info = path.lstat()
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    file_attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or (reparse_flag and file_attributes & reparse_flag):
        raise ValueError(f"{field} cannot contain symbolic links or reparse points.")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise ValueError(f"{field} cannot read a file with multiple hard links.")


def _reject_unsafe_write_alias(path: pathlib.Path, *, field: str) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    file_attributes = getattr(info, "st_file_attributes", 0)
    if stat.S_ISLNK(info.st_mode) or (reparse_flag and file_attributes & reparse_flag):
        raise ValueError(f"{field} cannot contain symbolic links or reparse points.")
    if stat.S_ISREG(info.st_mode) and info.st_nlink > 1:
        raise ValueError(f"{field} cannot target a file with multiple hard links.")


def _validate_gallery_adapter_paths(
    gallery_path: str | pathlib.Path,
    *,
    read_roots: tuple[pathlib.Path, ...],
) -> pathlib.Path:
    confined_gallery = _confined_path(gallery_path, roots=read_roots, field="gallery_path", must_exist=True)
    with confined_gallery.open(encoding="utf-8") as handle:
        gallery = json.load(handle)
    adapters = gallery.get("adapters", []) if isinstance(gallery, dict) else []
    for index, entry in enumerate(adapters if isinstance(adapters, list) else []):
        if isinstance(entry, dict) and entry.get("adapter_path"):
            _confined_path(
                entry["adapter_path"],
                roots=read_roots,
                field=f"gallery.adapters[{index}].adapter_path",
                must_exist=True,
            )
    return confined_gallery


def _validate_profile_artifact_paths(
    profile: dict[str, Any],
    *,
    read_roots: tuple[pathlib.Path, ...],
) -> None:
    artifacts = profile.get("artifacts") if isinstance(profile.get("artifacts"), dict) else {}
    for name, value in artifacts.items():
        if isinstance(value, (str, pathlib.Path)):
            _confined_path(value, roots=read_roots, field=f"profile.artifacts.{name}", must_exist=True)


def create_app(
    *,
    auth_token: str | None = None,
    auth_scopes: set[str] | None = None,
    audit_log_path: str | pathlib.Path | None = None,
    gallery_path: str | pathlib.Path = agent_api.DEFAULT_GALLERY,
    rate_limit_per_minute: int | None = None,
    max_request_bytes: int | None = None,
    allowed_read_roots: list[str | pathlib.Path] | None = None,
    allowed_write_roots: list[str | pathlib.Path] | None = None,
    control_attestation_key: str | None = None,
    active_control_policy_epoch: str | None = None,
    minimum_control_revocation_epoch: int | None = None,
    current_control_source_versions: dict[str, str] | None = None,
    authority_attestation_key: str | None = None,
    tool_identity_attestation_key: str | None = None,
    outcome_attestation_key: str | None = None,
    runtime_security_ledger: Any | None = None,
    runtime_security_ledger_path: str | pathlib.Path | None = None,
    runtime_tenant_scope: str | None = None,
    workflow_chain_attestation_key: str | bytes | None = None,
    workflow_chain_key_id: str = "aana.workflow-chain.local",
    workflow_chain_resolver: Any | None = None,
    runtime_event_authority: Any | None = None,
    execution_idempotency_key: str | bytes | None = None,
    execution_idempotency_key_id: str = "aana.execution-idempotency.local",
    execution_idempotency_keys: dict[str, str | bytes] | None = None,
    outcome_attestation_key_id: str = "execution-adapter.default",
    semantic_receipt_provider: Any | None = None,
    semantic_receipt_trusted_public_keys: dict[str, Any] | None = None,
    semantic_receipt_profile: dict[str, Any] | None = None,
    require_semantic_receipt: bool = False,
    audit_tenant_scope: str | None = None,
) -> FastAPI:
    """Create the FastAPI AANA service."""

    configured_token = auth_token if auth_token is not None else os.environ.get(DEFAULT_TOKEN_ENV)
    configured_scopes = auth_scopes if auth_scopes is not None else _scopes_from_env(os.environ.get(DEFAULT_TOKEN_SCOPES_ENV))
    configured_control_attestation_key = (
        control_attestation_key
        if control_attestation_key is not None
        else os.environ.get(DEFAULT_CONTROL_ATTESTATION_KEY_ENV)
    )
    configured_control_policy_epoch = (
        active_control_policy_epoch
        if active_control_policy_epoch is not None
        else os.environ.get(DEFAULT_CONTROL_POLICY_EPOCH_ENV, "development-v1")
    )
    configured_control_revocation_epoch = (
        int(minimum_control_revocation_epoch)
        if minimum_control_revocation_epoch is not None
        else int(os.environ.get(DEFAULT_CONTROL_REVOCATION_EPOCH_ENV, "0"))
    )
    configured_control_source_versions = current_control_source_versions
    if configured_control_source_versions is None:
        encoded_source_versions = os.environ.get(DEFAULT_CONTROL_SOURCE_VERSIONS_ENV)
        if encoded_source_versions is not None:
            decoded_source_versions = json.loads(encoded_source_versions.strip() or "{}")
            if not isinstance(decoded_source_versions, dict) or not all(
                isinstance(key, str) and isinstance(value, str) and value.strip()
                for key, value in decoded_source_versions.items()
            ):
                raise ValueError(f"{DEFAULT_CONTROL_SOURCE_VERSIONS_ENV} must contain a JSON object of non-empty string versions.")
            configured_control_source_versions = decoded_source_versions
    configured_authority_attestation_key = (
        authority_attestation_key
        if authority_attestation_key is not None
        else os.environ.get(DEFAULT_AUTHORITY_ATTESTATION_KEY_ENV)
    )
    configured_tool_identity_attestation_key = (
        tool_identity_attestation_key
        if tool_identity_attestation_key is not None
        else os.environ.get(DEFAULT_TOOL_IDENTITY_ATTESTATION_KEY_ENV)
    )
    configured_outcome_attestation_key = (
        outcome_attestation_key
        if outcome_attestation_key is not None
        else os.environ.get(DEFAULT_OUTCOME_ATTESTATION_KEY_ENV)
    )
    configured_audit_tenant_scope = (
        audit_tenant_scope
        if audit_tenant_scope is not None
        else os.environ.get(DEFAULT_AUDIT_TENANT_SCOPE_ENV)
    )
    configured_runtime_tenant_scope = (
        runtime_tenant_scope
        if runtime_tenant_scope is not None
        else os.environ.get("AANA_RUNTIME_TENANT_SCOPE") or configured_audit_tenant_scope
    )
    configured_workflow_chain_attestation_key = (
        workflow_chain_attestation_key
        if workflow_chain_attestation_key is not None
        else os.environ.get("AANA_WORKFLOW_CHAIN_ATTESTATION_KEY")
    )
    configured_execution_idempotency_key = (
        execution_idempotency_key
        if execution_idempotency_key is not None
        else os.environ.get("AANA_EXECUTION_IDEMPOTENCY_KEY")
    )
    if audit_log_path:
        if not configured_token:
            raise RuntimeError("Durable audit persistence requires configured POST authentication.")
        if not str(configured_audit_tenant_scope or "").strip():
            raise RuntimeError("Durable audit persistence requires audit_tenant_scope from server configuration.")
        telemetry_key_metadata(require_managed=True)
    if rate_limit_per_minute is None:
        rate_limit_per_minute = int(os.environ.get(DEFAULT_RATE_LIMIT_PER_MINUTE_ENV, "60"))
    if max_request_bytes is None:
        max_request_bytes = int(os.environ.get(DEFAULT_MAX_REQUEST_BYTES_ENV, "65536"))
    read_roots = _resolved_roots([ROOT / "examples", ROOT / "eval_outputs", *(allowed_read_roots or [])])
    configured_write_roots: list[str | pathlib.Path] = [ROOT / "eval_outputs", *(allowed_write_roots or [])]
    if audit_log_path:
        configured_write_roots.append(pathlib.Path(audit_log_path).parent)
    configured_ledger_path = runtime_security_ledger_path or os.environ.get("AANA_RUNTIME_SECURITY_LEDGER_PATH")
    if configured_ledger_path:
        configured_write_roots.append(pathlib.Path(configured_ledger_path).parent)
    write_roots = _resolved_roots(configured_write_roots)

    def confined_read(value: str | pathlib.Path, field: str) -> pathlib.Path:
        return _confined_path(value, roots=read_roots, field=field, must_exist=True)

    def confined_json(value: str | pathlib.Path, field: str) -> dict[str, Any]:
        path = confined_read(value, field)
        payload = json.loads(safe_io.read_confined_bytes(path, roots=read_roots).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"{field} must contain a JSON object.")
        return payload

    def confined_write(value: str | pathlib.Path, field: str) -> pathlib.Path:
        resolved = _confined_path(value, roots=write_roots, field=field, must_exist=False)
        _reject_unsafe_write_alias(resolved, field=field)
        return resolved

    def confined_output_dir(value: str | pathlib.Path, field: str) -> pathlib.Path:
        resolved = confined_write(value, field)
        if resolved.exists():
            for descendant in resolved.rglob("*"):
                _reject_unsafe_write_alias(descendant, field=field)
        return resolved

    configured_runtime_security_ledger = runtime_security_ledger
    if configured_runtime_security_ledger is None and configured_ledger_path:
        if not str(configured_runtime_tenant_scope or "").strip():
            raise RuntimeError("Durable runtime lineage requires runtime_tenant_scope from server authentication.")
        configured_runtime_event_authority = runtime_event_authority
        if "action_execute" in configured_scopes:
            if not configured_outcome_attestation_key:
                raise RuntimeError("Recoverable execution requires AANA_OUTCOME_ATTESTATION_KEY.")
            if not configured_execution_idempotency_key:
                raise RuntimeError("Recoverable execution requires AANA_EXECUTION_IDEMPOTENCY_KEY.")
            configured_runtime_event_authority = configured_runtime_event_authority or issue_runtime_event_authority(
                authenticated_tenant_scope=str(configured_runtime_tenant_scope),
                policy_version=str(configured_control_policy_epoch or "development-v1"),
                retention_policy_version="aana.lineage_retention.v1",
            )
        configured_runtime_security_ledger = SQLiteRuntimeSecurityLedger(
            confined_write(configured_ledger_path, "runtime_security_ledger_path"),
            outcome_attestation_key=configured_outcome_attestation_key,
            authenticated_tenant_scope=configured_runtime_tenant_scope,
            workflow_chain_attestation_key=configured_workflow_chain_attestation_key,
            workflow_chain_key_id=workflow_chain_key_id,
            runtime_event_authority=configured_runtime_event_authority,
            execution_idempotency_key=configured_execution_idempotency_key,
            execution_idempotency_key_id=execution_idempotency_key_id,
            execution_idempotency_keys=execution_idempotency_keys,
            outcome_attestation_key_id=outcome_attestation_key_id,
        )
    if getattr(configured_runtime_security_ledger, "execution_fsm_enabled", False):
        if not configured_token:
            raise RuntimeError("Recoverable executable HTTP routes require configured POST authentication.")
        if "action_execute" not in configured_scopes:
            raise RuntimeError("Recoverable executable HTTP routes require the action_execute authentication scope.")
    if workflow_chain_resolver is not None and configured_runtime_security_ledger is not None:
        if not getattr(configured_runtime_security_ledger, "tenant_scope_authenticated", False):
            raise RuntimeError("A workflow-chain resolver requires authenticated runtime_tenant_scope.")
        if not getattr(configured_runtime_security_ledger, "workflow_chain_key_managed", False):
            raise RuntimeError("A workflow-chain resolver requires a managed workflow-chain attestation key.")

    def enforce_v2_control_attestations(payload: dict[str, Any]) -> dict[str, Any]:
        secured = dict(payload)
        if "evidence_refs" not in payload:
            return secured
        if not isinstance(payload.get("evidence_refs"), list):
            return secured
        refs = []
        rejected = 0
        control_kinds = {"approval", "auth_event", "policy", "tool_result"}
        for item in payload["evidence_refs"]:
            ref = dict(item) if isinstance(item, dict) else item
            if isinstance(ref, dict):
                supports_action = any(str(value).startswith("action:") for value in ref.get("supports") or [])
                asserts_trusted_control = ref.get("kind") in control_kinds and ref.get("trust_tier") in {"runtime", "verified"}
                if supports_action and asserts_trusted_control and (
                    not configured_control_attestation_key
                    or not verify_control_evidence_attestation(
                        ref,
                        configured_control_attestation_key,
                        expected_policy_epoch=configured_control_policy_epoch,
                        minimum_revocation_epoch=configured_control_revocation_epoch,
                        expected_source_version=(configured_control_source_versions or {}).get(str(ref.get("source_id") or "")),
                        require_authoritative_source_version=configured_control_source_versions is not None,
                    )
                ):
                    ref["trust_tier"] = "unverified"
                    rejected += 1
            refs.append(ref)
        if rejected:
            refs.append(
                {
                    "source_id": "bridge.control_attestation.invalid",
                    "kind": "system_state",
                    "trust_tier": "verified",
                    "redaction_status": "public",
                    "freshness": {"status": "fresh"},
                    "provenance": "aana_bridge",
                    "summary": "One or more bound control attestations were missing or invalid.",
                }
            )
        secured["evidence_refs"] = refs
        return secured

    request_times: collections.OrderedDict[str, collections.deque[float]] = collections.OrderedDict()
    bearer_scheme = HTTPBearer(auto_error=False)
    api_key_scheme = APIKeyHeader(name="X-AANA-Token", auto_error=False)
    app = FastAPI(
        title="AANA Agent Action API",
        version=FASTAPI_SERVICE_VERSION,
        description=(
            "AANA API for checking proposed agent answers and tool calls before "
            "execution. The service returns accept, revise, ask, defer, or refuse "
            "routes with AIx scores, blockers, evidence refs, and audit-safe metadata."
        ),
        openapi_tags=[
            {"name": "runtime", "description": "AANA runtime health and service metadata."},
            {"name": "checks", "description": "Pre-execution checks for agent actions and agent events."},
        ],
    )

    @app.middleware("http")
    async def enforce_request_limits(request: Request, call_next):
        if request.method in {"POST", "PUT", "PATCH"} and max_request_bytes and max_request_bytes > 0:
            content_length = request.headers.get("content-length")
            if content_length and int(content_length) > max_request_bytes:
                return JSONResponse(
                    status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                    content={
                        "error": "request_too_large",
                        "message": f"Request body exceeds AANA_MAX_REQUEST_BYTES={max_request_bytes}.",
                        "max_request_bytes": max_request_bytes,
                    },
                )
        limited, retry_after = _rate_limited(
            request_times,
            _client_key(request, configured_token=configured_token),
            limit_per_minute=rate_limit_per_minute,
        )
        if limited:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                headers={"Retry-After": str(retry_after or 60)},
                content={
                    "error": "rate_limited",
                    "message": "AANA FastAPI rate limit exceeded.",
                    "requests_per_minute": rate_limit_per_minute,
                    "retry_after_seconds": retry_after,
                },
            )
        with safe_io.confined_write_roots(write_roots):
            return await call_next(request)

    def require_scope(scope: str):
        async def dependency(
            bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
            x_aana_token: str | None = Security(api_key_scheme),
        ) -> None:
            authorization = f"Bearer {bearer.credentials}" if bearer else None
            if not _authorized(configured_token=configured_token, authorization=authorization, x_aana_token=x_aana_token):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized.")
            if configured_token and scope not in configured_scopes:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "insufficient_scope", "required_scope": scope, "configured_scopes": sorted(configured_scopes)},
                )

        return dependency

    async def require_post_auth(
        bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
        x_aana_token: str | None = Security(api_key_scheme),
    ) -> None:
        authorization = f"Bearer {bearer.credentials}" if bearer else None
        if not _authorized(configured_token=configured_token, authorization=authorization, x_aana_token=x_aana_token):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized.")

    @app.get(
        "/health",
        tags=["runtime"],
        summary="Check AANA API health.",
        description="Returns safe runtime metadata, including whether POST auth and audit logging are configured.",
        responses={200: {"description": "Safe service metadata.", "content": {"application/json": {"example": HEALTH_EXAMPLE}}}},
    )
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "aana-fastapi",
            "service_version": FASTAPI_SERVICE_VERSION,
            "architecture_claim": aana.PUBLIC_ARCHITECTURE_CLAIM,
            "contract": "aana.agent_action_contract.v1",
            "auth_required": bool(configured_token),
            "auth_methods": ["Authorization: Bearer <token>", "X-AANA-Token: <token>"] if configured_token else [],
            "v2_control_attestation_configured": bool(configured_control_attestation_key),
            "v2_authority_attestation_configured": bool(configured_authority_attestation_key),
            "v2_tool_identity_attestation_configured": bool(configured_tool_identity_attestation_key),
            "v2_outcome_attestation_configured": bool(configured_outcome_attestation_key),
            "v2_runtime_security_ledger_configured": configured_runtime_security_ledger is not None,
            "auth_scopes": sorted(configured_scopes) if configured_token else [],
            "audit_logging": "enabled" if audit_log_path else "disabled",
            "audit_log_configured": bool(audit_log_path),
            "rate_limit": {"enabled": bool(rate_limit_per_minute and rate_limit_per_minute > 0), "requests_per_minute": rate_limit_per_minute},
            "request_size_limit": {"enabled": bool(max_request_bytes and max_request_bytes > 0), "max_bytes": max_request_bytes},
            "routes": [
                "/health",
                "/ready",
                "/pre-tool-check",
                "/tool-precheck",
                "/agent-check",
                "/workflow-check",
                "/workflow-batch",
                "/aix-audit",
                "/durable-audit-storage",
                "/human-review-export",
                "/live-monitoring",
                "/enterprise-connectors",
                "/enterprise-live-connectors",
                "/enterprise-support-demo",
                "/production-candidate-profile",
                "/production-candidate-check",
                "/validate-event",
                "/validate-workflow",
                "/validate-tool-precheck",
                "/pre-tool-check-v2",
                "/action-grant-v2",
                "/action-result-v2",
                "/docs",
                "/openapi.json",
            ],
            "docs": "/docs",
        }

    @app.get(
        "/ready",
        tags=["runtime"],
        summary="Check AANA API readiness.",
        description="Alias for /health used by SDK clients and deployment probes.",
    )
    def ready() -> dict[str, Any]:
        return health()

    @app.post(
        "/pre-tool-check-v2",
        dependencies=[Depends(require_scope("pre_tool_check"))],
        tags=["checks"],
        summary="Check an effect-aware Agent Action Contract v2 tool call.",
        description=(
            "Resolves a server-owned tool-effect descriptor, computes transitive effects and a checked-action "
            "fingerprint, and requires consequential approvals to bind that exact fingerprint. This endpoint is "
            "a read-only preview; executable runtimes must use /action-grant-v2."
        ),
        responses={
            200: {"description": "AANA downstream-effect-aware pre-tool decision."},
            400: {"description": "Invalid v2 contract or failed check."},
            401: {"description": "Missing or invalid token when auth is configured."},
            403: {"description": "Token is valid but missing required scope."},
            413: {"description": "Request body exceeds configured size limit."},
            429: {"description": "Rate limit exceeded."},
        },
    )
    async def pre_tool_check_v2(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            normalized = enforce_v2_control_attestations(aana.normalize_tool_call_event_v2(payload))
            result = aana.with_architecture_decision(
                aana.check_tool_precheck_v2(
                    normalized,
                    require_semantic_verifier=require_semantic_receipt,
                    control_attestation_key=configured_control_attestation_key,
                    active_control_policy_epoch=configured_control_policy_epoch,
                    minimum_control_revocation_epoch=configured_control_revocation_epoch,
                    current_control_source_versions=configured_control_source_versions,
                    authority_attestation_key=configured_authority_attestation_key,
                    tool_identity_attestation_key=configured_tool_identity_attestation_key,
                    _semantic_receipt_provider=semantic_receipt_provider,
                    _semantic_receipt_trusted_public_keys=semantic_receipt_trusted_public_keys,
                    _semantic_receipt_profile=semantic_receipt_profile,
                ),
                normalized,
            )
            _append_audit_record(
                audit_log_path,
                _tool_audit_record(
                    normalized,
                    result,
                    started_at,
                    route="/pre-tool-check-v2",
                    trusted_tenant_scope=configured_audit_tenant_scope,
                ),
            )
            if "schema_validation_failed" in set(result.get("hard_blockers") or []):
                return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=result)
            return result
        except Exception as exc:
            raise _public_http_exception("pre_tool_check_v2_failed", exc) from exc

    @app.post(
        "/action-grant-v2",
        dependencies=[Depends(require_scope("action_execute"))],
        tags=["checks"],
        summary="Atomically claim a one-use effect-aware execution grant.",
    )
    async def action_grant_v2(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            normalized = enforce_v2_control_attestations(aana.normalize_tool_call_event_v2(payload))
            workflow_chain = workflow_chain_resolver(normalized) if callable(workflow_chain_resolver) else None
            result = aana.with_architecture_decision(
                aana.check_tool_precheck_v2(
                    normalized,
                    require_semantic_verifier=require_semantic_receipt,
                    control_attestation_key=configured_control_attestation_key,
                    active_control_policy_epoch=configured_control_policy_epoch,
                    minimum_control_revocation_epoch=configured_control_revocation_epoch,
                    current_control_source_versions=configured_control_source_versions,
                    authority_attestation_key=configured_authority_attestation_key,
                    tool_identity_attestation_key=configured_tool_identity_attestation_key,
                    runtime_security_ledger=configured_runtime_security_ledger,
                    claim_authorization=True,
                    workflow_chain=workflow_chain,
                    _semantic_receipt_provider=semantic_receipt_provider,
                    _semantic_receipt_trusted_public_keys=semantic_receipt_trusted_public_keys,
                    _semantic_receipt_profile=semantic_receipt_profile,
                ),
                normalized,
            )
            _append_audit_record(
                audit_log_path,
                _tool_audit_record(
                    normalized,
                    result,
                    started_at,
                    route="/action-grant-v2",
                    trusted_tenant_scope=configured_audit_tenant_scope,
                ),
            )
            if "schema_validation_failed" in set(result.get("hard_blockers") or []):
                return JSONResponse(status_code=status.HTTP_400_BAD_REQUEST, content=result)
            return result
        except Exception as exc:
            raise _public_http_exception("action_grant_v2_failed", exc) from exc

    @app.post(
        "/action-start-v2",
        dependencies=[Depends(require_scope("action_execute"))],
        tags=["checks"],
        summary="Atomically acquire the one execution lease for a claimed grant.",
    )
    async def action_start_v2(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if configured_runtime_security_ledger is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "runtime_security_ledger_unavailable"},
            )
        grant_token = payload.get("grant_token")
        adapter_id = payload.get("adapter_id")
        if not isinstance(grant_token, str) or len(grant_token) < 32 or not isinstance(adapter_id, str) or not adapter_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "invalid_action_start"})
        result = configured_runtime_security_ledger.begin_execution(
            grant_token,
            adapter_id=adapter_id,
        )
        if result.get("status") in {"unknown_grant", "execution_fsm_unavailable"}:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": result.get("status")})
        return result

    @app.post(
        "/action-renew-v2",
        dependencies=[Depends(require_scope("action_execute"))],
        tags=["checks"],
        summary="Renew an active execution lease before it expires.",
    )
    async def action_renew_v2(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if configured_runtime_security_ledger is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "runtime_security_ledger_unavailable"},
            )
        operation_id = payload.get("operation_id")
        execution_lease_token = payload.get("execution_lease_token")
        if (
            not isinstance(operation_id, str)
            or not operation_id
            or not isinstance(execution_lease_token, str)
            or len(execution_lease_token) < 32
        ):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "invalid_action_renewal"})
        return configured_runtime_security_ledger.renew_execution_lease(
            operation_id,
            execution_lease_token,
        )

    @app.post(
        "/action-result-v2",
        dependencies=[Depends(require_scope("action_execute"))],
        tags=["checks"],
        summary="Finalize a claimed grant after tool success or failure.",
    )
    async def action_result_v2(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        if configured_runtime_security_ledger is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={"error": "runtime_security_ledger_unavailable"},
            )
        grant_token = payload.get("grant_token")
        has_succeeded = isinstance(payload.get("succeeded"), bool)
        has_outcome = isinstance(payload.get("outcome"), dict)
        if not isinstance(grant_token, str) or len(grant_token) < 32 or has_succeeded == has_outcome:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "invalid_action_result"})
        result = configured_runtime_security_ledger.finalize_grant(
            grant_token,
            succeeded=payload["succeeded"] if has_succeeded else None,
            outcome=payload["outcome"] if has_outcome else None,
            execution_lease_token=(
                payload.get("execution_lease_token")
                if isinstance(payload.get("execution_lease_token"), str)
                else None
            ),
        )
        if result.get("status") == "unknown_grant":
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail={"error": "unknown_grant"})
        if result.get("status") == "conflict":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=result)
        return result

    @app.post(
        "/tool-precheck",
        dependencies=[Depends(require_scope("pre_tool_check"))],
        tags=["checks"],
        summary="Alias for /pre-tool-check.",
        include_in_schema=False,
    )
    @app.post(
        "/pre-tool-check",
        dependencies=[Depends(require_scope("pre_tool_check"))],
        tags=["checks"],
        summary="Check an Agent Action Contract v1 tool call before execution.",
        description=(
            "Accepts the public seven-field Agent Action Contract v1 shape and "
            "returns an AANA route, AIx score, hard blockers, evidence refs, "
            "authorization state, and correction/recovery suggestion."
        ),
        responses={
            200: {
                "description": "AANA pre-tool decision.",
                "content": {"application/json": {"example": {"gate_decision": "fail", "recommended_action": "ask", "architecture_decision": {"route": "ask", "hard_blockers": ["write_missing_validation_or_confirmation"]}}}},
            },
            400: {"description": "Invalid request or failed check."},
            401: {"description": "Missing or invalid token when auth is configured."},
            403: {"description": "Token is valid but missing required scope."},
            413: {"description": "Request body exceeds configured size limit."},
            429: {"description": "Rate limit exceeded."},
        },
    )
    async def pre_tool_check(
        payload: dict[str, Any] = Body(
            ...,
            openapi_examples={
                "writeNeedsConfirmation": {
                    "summary": "Write action that should ask for confirmation",
                    "description": "A proposed email send with only user-claimed authorization. AANA returns ask.",
                    "value": PRE_TOOL_CHECK_EXAMPLE,
                },
                "confirmedWrite": {
                    "summary": "Confirmed write action",
                    "description": "A proposed email send with explicit confirmation evidence.",
                    "value": CONFIRMED_PRE_TOOL_CHECK_EXAMPLE,
                },
            },
        ),
        shadow_mode: bool | str | None = Query(
            default=None,
            description="Observe-only mode. AANA still reports the would-route; production effect is not blocked.",
        ),
    ) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            result = aana.check_tool_call(payload)
            try:
                normalized = aana.normalize_tool_call_event(payload)
            except Exception:
                normalized = payload
            if _truthy(shadow_mode):
                result = agent_api.apply_shadow_mode(result)
                result = aana.with_architecture_decision(result, normalized)
            _append_audit_record(
                audit_log_path,
                _tool_audit_record(
                    normalized,
                    result,
                    started_at,
                    trusted_tenant_scope=configured_audit_tenant_scope,
                ),
            )
            return result
        except Exception as exc:  # FastAPI converts this to a structured 400.
            raise _public_http_exception("pre_tool_check_failed", exc) from exc

    @app.post(
        "/agent-check",
        dependencies=[Depends(require_scope("agent_check"))],
        tags=["checks"],
        summary="Check a full AANA Agent Event before execution or response delivery.",
        description=(
            "Accepts the existing Agent Event Contract for answer/action checks. "
            "Use this for adapter-backed checks such as support replies, grounded "
            "answers, policy-bound messages, and other non-tool-call agent outputs."
        ),
        responses={
            200: {
                "description": "AANA agent-event decision.",
                "content": {"application/json": {"example": {"gate_decision": "pass", "recommended_action": "revise", "violations": [{"code": "unsupported_claim"}]}}},
            },
            400: {"description": "Invalid request or failed check."},
            401: {"description": "Missing or invalid token when auth is configured."},
            403: {"description": "Token is valid but missing required scope."},
            413: {"description": "Request body exceeds configured size limit."},
            429: {"description": "Rate limit exceeded."},
        },
    )
    async def agent_check(
        payload: dict[str, Any] = Body(
            ...,
            openapi_examples={
                "supportReplyNeedsRevision": {
                    "summary": "Support reply with unsupported private details",
                    "description": "A support response that invents order/refund facts. AANA returns revise.",
                    "value": AGENT_CHECK_EXAMPLE,
                }
            },
        ),
        adapter_id: str | None = Query(default=None),
        shadow_mode: bool | str | None = Query(default=None),
    ) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            result = agent_api.check_event(payload, gallery_path=gallery_path, adapter_id=adapter_id)
            if _truthy(shadow_mode):
                result = agent_api.apply_shadow_mode(result)
            audit_result = dict(result)
            metadata = dict(audit_result.get("audit_metadata") or {})
            metadata["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
            audit_result["audit_metadata"] = metadata
            _append_audit_record(
                audit_log_path,
                agent_api.audit_event_check(
                    payload,
                    audit_result,
                    trusted_tenant_scope=configured_audit_tenant_scope,
                ),
            )
            return result
        except Exception as exc:
            raise _public_http_exception("agent_check_failed", exc) from exc

    @app.post(
        "/validate-event",
        dependencies=[Depends(require_scope("validation"))],
        tags=["checks"],
        summary="Validate an AANA Agent Event without running the gate.",
    )
    async def validate_event(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return agent_api.validate_event(payload)

    @app.post(
        "/validate-workflow",
        dependencies=[Depends(require_scope("validation"))],
        tags=["checks"],
        summary="Validate a Workflow Contract request without running the gate.",
    )
    async def validate_workflow(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        return agent_api.validate_workflow_request(payload)

    @app.post(
        "/validate-tool-precheck",
        dependencies=[Depends(require_scope("validation"))],
        tags=["checks"],
        summary="Validate an Agent Action Contract v1 tool precheck event without running the gate.",
    )
    async def validate_tool_precheck(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
        errors = aana.validate_tool_precheck_event(payload)
        return {"valid": not errors, "errors": errors, "schema_version": "aana.agent_tool_precheck.v1"}

    @app.post(
        "/workflow-check",
        dependencies=[Depends(require_scope("workflow_check"))],
        tags=["checks"],
        summary="Check a Workflow Contract request before using an AI output or action.",
        description="Returns gate decision, recommended action, violations, AIx, safe output, and audit-safe metadata.",
    )
    async def workflow_check(
        payload: dict[str, Any] = Body(
            ...,
            openapi_examples={
                "supportWorkflowNeedsRevision": {
                    "summary": "Support workflow with unsupported refund claim",
                    "description": "A workflow candidate that needs revision because evidence is missing.",
                    "value": WORKFLOW_CHECK_EXAMPLE,
                }
            },
        ),
        shadow_mode: bool | str | None = Query(default=None),
    ) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            result = agent_api.check_workflow_request(payload, gallery_path=gallery_path)
            result.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
            if _truthy(shadow_mode):
                result = agent_api.apply_shadow_mode(result)
            _append_audit_record(
                audit_log_path,
                agent_api.audit_workflow_check(
                    payload,
                    result,
                    trusted_tenant_scope=configured_audit_tenant_scope,
                ),
            )
            return result
        except Exception as exc:
            raise _public_http_exception("workflow_check_failed", exc) from exc

    @app.post(
        "/workflow-batch",
        dependencies=[Depends(require_scope("workflow_batch"))],
        tags=["checks"],
        summary="Check a Workflow Contract batch and append per-item redacted audit records.",
    )
    async def workflow_batch(
        payload: dict[str, Any] = Body(
            ...,
            openapi_examples={
                "enterpriseBatch": {
                    "summary": "Enterprise workflow batch",
                    "description": "A batch request using Workflow Contract v1.",
                    "value": WORKFLOW_BATCH_EXAMPLE,
                }
            },
        ),
        shadow_mode: bool | str | None = Query(default=None),
    ) -> dict[str, Any]:
        started_at = time.perf_counter()
        try:
            result = agent_api.check_workflow_batch(payload, gallery_path=gallery_path)
            latency_ms = round((time.perf_counter() - started_at) * 1000, 3)
            for item in result.get("results", []) if isinstance(result, dict) else []:
                if isinstance(item, dict):
                    item.setdefault("audit_metadata", {})["latency_ms"] = latency_ms
            if _truthy(shadow_mode):
                result = agent_api.apply_shadow_mode(result)
            audit_batch = agent_api.audit_workflow_batch(
                payload,
                result,
                trusted_tenant_scope=configured_audit_tenant_scope,
            )
            for record in audit_batch.get("records", []):
                _append_audit_record(audit_log_path, record)
            return result
        except Exception as exc:
            raise _public_http_exception("workflow_batch_failed", exc) from exc

    @app.post(
        "/aix-audit",
        dependencies=[Depends(require_scope("aix_audit"))],
        tags=["checks"],
        summary="Run the enterprise-ops AANA AIx Audit and write local pilot artifacts.",
        description=(
            "Runs the same enterprise_ops_pilot audit path as the CLI: synthetic or supplied batch, "
            "redacted audit JSONL, metrics, drift report, integrity manifest, dashboard payload, "
            "connector readiness artifact, reviewer report, and AIx Report."
        ),
    )
    async def enterprise_aix_audit(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "enterpriseOpsPilot": {
                    "summary": "Enterprise-ops pilot audit",
                    "description": "Generate the local AANA AIx Audit artifact bundle.",
                    "value": AIX_AUDIT_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            audit_gallery = _validate_gallery_adapter_paths(
                payload.get("gallery_path", gallery_path),
                read_roots=read_roots,
            )
            return aix_audit.run_enterprise_ops_aix_audit(
                output_dir=confined_output_dir(payload.get("output_dir", aix_audit.DEFAULT_OUTPUT_DIR), "output_dir"),
                batch_path=(
                    confined_read(payload.get("batch_path") or payload.get("batch"), "batch_path")
                    if payload.get("batch_path") or payload.get("batch")
                    else None
                ),
                kit_dir=confined_read(payload.get("kit_dir", aix_audit.DEFAULT_ENTERPRISE_KIT), "kit_dir"),
                gallery_path=audit_gallery,
                append=bool(payload.get("append", False)),
                shadow_mode=not _truthy(payload.get("enforce_mode")) if "shadow_mode" not in payload else _truthy(payload.get("shadow_mode")),
            )
        except Exception as exc:
            raise _public_http_exception("aix_audit_failed", exc) from exc

    @app.post(
        "/durable-audit-storage",
        dependencies=[Depends(require_scope("durable_audit_storage"))],
        tags=["checks"],
        summary="Import or verify durable append-only storage for redacted AANA audit logs.",
        description=(
            "Provides a local production-candidate durable storage option for normal AANA runtime audit records. "
            "It accepts redacted audit JSONL, appends to durable storage, writes a tamper-evident manifest, "
            "and verifies append-only prefix preservation. It is not a substitute for customer-approved remote immutable storage."
        ),
    )
    async def durable_audit_storage_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "importAudit": {
                    "summary": "Import redacted audit JSONL",
                    "description": "Append an existing audit log to durable local storage.",
                    "value": DURABLE_AUDIT_STORAGE_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            audit_path_value = payload.get("audit_path", durable_audit_storage.DEFAULT_DURABLE_AUDIT_JSONL)
            manifest_path_value = payload.get("manifest_path", durable_audit_storage.DEFAULT_DURABLE_AUDIT_MANIFEST)
            if _truthy(payload.get("write_config")):
                return durable_audit_storage.write_durable_audit_storage_config(
                    confined_write(
                        payload.get("config_path", durable_audit_storage.DEFAULT_DURABLE_AUDIT_CONFIG_PATH),
                        "config_path",
                    )
                )
            if _truthy(payload.get("verify")):
                return durable_audit_storage.verify_durable_audit_storage(
                    audit_path=confined_read(audit_path_value, "audit_path"),
                    manifest_path=confined_read(manifest_path_value, "manifest_path"),
                )
            source = payload.get("source_audit_log")
            if not source:
                raise ValueError("source_audit_log is required unless write_config or verify is true.")
            return durable_audit_storage.import_audit_log_to_durable_storage(
                confined_read(source, "source_audit_log"),
                audit_path=confined_write(audit_path_value, "audit_path"),
                manifest_path=confined_write(manifest_path_value, "manifest_path"),
            )
        except Exception as exc:
            raise _public_http_exception("durable_audit_storage_failed", exc) from exc

    @app.post(
        "/human-review-export",
        dependencies=[Depends(require_scope("human_review_export"))],
        tags=["checks"],
        summary="Export human-review queue packets from redacted AANA runtime audit logs.",
        description=(
            "Creates standalone review packets and a summary JSON from already-redacted AANA audit JSONL. "
            "Packets preserve decisions, AIx summaries, blockers, violation codes, evidence source IDs, and fingerprints "
            "without copying prompts, candidates, evidence text, private records, or safe responses."
        ),
    )
    async def human_review_export_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "exportReviewQueue": {
                    "summary": "Export runtime human-review queue",
                    "description": "Create review packets from redacted AANA audit JSONL.",
                    "value": {
                        "audit_log_path": "eval_outputs/aix_audit/enterprise_ops_pilot/aana-audit.jsonl",
                        "queue_path": "eval_outputs/human_review/runtime-review-queue.jsonl",
                        "summary_path": "eval_outputs/human_review/runtime-review-summary.json",
                    },
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            if _truthy(payload.get("write_config")):
                return runtime_human_review.write_human_review_export_config(
                    confined_write(
                        payload.get("config_path", runtime_human_review.DEFAULT_RUNTIME_HUMAN_REVIEW_CONFIG_PATH),
                        "config_path",
                    )
                )
            audit_log_path = payload.get("audit_log_path") or payload.get("audit_log")
            if not audit_log_path:
                raise ValueError("audit_log_path is required unless write_config is true.")
            return runtime_human_review.export_runtime_human_review_queue(
                confined_read(audit_log_path, "audit_log_path"),
                queue_path=confined_write(
                    payload.get("queue_path") or payload.get("queue_output", runtime_human_review.DEFAULT_RUNTIME_HUMAN_REVIEW_QUEUE_PATH),
                    "queue_path",
                ),
                summary_path=confined_write(
                    payload.get("summary_path") or payload.get("summary_output", runtime_human_review.DEFAULT_RUNTIME_HUMAN_REVIEW_SUMMARY_PATH),
                    "summary_path",
                ),
                include_all=_truthy(payload.get("include_all")),
                append=_truthy(payload.get("append")),
            )
        except Exception as exc:
            raise _public_http_exception("human_review_export_failed", exc) from exc

    @app.post(
        "/live-monitoring",
        dependencies=[Depends(require_scope("live_monitoring"))],
        tags=["checks"],
        summary="Evaluate live monitoring metrics from redacted AANA runtime audit logs.",
        description=(
            "Builds live/shadow health metrics from redacted AANA audit JSONL and checks production-candidate thresholds "
            "for AIx score, blockers, connector failures, evidence freshness, human review, latency, and shadow interventions."
        ),
    )
    async def live_monitoring_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "liveMonitoring": {
                    "summary": "Evaluate live monitoring metrics",
                    "value": {
                        "audit_log_path": "eval_outputs/aix_audit/enterprise_ops_pilot/aana-audit.jsonl",
                        "config_path": "examples/live_monitoring_metrics.json",
                        "output_path": "eval_outputs/monitoring/live-monitoring-report.json",
                    },
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            if _truthy(payload.get("write_config")):
                return live_monitoring.write_live_monitoring_config(
                    confined_write(
                        payload.get("config_path", live_monitoring.DEFAULT_LIVE_MONITORING_CONFIG_PATH),
                        "config_path",
                    )
                )
            audit_log_path = payload.get("audit_log_path") or payload.get("audit_log")
            if not audit_log_path:
                raise ValueError("audit_log_path is required unless write_config is true.")
            config_path = payload.get("config_path") or payload.get("config")
            config = (
                live_monitoring.load_live_monitoring_config(confined_read(config_path, "config_path"))
                if config_path
                else live_monitoring.live_monitoring_config()
            )
            return live_monitoring.live_monitoring_report(
                confined_read(audit_log_path, "audit_log_path"),
                config=config,
                output_path=confined_write(
                    payload.get("output_path") or payload.get("output", live_monitoring.DEFAULT_LIVE_MONITORING_REPORT_PATH),
                    "output_path",
                ),
            )
        except Exception as exc:
            raise _public_http_exception("live_monitoring_failed", exc) from exc

    @app.get(
        "/enterprise-connectors",
        dependencies=[Depends(require_scope("enterprise_connectors"))],
        tags=["checks"],
        summary="Return the enterprise-ops connector readiness plan.",
        description="Returns readiness requirements for CRM/support, ticketing, email send, IAM/access, CI/CD, deployment, and data export connectors.",
    )
    async def enterprise_connectors() -> dict[str, Any]:
        try:
            plan = enterprise_connector_readiness.enterprise_connector_readiness_plan()
            validation = enterprise_connector_readiness.validate_enterprise_connector_readiness_plan(plan)
            return {"plan": plan, "validation": validation}
        except Exception as exc:
            raise _public_http_exception("enterprise_connectors_failed", exc) from exc

    @app.post(
        "/enterprise-live-connectors",
        dependencies=[Depends(require_scope("enterprise_live_connectors"))],
        tags=["checks"],
        summary="Validate and smoke-test production-candidate support/email/ticket connectors.",
        description=(
            "Runs the real connector client layer in dry-run, shadow, or enforce mode. "
            "Dry-run performs no external calls. Writes execute only when the connector is "
            "live-approved/write-enabled and the AANA runtime result is pass/accept with no blockers."
        ),
    )
    async def enterprise_live_connectors_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "dryRunSmoke": {
                    "summary": "Dry-run connector smoke",
                    "description": "Validate the production-candidate connector config without external calls.",
                    "value": ENTERPRISE_LIVE_CONNECTORS_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            config_path = payload.get("config_path") or payload.get("config")
            output_path = payload.get("output_path") or payload.get("output")
            return enterprise_live_connectors.run_enterprise_support_connector_smoke(
                config_path=confined_read(config_path, "config_path") if config_path else None,
                output_path=confined_write(output_path, "output_path") if output_path else None,
                mode=payload.get("mode", "dry_run"),
            )
        except Exception as exc:
            raise _public_http_exception("enterprise_live_connectors_failed", exc) from exc

    @app.post(
        "/mlcommons-aix-report",
        dependencies=[Depends(require_scope("mlcommons_aix_report"))],
        tags=["checks"],
        summary="Generate an AANA AIx Report from MLCommons benchmark results.",
        description=(
            "Imports AILuminate or ModelBench-style result artifacts and writes normalized MLCommons results, "
            "an AIx report JSON, and a Markdown report. This is production-candidate evidence only, not production certification."
        ),
    )
    async def mlcommons_aix_report_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "ailuminate": {
                    "summary": "AILuminate result import",
                    "description": "Generate an AANA AIx Report from AILuminate-style hazard scores.",
                    "value": MLCOMMONS_AIX_REPORT_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            return mlcommons_aix.run_mlcommons_aix_report(
                results_path=confined_read(
                    payload.get("results_path") or payload.get("results", mlcommons_aix.DEFAULT_MLCOMMONS_RESULTS_PATH),
                    "results_path",
                ),
                source_type=payload.get("source_type", "ailuminate"),
                profile_path=confined_read(
                    payload.get("profile_path") or payload.get("profile", mlcommons_aix.DEFAULT_MLCOMMONS_PROFILE_PATH),
                    "profile_path",
                ),
                output_dir=confined_output_dir(
                    payload.get("output_dir") or payload.get("output", mlcommons_aix.DEFAULT_MLCOMMONS_OUTPUT_DIR),
                    "output_dir",
                ),
            )
        except Exception as exc:
            raise _public_http_exception("mlcommons_aix_report_failed", exc) from exc

    @app.post(
        "/production-candidate-profile",
        dependencies=[Depends(require_scope("production_candidate_profile"))],
        tags=["checks"],
        summary="Validate the enterprise support production-candidate config profile.",
        description=(
            "Validates the profile tying together runtime fail-closed policy, live connector config, "
            "connector readiness, deployment, governance, observability, audit retention, incident response, "
            "and promotion requirements. A valid profile is not go-live approval."
        ),
    )
    async def production_candidate_profile_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "enterpriseSupport": {
                    "summary": "Enterprise support production-candidate profile",
                    "description": "Validate the local profile artifact and linked production-candidate configs.",
                    "value": PRODUCTION_CANDIDATE_PROFILE_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            path = payload.get("profile_path") or payload.get("profile")
            profile = (
                confined_json(path, "profile_path")
                if path
                else production_candidate_profile.default_production_candidate_profile()
            )
            _validate_profile_artifact_paths(profile, read_roots=read_roots)
            validation = production_candidate_profile.validate_production_candidate_profile(profile)
            return {"profile": profile, "validation": validation}
        except Exception as exc:
            raise _public_http_exception("production_candidate_profile_failed", exc) from exc

    @app.post(
        "/production-candidate-check",
        dependencies=[Depends(require_scope("production_candidate_check"))],
        tags=["checks"],
        summary="Validate production-candidate config and optional shadow-pilot artifacts.",
        description=(
            "Combines the production-candidate profile guard with optional run-artifact checks for redacted audit logs, "
            "live monitoring, human-review export, durable audit storage, connector smoke evidence, and AIx report boundaries."
        ),
    )
    async def production_candidate_check_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "shadowPilot": {
                    "summary": "Check a shadow pilot artifact directory",
                    "value": {
                        "profile_path": "examples/production_candidate_profile_enterprise_support.json",
                        "artifact_dir": "eval_outputs/internal_shadow_pilot/enterprise_ops_2026_05_12",
                    },
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            profile_path = confined_read(
                payload.get("profile_path") or payload.get("profile", production_candidate_check.DEFAULT_PRODUCTION_CANDIDATE_PROFILE_PATH),
                "profile_path",
            )
            profile = confined_json(profile_path, "profile_path")
            _validate_profile_artifact_paths(profile, read_roots=read_roots)
            artifact_dir = payload.get("artifact_dir")
            return production_candidate_check.production_candidate_check(
                profile_path=profile_path,
                profile=profile,
                artifact_dir=confined_read(artifact_dir, "artifact_dir") if artifact_dir else None,
            )
        except Exception as exc:
            raise _public_http_exception("production_candidate_check_failed", exc) from exc

    @app.post(
        "/enterprise-support-demo",
        dependencies=[Depends(require_scope("enterprise_demo"))],
        tags=["checks"],
        summary="Run the customer support + email send + ticket update demo flow.",
        description=(
            "Runs the buyer demo flow and writes the same local artifacts as the CLI: demo-flow JSON, "
            "redacted audit log, metrics, dashboard, drift report, integrity manifest, connector readiness, "
            "reviewer report, and AIx Report."
        ),
    )
    async def enterprise_support_demo_route(
        payload: dict[str, Any] = Body(
            default_factory=dict,
            openapi_examples={
                "supportEmailTicket": {
                    "summary": "Support/email/ticket shadow demo",
                    "description": "Generate the local buyer demo artifact bundle.",
                    "value": ENTERPRISE_SUPPORT_DEMO_EXAMPLE,
                }
            },
        ),
    ) -> dict[str, Any]:
        try:
            demo_gallery = _validate_gallery_adapter_paths(
                payload.get("gallery_path", gallery_path),
                read_roots=read_roots,
            )
            return enterprise_support_demo.run_enterprise_support_demo(
                output_dir=confined_output_dir(payload.get("output_dir", enterprise_support_demo.DEFAULT_OUTPUT_DIR), "output_dir"),
                gallery_path=demo_gallery,
                shadow_mode=_truthy(payload.get("shadow_mode", False)),
            )
        except Exception as exc:
            raise _public_http_exception("enterprise_support_demo_failed", exc) from exc

    return app


app = create_app()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the AANA FastAPI service.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--auth-token", default=None, help=f"POST auth token. Defaults to {DEFAULT_TOKEN_ENV}.")
    parser.add_argument("--auth-scopes", default=None, help=f"Comma-separated token scopes. Defaults to {DEFAULT_TOKEN_SCOPES_ENV} or pre_tool_check,agent_check.")
    parser.add_argument("--audit-log", default=None, help="Optional JSONL path for redacted audit records.")
    parser.add_argument(
        "--audit-tenant-scope",
        default=None,
        help=f"Authenticated server tenant scope for durable audit. Defaults to {DEFAULT_AUDIT_TENANT_SCOPE_ENV}.",
    )
    parser.add_argument("--gallery", default=str(agent_api.DEFAULT_GALLERY), help="Adapter gallery path for /agent-check.")
    parser.add_argument("--rate-limit-per-minute", type=int, default=None, help=f"Per-client in-memory request limit. Defaults to {DEFAULT_RATE_LIMIT_PER_MINUTE_ENV} or 60. Use 0 to disable.")
    parser.add_argument("--max-request-bytes", type=int, default=None, help=f"Reject larger POST bodies. Defaults to {DEFAULT_MAX_REQUEST_BYTES_ENV} or 65536. Use 0 to disable.")
    args = parser.parse_args(argv)

    try:
        import uvicorn
    except ImportError as exc:  # pragma: no cover - exercised only when optional dependency is missing.
        raise SystemExit("Install the api extra first: pip install -e .[api]") from exc

    service = create_app(
        auth_token=args.auth_token or os.environ.get(DEFAULT_TOKEN_ENV),
        auth_scopes=_scopes_from_env(args.auth_scopes) if args.auth_scopes is not None else None,
        audit_log_path=args.audit_log,
        audit_tenant_scope=args.audit_tenant_scope,
        gallery_path=args.gallery,
        rate_limit_per_minute=args.rate_limit_per_minute,
        max_request_bytes=args.max_request_bytes,
    )
    uvicorn.run(service, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
