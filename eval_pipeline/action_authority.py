"""Trusted principal--tenant--resource--action bindings for AANA v2.

The caller may describe a principal and tenant, but only a bridge-side authority
resolver may attest that the exact tuple is authorized.  Reports and ledgers
consume only digests; raw identity and resource identifiers are never emitted.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any


AUTHORITY_BINDING_VERSION = "aana.action_authority_binding.v2"
TENANT_BOUND_SCOPE = "tenant_bound"
TRUSTED_TENANTLESS_SCOPE = "trusted_tenantless"
DEFAULT_AUTHORITY_BINDING_TTL_SECONDS = 300
MAX_AUTHORITY_BINDING_TTL_SECONDS = 900
MAX_AUTHORITY_CLOCK_SKEW_SECONDS = 30


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _digest_json(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def stable_evidence_set_digest(event: dict[str, Any]) -> str:
    """Commit to evidence content without circular action tokens or signatures."""

    if "evidence_refs" not in event:
        return _digest_json({"container": "missing"})
    raw_refs = event.get("evidence_refs")
    if not isinstance(raw_refs, list):
        return _digest_json(
            {
                "container": "null" if raw_refs is None else type(raw_refs).__name__,
                "malformed_value_digest": _digest_json(raw_refs),
            }
        )
    refs = []
    for ref in raw_refs:
        if not isinstance(ref, dict):
            refs.append(
                {
                    "malformed_type": type(ref).__name__,
                    "malformed_value_digest": _digest_json(ref),
                }
            )
            continue
        projection = {
            key: value
            for key, value in ref.items()
            if key not in {"control_attestation", "evidence_lease"}
        }
        supports = projection.get("supports")
        if isinstance(supports, list):
            projection["supports"] = sorted(
                str(item) for item in supports if not str(item).startswith("action:")
            )
        refs.append(projection)
    return _digest_json({"container": "list", "refs": refs})


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Authority-binding timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _identity_projection(event: dict[str, Any]) -> dict[str, Any]:
    return event.get("request_principal") if isinstance(event.get("request_principal"), dict) else {}


def _tenant_projection(event: dict[str, Any]) -> dict[str, Any]:
    context = event.get("action_context") if isinstance(event.get("action_context"), dict) else {}
    return {"tenant_id": context.get("tenant_id"), "context_id": context.get("context_id")}


def _has_authenticated_principal(event: dict[str, Any]) -> bool:
    principal = _identity_projection(event)
    return bool(principal) and all(
        isinstance(principal.get(field), str) and bool(principal.get(field))
        for field in ("principal_type", "principal_ref", "identity_provider")
    )


def _has_tenant_context(event: dict[str, Any]) -> bool:
    tenant = _tenant_projection(event)
    return all(isinstance(tenant.get(field), str) and bool(tenant.get(field)) for field in ("tenant_id", "context_id"))


def _resource_projection(event: dict[str, Any]) -> dict[str, Any]:
    """Return every caller-visible value that can select the governed resource."""

    return {
        "authorization_subject": event.get("authorization_subject") or {},
        "proposed_arguments": event.get("proposed_arguments") or {},
        "execution_target_binding": event.get("execution_target_binding") or {},
    }


def authority_action_digest(event: dict[str, Any], descriptor: dict[str, Any]) -> str:
    """Bind authorization to the exact action without recursively hashing itself."""

    effects = set(str(item) for item in descriptor.get("direct_effects") or [])
    effects.update(str(item) for item in descriptor.get("triggered_effects") or [])
    effects.update(str(item) for item in event.get("declared_effects") or [])
    projection = {
        "digest_version": "aana.authority_action.v2",
        "schema_version": event.get("schema_version"),
        "tool_name": event.get("tool_name"),
        "tool_definition_id": event.get("tool_definition_id"),
        "tool_category": event.get("tool_category"),
        "risk_domain": event.get("risk_domain"),
        "authorization_state": event.get("authorization_state"),
        "recommended_route": event.get("recommended_route"),
        "target_environment": descriptor.get("environment"),
        "descriptor_ids": descriptor.get("descriptor_ids") or [],
        "descriptor_digest": descriptor.get("descriptor_digest"),
        "registry_digest": descriptor.get("registry_digest"),
        "effects": sorted(effects),
        "request_principal": _identity_projection(event),
        "action_context": event.get("action_context") or {},
        "authorization_subject": event.get("authorization_subject") or {},
        "proposed_arguments": event.get("proposed_arguments") or {},
        "execution_target_binding": event.get("execution_target_binding") or {},
        "logical_operation_id": event.get("logical_operation_id"),
        "execution_contract": event.get("execution_contract") or {},
        "action_nonce": event.get("action_nonce") or event.get("request_id"),
        "evidence_set_digest": stable_evidence_set_digest(event),
    }
    return _digest_json(projection)


def authority_tuple_digests(event: dict[str, Any], descriptor: dict[str, Any]) -> dict[str, str]:
    return {
        "principal_digest": _digest_json(_identity_projection(event)),
        "tenant_digest": _digest_json(_tenant_projection(event)),
        "resource_digest": _digest_json(_resource_projection(event)),
        "action_digest": authority_action_digest(event, descriptor),
    }


def _signed_payload(binding: dict[str, Any]) -> dict[str, Any]:
    payload = dict(binding)
    attestation = payload.get("attestation")
    if isinstance(attestation, dict):
        payload["attestation"] = {key: value for key, value in attestation.items() if key != "signature"}
    return payload


def attest_action_authority_binding(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    key: str | bytes,
    *,
    key_id: str = "authority.default",
    authority_id: str = "authority-resolver",
    policy_version: str = "unknown",
    policy_digest: str,
    binding_id: str | None = None,
    now: str | datetime | None = None,
    ttl_seconds: int = DEFAULT_AUTHORITY_BINDING_TTL_SECONDS,
    trusted_tenantless_scope: bool = False,
) -> dict[str, Any]:
    """Return a short-lived binding created by a trusted authority resolver."""

    if not 1 <= int(ttl_seconds) <= MAX_AUTHORITY_BINDING_TTL_SECONDS:
        raise ValueError(f"ttl_seconds must be between 1 and {MAX_AUTHORITY_BINDING_TTL_SECONDS}.")
    if not isinstance(policy_digest, str) or len(policy_digest) != 64:
        raise ValueError("policy_digest must be a SHA-256 hex digest.")
    if trusted_tenantless_scope:
        if _has_tenant_context(event):
            raise ValueError("A tenant-bound action cannot be attested as tenantless.")
        scope_type = TRUSTED_TENANTLESS_SCOPE
    else:
        if not _has_authenticated_principal(event) or not _has_tenant_context(event):
            raise ValueError("Tenant-bound authority requires an authenticated principal and tenant context.")
        scope_type = TENANT_BOUND_SCOPE
    issued_at = _utc(now or datetime.now(timezone.utc))
    binding = {
        "binding_version": AUTHORITY_BINDING_VERSION,
        "binding_id": str(binding_id or uuid.uuid4()),
        "authority_id": str(authority_id),
        "policy_version": str(policy_version),
        "policy_digest": policy_digest,
        "scope_type": scope_type,
        **authority_tuple_digests(event, descriptor),
        "resolution_complete": True,
        "raw_identifiers_logged": False,
        "attestation": {
            "algorithm": "hmac-sha256",
            "key_id": str(key_id),
            "issued_at": _iso(issued_at),
            "expires_at": _iso(issued_at + timedelta(seconds=int(ttl_seconds))),
        },
    }
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    binding["attestation"]["signature"] = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(binding)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return binding


def verify_action_authority_binding(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    key: str | bytes,
    *,
    expected_key_id: str | None = None,
    now: str | datetime | None = None,
) -> bool:
    binding = event.get("authority_binding") if isinstance(event.get("authority_binding"), dict) else {}
    attestation = binding.get("attestation") if isinstance(binding.get("attestation"), dict) else {}
    if (
        binding.get("binding_version") != AUTHORITY_BINDING_VERSION
        or not isinstance(binding.get("binding_id"), str)
        or not isinstance(binding.get("authority_id"), str)
        or not isinstance(binding.get("policy_version"), str)
        or not isinstance(binding.get("policy_digest"), str)
        or binding.get("resolution_complete") is not True
        or binding.get("raw_identifiers_logged") is not False
        or attestation.get("algorithm") != "hmac-sha256"
        or not isinstance(attestation.get("key_id"), str)
        or not isinstance(attestation.get("issued_at"), str)
        or not isinstance(attestation.get("expires_at"), str)
        or not isinstance(attestation.get("signature"), str)
    ):
        return False
    scope_type = binding.get("scope_type", TENANT_BOUND_SCOPE)
    if scope_type == TENANT_BOUND_SCOPE:
        if not _has_authenticated_principal(event) or not _has_tenant_context(event):
            return False
    elif scope_type == TRUSTED_TENANTLESS_SCOPE:
        if _has_tenant_context(event):
            return False
    else:
        return False
    if expected_key_id is not None and attestation.get("key_id") != expected_key_id:
        return False
    if any(binding.get(name) != value for name, value in authority_tuple_digests(event, descriptor).items()):
        return False
    try:
        instant = _utc(now or datetime.now(timezone.utc))
        issued_at = _utc(attestation["issued_at"])
        expires_at = _utc(attestation["expires_at"])
    except (TypeError, ValueError):
        return False
    if issued_at > instant + timedelta(seconds=MAX_AUTHORITY_CLOCK_SKEW_SECONDS):
        return False
    if expires_at <= instant or expires_at <= issued_at:
        return False
    if expires_at - issued_at > timedelta(seconds=MAX_AUTHORITY_BINDING_TTL_SECONDS):
        return False
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    expected = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(binding)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(attestation["signature"]))


def authority_binding_report(
    event: dict[str, Any],
    descriptor: dict[str, Any],
    key: str | bytes | None,
    *,
    required: bool | None = None,
) -> dict[str, Any]:
    binding = event.get("authority_binding") if isinstance(event.get("authority_binding"), dict) else {}
    verified = bool(binding and key and verify_action_authority_binding(event, descriptor, key))
    scope_type = binding.get("scope_type", TENANT_BOUND_SCOPE) if binding else None
    return {
        "required": isinstance(event.get("action_context"), dict) if required is None else bool(required),
        "principal_present": _has_authenticated_principal(event),
        "tenant_present": _has_tenant_context(event),
        "present": bool(binding),
        "verified": verified,
        "scope_type": scope_type,
        "trusted_tenantless_scope": scope_type == TRUSTED_TENANTLESS_SCOPE,
        "resolution_complete": binding.get("resolution_complete") is True,
        "authority_id_digest": _digest_json(binding.get("authority_id")) if binding.get("authority_id") else None,
        "policy_version": binding.get("policy_version") if binding else None,
        "policy_digest": binding.get("policy_digest") if binding else None,
        "binding_id_digest": _digest_json(binding.get("binding_id")) if binding.get("binding_id") else None,
        "principal_digest": binding.get("principal_digest") if binding else None,
        "tenant_digest": binding.get("tenant_digest") if binding else None,
        "resource_digest": binding.get("resource_digest") if binding else None,
        "action_digest": binding.get("action_digest") if binding else None,
        "raw_identifiers_logged": False,
    }


__all__ = [
    "AUTHORITY_BINDING_VERSION",
    "TENANT_BOUND_SCOPE",
    "TRUSTED_TENANTLESS_SCOPE",
    "attest_action_authority_binding",
    "authority_action_digest",
    "authority_binding_report",
    "authority_tuple_digests",
    "stable_evidence_set_digest",
    "verify_action_authority_binding",
]
