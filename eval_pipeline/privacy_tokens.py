"""Domain-separated keyed tokens for public AANA telemetry.

Raw SHA-256 is not redaction for low-entropy values: an observer can hash a
small dictionary and recover the input. These tokens use a deployment secret,
derive a tenant-specific key, and then separate every telemetry domain. When a
deployment key is not configured, a process-local random key keeps public
output non-reversible but deliberately loses correlation across restarts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import os
import secrets
from collections import Counter
from typing import Any


TELEMETRY_TOKEN_VERSION = "aana.telemetry_token.v1"
TELEMETRY_TOKEN_KEY_ENV = "AANA_TELEMETRY_TOKEN_KEY"
TELEMETRY_TOKEN_KEY_ID_ENV = "AANA_TELEMETRY_TOKEN_KEY_ID"
TELEMETRY_TOKEN_ROTATION_EPOCH_ENV = "AANA_TELEMETRY_TOKEN_ROTATION_EPOCH"
_PROCESS_LOCAL_KEY = secrets.token_bytes(32)
_UNSAFE_MANAGED_KEY_MARKERS = (
    "change-me",
    "changeme",
    "example",
    "placeholder",
    "replace-with",
)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
        default=str,
    ).encode("utf-8")


def _master_key(key: str | bytes | None = None) -> bytes:
    if isinstance(key, bytes) and key:
        return key
    if isinstance(key, str) and key:
        return key.encode("utf-8")
    configured = os.environ.get(TELEMETRY_TOKEN_KEY_ENV)
    if configured:
        return configured.encode("utf-8")
    return _PROCESS_LOCAL_KEY


def _managed_key_is_acceptable(value: str) -> bool:
    """Reject public placeholders and trivially enumerable deployment keys."""

    key_bytes = value.encode("utf-8")
    normalized = value.strip().lower().replace("_", "-")
    if len(key_bytes) < 32 or any(marker in normalized for marker in _UNSAFE_MANAGED_KEY_MARKERS):
        return False
    counts = Counter(key_bytes)
    entropy = -sum((count / len(key_bytes)) * math.log2(count / len(key_bytes)) for count in counts.values())
    return len(counts) >= 12 and entropy >= 3.0


def telemetry_tenant_scope(payload: Any) -> str:
    """Return a private tenant/workspace scope used only inside the HMAC."""

    if not isinstance(payload, dict):
        return "tenantless"
    action_context = payload.get("action_context")
    if isinstance(action_context, dict):
        for key in ("tenant_id", "workspace_id", "organization_id"):
            if action_context.get(key):
                return str(action_context[key])
    metadata = payload.get("metadata")
    if isinstance(metadata, dict):
        for key in ("tenant_id", "workspace_id", "organization_id"):
            if metadata.get(key):
                return str(metadata[key])
    for key in ("tenant_id", "workspace_id", "organization_id"):
        if payload.get(key):
            return str(payload[key])
    return "tenantless"


def keyed_telemetry_token(
    value: Any,
    *,
    domain: str,
    tenant_scope: str,
    key: str | bytes | None = None,
) -> str:
    """Return an opaque stable token without publishing a raw hash or length."""

    if not isinstance(domain, str) or not domain.strip():
        raise ValueError("Telemetry token domains must be non-empty strings.")
    tenant = str(tenant_scope or "tenantless")
    master = _master_key(key)
    tenant_key = hmac.new(
        master,
        b"aana.telemetry.tenant.v1\x00" + tenant.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    digest = hmac.new(
        tenant_key,
        b"aana.telemetry.domain.v1\x00"
        + domain.strip().encode("utf-8")
        + b"\x00"
        + _canonical_bytes(value),
        hashlib.sha256,
    ).digest()
    encoded = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return f"aana_tok_{encoded}"


def telemetry_fingerprint(
    value: Any,
    *,
    domain: str,
    tenant_scope: str,
    key: str | bytes | None = None,
) -> dict[str, str] | None:
    if value is None:
        return None
    metadata = telemetry_key_metadata()
    return {
        "token_version": TELEMETRY_TOKEN_VERSION,
        "key_id": metadata["key_id"],
        "rotation_epoch": metadata["rotation_epoch"],
        "managed_key": metadata["managed"],
        "token": keyed_telemetry_token(
            value,
            domain=domain,
            tenant_scope=tenant_scope,
            key=key,
        ),
    }


def telemetry_key_metadata(*, require_managed: bool = False) -> dict[str, Any]:
    configured_key = str(os.environ.get(TELEMETRY_TOKEN_KEY_ENV) or "")
    configured = bool(configured_key)
    key_id = str(os.environ.get(TELEMETRY_TOKEN_KEY_ID_ENV) or "").strip()
    epoch_text = str(os.environ.get(TELEMETRY_TOKEN_ROTATION_EPOCH_ENV) or "").strip()
    try:
        rotation_epoch = int(epoch_text) if epoch_text else 0
    except ValueError as exc:
        raise ValueError(f"{TELEMETRY_TOKEN_ROTATION_EPOCH_ENV} must be an integer.") from exc
    acceptable_key = configured and _managed_key_is_acceptable(configured_key)
    managed = acceptable_key and bool(key_id) and rotation_epoch >= 1
    if require_managed and not managed:
        raise RuntimeError(
            "Managed telemetry requires a high-entropy, non-placeholder AANA_TELEMETRY_TOKEN_KEY, "
            "AANA_TELEMETRY_TOKEN_KEY_ID, and a positive AANA_TELEMETRY_TOKEN_ROTATION_EPOCH."
        )
    return {
        "token_version": TELEMETRY_TOKEN_VERSION,
        "managed": managed,
        "key_id": key_id if managed else "process-local",
        "rotation_epoch": rotation_epoch if managed else 0,
    }


__all__ = [
    "TELEMETRY_TOKEN_KEY_ENV",
    "TELEMETRY_TOKEN_KEY_ID_ENV",
    "TELEMETRY_TOKEN_ROTATION_EPOCH_ENV",
    "TELEMETRY_TOKEN_VERSION",
    "keyed_telemetry_token",
    "telemetry_fingerprint",
    "telemetry_key_metadata",
    "telemetry_tenant_scope",
]
