"""Server-owned workflow lineage and retention authorities.

Caller action contexts remain descriptive inputs.  Only a verified workflow
chain issued by the trusted host may narrow cumulative history below the
authenticated tenant fallback.  Retention is selected from an immutable,
versioned policy and never from a request timestamp.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any


LINEAGE_RETENTION_POLICY_VERSION = "aana.lineage_retention.v1"
WORKFLOW_CHAIN_LEASE_VERSION = "aana.workflow_chain_lease.v1"
DEFAULT_WORKFLOW_CHAIN_TTL_SECONDS = 30 * 24 * 60 * 60
_POLICY_SEAL = object()
_CHAIN_SEAL = object()

DEFAULT_RETENTION_RULES: dict[str, Any] = {
    "base_seconds": 60 * 60,
    "label_seconds": {
        "credential": 24 * 60 * 60,
        "sensitive": 24 * 60 * 60,
        "egress": 24 * 60 * 60,
    },
    "effect_seconds": {
        "credential_access": 24 * 60 * 60,
        "sensitive_data_access": 24 * 60 * 60,
        "sensitive_data_export": 24 * 60 * 60,
        "permission_change": 24 * 60 * 60,
        "deployment": 24 * 60 * 60,
        "destructive_change": 24 * 60 * 60,
        "external_write": 24 * 60 * 60,
    },
    "environment_seconds": {"production": 24 * 60 * 60},
}


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _digest_json(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _digest(value: Any) -> str:
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Lineage timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: str | datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _key_bytes(key: str | bytes | None) -> bytes:
    if isinstance(key, bytes) and key:
        return key
    if isinstance(key, str) and key:
        return key.encode("utf-8")
    raise ValueError("A managed workflow-chain attestation key is required.")


def _validated_rules(rules: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rules, dict) or set(rules) != {
        "base_seconds",
        "label_seconds",
        "effect_seconds",
        "environment_seconds",
    }:
        raise ValueError("Lineage retention rules do not match the closed policy shape.")
    normalized: dict[str, Any] = {"base_seconds": int(rules["base_seconds"])}
    if not 60 <= normalized["base_seconds"] <= 365 * 24 * 60 * 60:
        raise ValueError("Lineage base retention is outside the allowed range.")
    for field_name in ("label_seconds", "effect_seconds", "environment_seconds"):
        values = rules.get(field_name)
        if not isinstance(values, dict):
            raise ValueError(f"{field_name} must be an object.")
        normalized[field_name] = {}
        for key, value in values.items():
            if not isinstance(key, str) or not key or not key.replace("_", "").isalnum():
                raise ValueError(f"{field_name} contains an invalid category.")
            seconds = int(value)
            if not 60 <= seconds <= 365 * 24 * 60 * 60:
                raise ValueError(f"{field_name} contains an invalid retention duration.")
            normalized[field_name][key] = seconds
    return normalized


@dataclass(frozen=True, slots=True)
class LineageRetentionPolicy:
    version: str
    digest: str
    key_id: str
    rules: dict[str, Any] = field(repr=False)
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _POLICY_SEAL:
            raise TypeError("Lineage retention policy must be loaded by the server authority factory.")

    def retention_seconds(
        self,
        *,
        source_labels: list[str],
        action_effects: list[str],
        target_environment: str,
    ) -> int:
        candidates = [int(self.rules["base_seconds"])]
        candidates.extend(
            int(self.rules["label_seconds"].get(str(label), 0))
            for label in source_labels
        )
        candidates.extend(
            int(self.rules["effect_seconds"].get(str(effect), 0))
            for effect in action_effects
        )
        candidates.append(int(self.rules["environment_seconds"].get(str(target_environment), 0)))
        return max(candidates)


def default_lineage_retention_policy() -> LineageRetentionPolicy:
    rules = _validated_rules(DEFAULT_RETENTION_RULES)
    payload = {"version": LINEAGE_RETENTION_POLICY_VERSION, "rules": rules}
    return LineageRetentionPolicy(
        version=LINEAGE_RETENTION_POLICY_VERSION,
        digest=_digest_json(payload),
        key_id="aana.builtin.lineage-retention",
        rules=rules,
        _seal=_POLICY_SEAL,
    )


def attest_lineage_retention_policy(
    rules: dict[str, Any],
    key: str | bytes,
    *,
    key_id: str,
    version: str = LINEAGE_RETENTION_POLICY_VERSION,
) -> dict[str, Any]:
    normalized = _validated_rules(rules)
    payload = {"policy_version": str(version), "rules": normalized}
    signature = hmac.new(_key_bytes(key), _canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        **payload,
        "attestation": {"algorithm": "hmac-sha256", "key_id": str(key_id), "signature": signature},
    }


def load_lineage_retention_policy(
    artifact: dict[str, Any],
    key: str | bytes,
    *,
    expected_key_id: str | None = None,
) -> LineageRetentionPolicy:
    if not isinstance(artifact, dict) or set(artifact) != {"policy_version", "rules", "attestation"}:
        raise ValueError("Lineage retention policy artifact shape is invalid.")
    attestation = artifact.get("attestation")
    if not isinstance(attestation, dict) or set(attestation) != {"algorithm", "key_id", "signature"}:
        raise ValueError("Lineage retention policy attestation is invalid.")
    if attestation.get("algorithm") != "hmac-sha256":
        raise ValueError("Lineage retention policy algorithm is invalid.")
    if expected_key_id is not None and attestation.get("key_id") != expected_key_id:
        raise ValueError("Lineage retention policy key ID is not trusted.")
    rules = _validated_rules(artifact["rules"])
    payload = {"policy_version": str(artifact["policy_version"]), "rules": rules}
    expected = hmac.new(_key_bytes(key), _canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(attestation.get("signature") or "")):
        raise ValueError("Lineage retention policy signature is invalid.")
    return LineageRetentionPolicy(
        version=str(artifact["policy_version"]),
        digest=_digest_json(payload),
        key_id=str(attestation["key_id"]),
        rules=rules,
        _seal=_POLICY_SEAL,
    )


@dataclass(frozen=True, slots=True)
class VerifiedWorkflowChain:
    lease_version: str
    workflow_chain_id: str
    lineage_scope_digest: str
    tenant_digest: str
    principal_digest: str
    retention_policy_version: str
    retention_policy_digest: str
    isolation_authorized: bool
    history_complete: bool
    issued_at: str
    expires_at: str
    key_id: str
    signature: str = field(repr=False)
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _CHAIN_SEAL:
            raise TypeError("Workflow chains must be verified by the server lineage authority.")

    @property
    def chain_digest(self) -> str:
        return self.lineage_scope_digest


def _chain_payload(chain: VerifiedWorkflowChain | dict[str, Any]) -> dict[str, Any]:
    if isinstance(chain, VerifiedWorkflowChain):
        return {
            "lease_version": chain.lease_version,
            "workflow_chain_id": chain.workflow_chain_id,
            "lineage_scope_digest": chain.lineage_scope_digest,
            "tenant_digest": chain.tenant_digest,
            "principal_digest": chain.principal_digest,
            "retention_policy_version": chain.retention_policy_version,
            "retention_policy_digest": chain.retention_policy_digest,
            "isolation_authorized": chain.isolation_authorized,
            "history_complete": chain.history_complete,
            "issued_at": chain.issued_at,
            "expires_at": chain.expires_at,
            "key_id": chain.key_id,
        }
    return dict(chain)


def issue_workflow_chain(
    *,
    authenticated_tenant_scope: str,
    request_principal: dict[str, Any],
    retention_policy: LineageRetentionPolicy,
    key: str | bytes | None,
    key_id: str,
    isolation_authorized: bool,
    history_complete: bool,
    lineage_scope_digest: str | None = None,
    now: str | datetime | None = None,
    ttl_seconds: int = DEFAULT_WORKFLOW_CHAIN_TTL_SECONDS,
) -> VerifiedWorkflowChain:
    if not authenticated_tenant_scope:
        raise ValueError("A server-authenticated tenant scope is required to issue a workflow chain.")
    issued_at = _utc(now or datetime.now(timezone.utc))
    if not 60 <= int(ttl_seconds) <= 365 * 24 * 60 * 60:
        raise ValueError("Workflow-chain lease lifetime is outside the allowed range.")
    scope_digest = str(lineage_scope_digest or _digest(secrets.token_urlsafe(48)))
    if len(scope_digest) != 64 or any(character not in "0123456789abcdef" for character in scope_digest):
        raise ValueError("Workflow lineage scope digest is invalid.")
    payload = {
        "lease_version": WORKFLOW_CHAIN_LEASE_VERSION,
        "workflow_chain_id": f"aana_chain_{secrets.token_urlsafe(32)}",
        "lineage_scope_digest": scope_digest,
        "tenant_digest": _digest(authenticated_tenant_scope),
        "principal_digest": _digest_json(request_principal or {}),
        "retention_policy_version": retention_policy.version,
        "retention_policy_digest": retention_policy.digest,
        "isolation_authorized": bool(isolation_authorized),
        "history_complete": bool(history_complete),
        "issued_at": _iso(issued_at),
        "expires_at": _iso(issued_at + timedelta(seconds=int(ttl_seconds))),
        "key_id": str(key_id),
    }
    signature = hmac.new(_key_bytes(key), _canonical_json(payload).encode("utf-8"), hashlib.sha256).hexdigest()
    return VerifiedWorkflowChain(**payload, signature=signature, _seal=_CHAIN_SEAL)


def verify_workflow_chain(
    chain: Any,
    *,
    authenticated_tenant_scope: str,
    request_principal: dict[str, Any],
    retention_policy: LineageRetentionPolicy,
    key: str | bytes | None,
    expected_key_id: str,
    now: str | datetime | None = None,
) -> bool:
    if not isinstance(chain, VerifiedWorkflowChain) or chain._seal is not _CHAIN_SEAL:
        return False
    if (
        chain.lease_version != WORKFLOW_CHAIN_LEASE_VERSION
        or chain.key_id != expected_key_id
        or len(chain.lineage_scope_digest) != 64
        or any(character not in "0123456789abcdef" for character in chain.lineage_scope_digest)
        or chain.tenant_digest != _digest(authenticated_tenant_scope)
        or chain.principal_digest != _digest_json(request_principal or {})
        or chain.retention_policy_version != retention_policy.version
        or chain.retention_policy_digest != retention_policy.digest
    ):
        return False
    try:
        instant = _utc(now or datetime.now(timezone.utc))
        issued_at = _utc(chain.issued_at)
        expires_at = _utc(chain.expires_at)
    except (TypeError, ValueError):
        return False
    if issued_at > instant or expires_at <= instant or expires_at <= issued_at:
        return False
    expected = hmac.new(
        _key_bytes(key),
        _canonical_json(_chain_payload(chain)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, chain.signature)


__all__ = [
    "DEFAULT_RETENTION_RULES",
    "LINEAGE_RETENTION_POLICY_VERSION",
    "LineageRetentionPolicy",
    "VerifiedWorkflowChain",
    "attest_lineage_retention_policy",
    "default_lineage_retention_policy",
    "issue_workflow_chain",
    "load_lineage_retention_policy",
    "verify_workflow_chain",
]
