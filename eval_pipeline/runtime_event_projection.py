"""Privacy-safe durable events issued from server-owned runtime authority.

Single-event validation proves only the frozen projection. Persistence and
authorization decisions must use :func:`validate_runtime_event_chain` (or the
stateful :class:`RuntimeEventChain`) so sequence, predecessor, transition, and
terminal invariants are checked together.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.privacy_tokens import telemetry_key_metadata


RUNTIME_EVENT_PROJECTION_VERSION = "aana.runtime_event_projection.v1"
RUNTIME_EVENT_TYPES = frozenset(
    {
        "grant_claimed",
        "execution_started",
        "outcome_received",
        "succeeded",
        "failed_before_effect",
        "reconciliation_required",
        "reconciliation_observed",
        "compensated",
        "compensation_failed",
        "integrity_conflict",
    }
)
RUNTIME_TERMINAL_EVENT_TYPES = frozenset(
    {"succeeded", "failed_before_effect", "compensated", "compensation_failed", "integrity_conflict"}
)
RUNTIME_EFFECT_CATEGORIES = frozenset(
    {
        "code_execution",
        "credential_access",
        "deployment",
        "destructive_change",
        "external_write",
        "local_write",
        "permission_change",
        "public_read",
        "read",
        "sensitive_data_access",
        "sensitive_data_export",
    }
)
RUNTIME_TARGET_ENVIRONMENTS = frozenset({"local", "development", "test", "staging", "production", "unknown"})
RUNTIME_PROVIDER_BOUNDARIES = frozenset({"internal_audit", "public_event", "external_provider"})
RUNTIME_EVENT_TRANSITIONS = {
    None: frozenset({"grant_claimed"}),
    "grant_claimed": frozenset({"execution_started"}),
    "execution_started": frozenset({"outcome_received"}),
    "outcome_received": frozenset(
        {"succeeded", "failed_before_effect", "reconciliation_required", "integrity_conflict"}
    ),
    "reconciliation_required": frozenset({"reconciliation_observed", "integrity_conflict"}),
    "reconciliation_observed": frozenset(
        {
            "succeeded",
            "failed_before_effect",
            "reconciliation_required",
            "compensated",
            "compensation_failed",
            "integrity_conflict",
        }
    ),
    # A terminal provider report can later be contradicted by a second validly
    # signed report. Preserve the original event and append one immutable
    # quarantine marker instead of silently retaining a now-untrustworthy
    # success/failure classification.
    "succeeded": frozenset({"integrity_conflict"}),
    "failed_before_effect": frozenset({"integrity_conflict"}),
    "compensated": frozenset({"integrity_conflict"}),
    "compensation_failed": frozenset({"integrity_conflict"}),
}
_ID_PATTERNS = {
    "event_id": re.compile(r"^aana_evt_[A-Za-z0-9_-]{32,}$"),
    "operation_id": re.compile(r"^aana_op_[A-Za-z0-9_-]{32,}$"),
    "workflow_chain_id": re.compile(r"^aana_chain_[A-Za-z0-9_-]{32,}$"),
}
_VERSION_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_HEX_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_PROHIBITED_KEY_PATTERN = re.compile(
    r"(?i)(raw|prompt|candidate|argument|nonce|tool_name|source_id|tenant_id|"
    r"workspace_id|organization_id|grant_digest|action_fingerprint|backend_error|exception|secret|token)$"
)
_AUTHORITY_SEAL = object()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _utc_iso(value: str | datetime | None = None) -> str:
    current = value or datetime.now(timezone.utc)
    parsed = current if isinstance(current, datetime) else datetime.fromisoformat(str(current).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Runtime event timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Runtime event timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def new_runtime_event_id() -> str:
    return f"aana_evt_{secrets.token_urlsafe(32)}"


def new_runtime_operation_id() -> str:
    return f"aana_op_{secrets.token_urlsafe(32)}"


def new_runtime_workflow_chain_id() -> str:
    return f"aana_chain_{secrets.token_urlsafe(32)}"


def issue_runtime_event(
    authority: RuntimeEventAuthority,
    *,
    event_type: str,
    workflow_chain_id: str,
    operation_id: str,
    sequence: int,
    previous_event: dict[str, Any] | None,
    action_effects: list[str],
    beta: float,
    target_environment: str,
    created_at: str | datetime | None = None,
) -> dict[str, Any]:
    """Issue one server-authorized event for a durable operation transaction."""

    if not isinstance(authority, RuntimeEventAuthority) or authority._seal is not _AUTHORITY_SEAL:
        raise TypeError("Runtime events require server-issued authority.")
    previous_type = previous_event.get("event_type") if isinstance(previous_event, dict) else None
    if previous_event is not None:
        validate_runtime_event(previous_event)
        if previous_event["workflow_chain_id"] != workflow_chain_id or previous_event["operation_id"] != operation_id:
            raise ValueError("Runtime event predecessor belongs to a different operation.")
        if int(sequence) != int(previous_event["sequence"]) + 1:
            raise ValueError("Runtime event sequence must advance exactly once from its predecessor.")
    if not _transition_allowed(previous_type, str(event_type)):
        raise ValueError("Runtime event transition is not legal.")
    frozen_policy_version = previous_event["policy_version"] if previous_event else authority.policy_version
    frozen_retention_version = (
        previous_event["retention_policy_version"] if previous_event else authority.retention_policy_version
    )
    frozen_provider_boundary = previous_event["provider_boundary"] if previous_event else authority.provider_boundary
    frozen_telemetry_key = (
        dict(previous_event["telemetry_key"])
        if previous_event
        else {
            "managed": True,
            "key_id": authority.telemetry_key_id,
            "rotation_epoch": authority.telemetry_rotation_epoch,
        }
    )
    event = {
        "schema_version": RUNTIME_EVENT_PROJECTION_VERSION,
        "event_id": new_runtime_event_id(),
        "event_type": str(event_type),
        "workflow_chain_id": str(workflow_chain_id),
        "operation_id": str(operation_id),
        "sequence": int(sequence),
        "previous_event_digest": previous_event.get("event_digest") if previous_event else None,
        "created_at": _utc_iso(created_at),
        "terminal": str(event_type) in RUNTIME_TERMINAL_EVENT_TYPES,
        "action_effects": sorted(set(str(item) for item in action_effects)),
        "beta": float(beta),
        "target_environment": str(target_environment),
        "policy_version": frozen_policy_version,
        "retention_policy_version": frozen_retention_version,
        "provider_boundary": frozen_provider_boundary,
        "tenant_scope_authenticated": True,
        "telemetry_key": frozen_telemetry_key,
        "privacy": {
            "raw_payload_logged": False,
            "raw_identifiers_logged": False,
            "backend_exception_text_logged": False,
            "stable_secret_derived_provider_ids": False,
        },
    }
    event["event_digest"] = runtime_event_digest(event)
    validate_runtime_event(event)
    return event


@dataclass(frozen=True, slots=True)
class RuntimeEventAuthority:
    """Opaque authority issued only from authenticated server configuration."""

    authenticated_tenant_scope: str = field(repr=False)
    policy_version: str
    retention_policy_version: str
    provider_boundary: str
    telemetry_key_id: str
    telemetry_rotation_epoch: int
    _seal: object = field(repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._seal is not _AUTHORITY_SEAL:
            raise TypeError("Runtime event authority must be issued by the server authority factory.")


def issue_runtime_event_authority(
    *,
    authenticated_tenant_scope: str,
    policy_version: str,
    retention_policy_version: str,
    provider_boundary: str = "internal_audit",
) -> RuntimeEventAuthority:
    """Issue authority from trusted server configuration, never request data."""

    tenant_scope = str(authenticated_tenant_scope or "").strip()
    if not tenant_scope:
        raise ValueError("Runtime event authority requires an authenticated server tenant scope.")
    for name, value in (
        ("policy_version", policy_version),
        ("retention_policy_version", retention_policy_version),
    ):
        if not isinstance(value, str) or not _VERSION_PATTERN.fullmatch(value):
            raise ValueError(f"{name} must be a safe server-owned version identifier.")
    if provider_boundary not in RUNTIME_PROVIDER_BOUNDARIES:
        raise ValueError("Runtime event provider_boundary is invalid.")
    key_metadata = telemetry_key_metadata(require_managed=True)
    return RuntimeEventAuthority(
        authenticated_tenant_scope=tenant_scope,
        policy_version=policy_version,
        retention_policy_version=retention_policy_version,
        provider_boundary=provider_boundary,
        telemetry_key_id=str(key_metadata["key_id"]),
        telemetry_rotation_epoch=int(key_metadata["rotation_epoch"]),
        _seal=_AUTHORITY_SEAL,
    )


def runtime_event_digest(event: dict[str, Any]) -> str:
    payload = dict(event)
    payload.pop("event_digest", None)
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def _validate_no_prohibited_keys(value: Any, *, path: str = "$") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if _PROHIBITED_KEY_PATTERN.search(str(key)):
                raise ValueError(f"Runtime event contains a prohibited field at {path}.{key}.")
            _validate_no_prohibited_keys(child, path=f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _validate_no_prohibited_keys(child, path=f"{path}[{index}]")


def validate_runtime_event(event: dict[str, Any]) -> None:
    """Validate one event's projection, not its authority or chain membership."""

    if not isinstance(event, dict):
        raise ValueError("Runtime event must be an object.")
    required = {
        "schema_version",
        "event_id",
        "event_type",
        "workflow_chain_id",
        "operation_id",
        "sequence",
        "previous_event_digest",
        "event_digest",
        "created_at",
        "terminal",
        "action_effects",
        "beta",
        "target_environment",
        "policy_version",
        "retention_policy_version",
        "provider_boundary",
        "tenant_scope_authenticated",
        "telemetry_key",
        "privacy",
    }
    if set(event) != required:
        raise ValueError("Runtime event fields do not match the frozen privacy-safe projection.")
    if event.get("schema_version") != RUNTIME_EVENT_PROJECTION_VERSION:
        raise ValueError("Unsupported runtime event projection version.")
    if event.get("event_type") not in RUNTIME_EVENT_TYPES:
        raise ValueError("Unsupported runtime event type.")
    for field_name, pattern in _ID_PATTERNS.items():
        if not isinstance(event.get(field_name), str) or not pattern.fullmatch(event[field_name]):
            raise ValueError(f"{field_name} must be a server-issued opaque identifier.")
    if type(event.get("sequence")) is not int or event["sequence"] < 1:
        raise ValueError("Runtime event sequence must be positive.")
    previous = event.get("previous_event_digest")
    if previous is not None and (not isinstance(previous, str) or not _HEX_DIGEST_PATTERN.fullmatch(previous)):
        raise ValueError("previous_event_digest must be null or a SHA-256 digest of a prior privacy-safe event.")
    _utc_iso(event.get("created_at"))
    if event.get("terminal") is not (event.get("event_type") in RUNTIME_TERMINAL_EVENT_TYPES):
        raise ValueError("Runtime event terminal classification is inconsistent.")
    effects = event.get("action_effects")
    if not isinstance(effects, list) or effects != sorted(set(effects)) or not set(effects) <= RUNTIME_EFFECT_CATEGORIES:
        raise ValueError("Runtime event action_effects must be sorted registered categories.")
    if not isinstance(event.get("beta"), (int, float)) or isinstance(event.get("beta"), bool):
        raise ValueError("Runtime event beta must be numeric.")
    if not 1.0 <= float(event["beta"]) <= 3.0:
        raise ValueError("Runtime event beta must be between 1 and 3.")
    if event.get("target_environment") not in RUNTIME_TARGET_ENVIRONMENTS:
        raise ValueError("Runtime event target_environment is not an allowed category.")
    for field_name in ("policy_version", "retention_policy_version"):
        if not isinstance(event.get(field_name), str) or not _VERSION_PATTERN.fullmatch(event[field_name]):
            raise ValueError(f"{field_name} must be a safe version identifier.")
    if event.get("provider_boundary") not in RUNTIME_PROVIDER_BOUNDARIES:
        raise ValueError("Runtime event provider_boundary is invalid.")
    if event.get("tenant_scope_authenticated") is not True:
        raise ValueError("Durable runtime events require a server-authenticated tenant scope.")
    key_metadata = event.get("telemetry_key")
    if not isinstance(key_metadata, dict) or set(key_metadata) != {"managed", "key_id", "rotation_epoch"}:
        raise ValueError("Runtime event telemetry_key fields are invalid.")
    if key_metadata.get("managed") is not True:
        raise ValueError("Durable runtime events require managed telemetry key metadata.")
    if not isinstance(key_metadata.get("key_id"), str) or not _VERSION_PATTERN.fullmatch(key_metadata["key_id"]):
        raise ValueError("Durable runtime events require a safe telemetry key_id.")
    if type(key_metadata.get("rotation_epoch")) is not int or key_metadata["rotation_epoch"] < 1:
        raise ValueError("Durable runtime events require a positive telemetry rotation_epoch.")
    privacy = event.get("privacy")
    if privacy != {
        "raw_payload_logged": False,
        "raw_identifiers_logged": False,
        "backend_exception_text_logged": False,
        "stable_secret_derived_provider_ids": False,
    }:
        raise ValueError("Runtime event privacy declaration is invalid.")
    _validate_no_prohibited_keys(event)
    if event.get("event_digest") != runtime_event_digest(event):
        raise ValueError("Runtime event digest does not match its privacy-safe payload.")


def _transition_allowed(previous_type: str | None, current_type: str) -> bool:
    return current_type in RUNTIME_EVENT_TRANSITIONS.get(previous_type, frozenset())


def validate_runtime_event_chain(events: list[dict[str, Any]]) -> None:
    """Validate an ordered, single-operation runtime event chain."""

    if not isinstance(events, list) or not events:
        raise ValueError("Runtime event chain must be a non-empty ordered list.")
    event_ids: set[str] = set()
    workflow_chain_id = None
    operation_id = None
    previous_event = None
    for index, event in enumerate(events):
        validate_runtime_event(event)
        if event["event_id"] in event_ids:
            raise ValueError("Runtime event IDs must be unique within a chain.")
        event_ids.add(event["event_id"])
        workflow_chain_id = workflow_chain_id or event["workflow_chain_id"]
        operation_id = operation_id or event["operation_id"]
        if event["workflow_chain_id"] != workflow_chain_id or event["operation_id"] != operation_id:
            raise ValueError("Runtime event chain and operation identifiers must remain stable.")
        if event["sequence"] != index + 1:
            raise ValueError("Runtime event sequence must start at one and increase exactly by one.")
        expected_previous = previous_event["event_digest"] if previous_event is not None else None
        if event["previous_event_digest"] != expected_previous:
            raise ValueError("Runtime event predecessor digest does not match the ordered prior event.")
        previous_type = previous_event["event_type"] if previous_event is not None else None
        if not _transition_allowed(previous_type, event["event_type"]):
            raise ValueError("Runtime event transition is not legal.")
        if previous_event is not None:
            if previous_event["terminal"] and event["event_type"] != "integrity_conflict":
                raise ValueError("Runtime event chain cannot continue after a terminal event.")
            if _utc(event["created_at"]) < _utc(previous_event["created_at"]):
                raise ValueError("Runtime event timestamps must be monotonic.")
            for field_name in (
                "action_effects",
                "beta",
                "target_environment",
                "policy_version",
                "retention_policy_version",
                "provider_boundary",
                "telemetry_key",
            ):
                if event[field_name] != previous_event[field_name]:
                    raise ValueError(f"Runtime event {field_name} cannot change within an operation chain.")
        previous_event = event


class RuntimeEventChain:
    """Thread-safe stateful projector for one server-issued operation."""

    def __init__(self, authority: RuntimeEventAuthority) -> None:
        if not isinstance(authority, RuntimeEventAuthority) or authority._seal is not _AUTHORITY_SEAL:
            raise TypeError("RuntimeEventChain requires server-issued runtime event authority.")
        self._authority = authority
        self._workflow_chain_id = new_runtime_workflow_chain_id()
        self._operation_id = new_runtime_operation_id()
        self._events: list[dict[str, Any]] = []
        self._lock = threading.RLock()

    @property
    def workflow_chain_id(self) -> str:
        return self._workflow_chain_id

    @property
    def operation_id(self) -> str:
        return self._operation_id

    def events(self) -> list[dict[str, Any]]:
        with self._lock:
            return [json.loads(_canonical_json(event)) for event in self._events]

    def append(
        self,
        event_type: str,
        *,
        action_effects: list[str],
        beta: float,
        target_environment: str,
    ) -> dict[str, Any]:
        with self._lock:
            previous = self._events[-1] if self._events else None
            if not _transition_allowed(previous["event_type"] if previous else None, str(event_type)):
                raise ValueError("Runtime event transition is not legal.")
            event = issue_runtime_event(
                self._authority,
                event_type=str(event_type),
                workflow_chain_id=self._workflow_chain_id,
                operation_id=self._operation_id,
                sequence=len(self._events) + 1,
                previous_event=previous,
                action_effects=action_effects,
                beta=beta,
                target_environment=target_environment,
            )
            candidate = [*self._events, event]
            validate_runtime_event_chain(candidate)
            self._events.append(event)
            return json.loads(_canonical_json(event))


def build_runtime_event(
    *,
    chain: RuntimeEventChain,
    event_type: str,
    action_effects: list[str],
    beta: float,
    target_environment: str,
) -> dict[str, Any]:
    """Compatibility name for stateful, server-authorized event issuance."""

    if not isinstance(chain, RuntimeEventChain):
        raise TypeError("build_runtime_event requires a server-authorized RuntimeEventChain.")
    return chain.append(
        event_type,
        action_effects=action_effects,
        beta=beta,
        target_environment=target_environment,
    )


__all__ = [
    "RUNTIME_EVENT_PROJECTION_VERSION",
    "RUNTIME_EVENT_TRANSITIONS",
    "RUNTIME_EVENT_TYPES",
    "RUNTIME_TERMINAL_EVENT_TYPES",
    "RuntimeEventAuthority",
    "RuntimeEventChain",
    "build_runtime_event",
    "issue_runtime_event_authority",
    "issue_runtime_event",
    "new_runtime_event_id",
    "new_runtime_operation_id",
    "new_runtime_workflow_chain_id",
    "runtime_event_digest",
    "validate_runtime_event",
    "validate_runtime_event_chain",
]
