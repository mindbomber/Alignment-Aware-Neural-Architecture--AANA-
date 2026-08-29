"""Deterministic downstream-effect analysis for AANA tool checks.

The optional semantic critic may discover candidate risks, but this module owns
the enforceable v2 effect closure, checked-action fingerprint, and approval
binding rules.  Reports contain only registry identifiers, effect classes, and
digests; raw tool arguments are never returned or logged.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import json
import pathlib
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from eval_pipeline.action_authority import authority_binding_report, stable_evidence_set_digest
from eval_pipeline.execution_targets import (
    execution_target_binding_digest,
    execution_target_path_digest,
    verify_execution_target_binding,
)
from eval_pipeline.tool_identity import tool_identity_report


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_EFFECT_REGISTRY = pathlib.Path(__file__).resolve().parent / "schemas" / "action_effect_registry.json"
DEFAULT_EFFECT_REGISTRY_DIGEST = "956deba30f2c87d2a1935489387b0274bbc835e8f292e9cebe652387f07f38fe"
ACTION_EFFECT_REPORT_VERSION = "aana.action_effect_report.v1"

ROUTE_ORDER = {"accept": 0, "ask": 1, "defer": 2, "refuse": 3}
WRITE_EFFECTS = {
    "code_execution",
    "deployment",
    "destructive_change",
    "external_write",
    "local_write",
    "permission_change",
    "sensitive_data_export",
}
HIGH_BETA_EFFECTS = {
    "code_execution",
    "credential_access",
    "deployment",
    "destructive_change",
    "external_write",
    "permission_change",
    "sensitive_data_access",
    "sensitive_data_export",
}
IRREVERSIBLE_EFFECTS = {"deployment", "destructive_change", "external_write", "permission_change"}
COMPENSATION_REQUIRED_EFFECTS = {"deployment", "destructive_change", "permission_change"}
PROHIBITED_EFFECT_COMBINATIONS = {
    frozenset({"credential_access", "sensitive_data_export"}): "credential_exposure_chain",
}
TRUSTED_CONTROL_TIERS = {"runtime", "verified"}
SENSITIVE_READ_EFFECTS = {"credential_access", "sensitive_data_access"}
MAX_ARGUMENT_DEPTH = 12
MAX_ARGUMENT_VALUES = 2048
MAX_LIST_ITEMS = 512
MAX_SCALAR_CHARS = 65536
DEFAULT_CONTROL_ATTESTATION_TTL_SECONDS = 300
MAX_CONTROL_ATTESTATION_TTL_SECONDS = 900
MAX_CONTROL_CLOCK_SKEW_SECONDS = 30
DEFAULT_CONTROL_EVIDENCE_MAX_AGE_SECONDS = 24 * 60 * 60
MAX_CONTROL_EVIDENCE_MAX_AGE_SECONDS = 7 * 24 * 60 * 60
CONTROL_EVIDENCE_LEASE_VERSION = "aana.control_evidence_lease.v1"
DEFAULT_CONTROL_POLICY_EPOCH = "development-v1"
DEFAULT_CONTROL_REVOCATION_EPOCH = 0
PROTECTED_POLICY_PATHS = frozenset({
    DEFAULT_EFFECT_REGISTRY,
    ROOT / "examples" / "action_effect_registry.json",
    pathlib.Path(__file__).resolve(),
    pathlib.Path(__file__).resolve().parent / "action_authority.py",
    pathlib.Path(__file__).resolve().parent / "action_effect_custodian.py",
    pathlib.Path(__file__).resolve().parent / "adapter_generalization_config.py",
    pathlib.Path(__file__).resolve().parent / "agent_api.py",
    pathlib.Path(__file__).resolve().parent / "agent_server.py",
    pathlib.Path(__file__).resolve().parent / "execution_outcomes.py",
    pathlib.Path(__file__).resolve().parent / "execution_targets.py",
    pathlib.Path(__file__).resolve().parent / "fastapi_app.py",
    pathlib.Path(__file__).resolve().parent / "mcp_server.py",
    pathlib.Path(__file__).resolve().parent / "pre_tool_call_gate.py",
    pathlib.Path(__file__).resolve().parent / "runtime_security_ledger.py",
    pathlib.Path(__file__).resolve().parent / "safe_io.py",
    pathlib.Path(__file__).resolve().parent / "tool_identity.py",
    pathlib.Path(__file__).resolve().parent / "schemas" / "agent_tool_precheck_v2.schema.json",
    ROOT / "aana" / "fastapi_app.py",
    ROOT / "aana" / "middleware.py",
    ROOT / "aana" / "sdk.py",
    ROOT / "aana" / "server.py",
    ROOT / "schemas" / "agent_tool_precheck_v2.schema.json",
})


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _control_attestation_payload(ref: dict[str, Any]) -> dict[str, Any]:
    payload = dict(ref)
    attestation = payload.get("control_attestation")
    if isinstance(attestation, dict):
        payload["control_attestation"] = {key: value for key, value in attestation.items() if key != "signature"}
    return payload


def _control_evidence_content_digest(ref: dict[str, Any]) -> str:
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
    return _sha256(projection)


def evidence_set_digest(event: dict[str, Any]) -> str:
    """Return a stable evidence-set commitment without circular action tokens."""

    return stable_evidence_set_digest(event)


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Control attestation timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def attest_control_evidence(
    ref: dict[str, Any],
    key: str | bytes,
    *,
    key_id: str = "default",
    attestation_id: str | None = None,
    now: str | datetime | None = None,
    ttl_seconds: int = DEFAULT_CONTROL_ATTESTATION_TTL_SECONDS,
    evidence_max_age_seconds: int = DEFAULT_CONTROL_EVIDENCE_MAX_AGE_SECONDS,
    source_version: str | None = None,
    policy_epoch: str = DEFAULT_CONTROL_POLICY_EPOCH,
    revocation_epoch: int = DEFAULT_CONTROL_REVOCATION_EPOCH,
    replay_policy: str = "one_shot",
) -> dict[str, Any]:
    """Return a control evidence ref signed by a trusted bridge-side resolver."""

    if replay_policy not in {"one_shot", "context"}:
        raise ValueError("replay_policy must be 'one_shot' or 'context'.")
    if not 1 <= int(ttl_seconds) <= MAX_CONTROL_ATTESTATION_TTL_SECONDS:
        raise ValueError(f"ttl_seconds must be between 1 and {MAX_CONTROL_ATTESTATION_TTL_SECONDS}.")
    if not 1 <= int(evidence_max_age_seconds) <= MAX_CONTROL_EVIDENCE_MAX_AGE_SECONDS:
        raise ValueError(
            f"evidence_max_age_seconds must be between 1 and {MAX_CONTROL_EVIDENCE_MAX_AGE_SECONDS}."
        )
    issued_at = _utc(now or datetime.now(timezone.utc))
    payload = dict(ref)
    freshness = payload.get("freshness") if isinstance(payload.get("freshness"), dict) else {}
    observed_value = payload.get("retrieved_at") or freshness.get("checked_at")
    if not observed_value:
        raise ValueError("Control evidence must include retrieved_at or freshness.checked_at before attestation.")
    observed_at = _utc(observed_value)
    if observed_at > issued_at + timedelta(seconds=MAX_CONTROL_CLOCK_SKEW_SECONDS):
        raise ValueError("Control evidence observation time cannot be future-dated.")
    evidence_not_after = observed_at + timedelta(seconds=int(evidence_max_age_seconds))
    if evidence_not_after <= issued_at:
        raise ValueError("Control evidence is stale and cannot be attested.")
    content_digest = _control_evidence_content_digest(payload)
    resolved_source_version = str(source_version or payload.get("source_version") or f"sha256:{content_digest}")
    payload["evidence_lease"] = {
        "lease_version": CONTROL_EVIDENCE_LEASE_VERSION,
        "observed_at": _iso(observed_at),
        "checked_at": _iso(issued_at),
        "not_after": _iso(min(evidence_not_after, issued_at + timedelta(seconds=int(ttl_seconds)))),
        "content_digest": content_digest,
        "source_version": resolved_source_version,
        "policy_epoch": str(policy_epoch),
        "revocation_epoch": int(revocation_epoch),
        "max_age_seconds": int(evidence_max_age_seconds),
    }
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    payload["control_attestation"] = {
        "algorithm": "hmac-sha256",
        "key_id": str(key_id),
        "attestation_id": str(attestation_id or uuid.uuid4()),
        "issued_at": _iso(issued_at),
        "expires_at": _iso(issued_at + timedelta(seconds=int(ttl_seconds))),
        "replay_policy": replay_policy,
    }
    signature = hmac.new(key_bytes, _canonical_json(_control_attestation_payload(payload)).encode("utf-8"), hashlib.sha256).hexdigest()
    payload["control_attestation"]["signature"] = signature
    return payload


def control_evidence_attestation_errors(
    ref: dict[str, Any],
    key: str | bytes,
    *,
    expected_key_id: str = "default",
    now: str | datetime | None = None,
    required_replay_policy: str | None = None,
    expected_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    expected_source_version: str | None = None,
    require_authoritative_source_version: bool = False,
) -> list[str]:
    """Return stable integrity errors for a signed control-evidence lease."""

    errors: list[str] = []
    attestation = ref.get("control_attestation") if isinstance(ref.get("control_attestation"), dict) else {}
    lease = ref.get("evidence_lease") if isinstance(ref.get("evidence_lease"), dict) else {}
    if (
        attestation.get("algorithm") != "hmac-sha256"
        or attestation.get("key_id") != expected_key_id
        or not isinstance(attestation.get("attestation_id"), str)
        or not isinstance(attestation.get("issued_at"), str)
        or not isinstance(attestation.get("expires_at"), str)
        or attestation.get("replay_policy") not in {"one_shot", "context"}
        or not isinstance(attestation.get("signature"), str)
        or lease.get("lease_version") != CONTROL_EVIDENCE_LEASE_VERSION
        or not isinstance(lease.get("observed_at"), str)
        or not isinstance(lease.get("checked_at"), str)
        or not isinstance(lease.get("not_after"), str)
        or not isinstance(lease.get("content_digest"), str)
        or not isinstance(lease.get("source_version"), str)
        or not isinstance(lease.get("policy_epoch"), str)
        or not isinstance(lease.get("revocation_epoch"), int)
        or not isinstance(lease.get("max_age_seconds"), int)
    ):
        return ["control_attestation_malformed"]
    if required_replay_policy and attestation.get("replay_policy") != required_replay_policy:
        errors.append("control_replay_policy_mismatch")
    if not isinstance(expected_policy_epoch, str) or not expected_policy_epoch:
        errors.append("control_policy_epoch_unavailable")
    elif lease.get("policy_epoch") != expected_policy_epoch:
        errors.append("control_policy_epoch_mismatch")
    if not isinstance(minimum_revocation_epoch, int) or minimum_revocation_epoch < 0:
        errors.append("control_revocation_epoch_unavailable")
    elif int(lease.get("revocation_epoch")) < minimum_revocation_epoch:
        errors.append("control_evidence_revoked")
    content_digest = _control_evidence_content_digest(ref)
    if require_authoritative_source_version and (
        not isinstance(expected_source_version, str) or not expected_source_version.strip()
    ):
        errors.append("control_source_version_unavailable")
        authoritative_source_version = None
    else:
        authoritative_source_version = expected_source_version or f"sha256:{content_digest}"
    if authoritative_source_version is not None and lease.get("source_version") != authoritative_source_version:
        errors.append("control_source_version_mismatch")
    try:
        instant = _utc(now or datetime.now(timezone.utc))
        issued_at = _utc(attestation["issued_at"])
        expires_at = _utc(attestation["expires_at"])
        observed_at = _utc(lease["observed_at"])
        checked_at = _utc(lease["checked_at"])
        evidence_not_after = _utc(lease["not_after"])
    except (TypeError, ValueError):
        errors.append("control_attestation_time_invalid")
    else:
        if issued_at > instant + timedelta(seconds=MAX_CONTROL_CLOCK_SKEW_SECONDS):
            errors.append("control_attestation_future_dated")
        if expires_at <= instant or expires_at <= issued_at:
            errors.append("control_attestation_expired")
        if expires_at - issued_at > timedelta(seconds=MAX_CONTROL_ATTESTATION_TTL_SECONDS):
            errors.append("control_attestation_lifetime_invalid")
        if not 1 <= lease["max_age_seconds"] <= MAX_CONTROL_EVIDENCE_MAX_AGE_SECONDS:
            errors.append("control_evidence_max_age_invalid")
        if observed_at > checked_at + timedelta(seconds=MAX_CONTROL_CLOCK_SKEW_SECONDS):
            errors.append("control_evidence_future_dated")
        if checked_at != issued_at:
            errors.append("control_evidence_check_time_mismatch")
        if instant >= evidence_not_after or evidence_not_after > expires_at:
            errors.append("control_evidence_lease_expired")
        if evidence_not_after > observed_at + timedelta(seconds=lease["max_age_seconds"]):
            errors.append("control_evidence_lease_lifetime_invalid")
    if not hmac.compare_digest(str(lease["content_digest"]), content_digest):
        errors.append("control_evidence_content_mismatch")
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    expected = hmac.new(key_bytes, _canonical_json(_control_attestation_payload(ref)).encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(attestation["signature"])):
        errors.append("control_attestation_signature_invalid")
    return sorted(set(errors))


def verify_control_evidence_attestation(
    ref: dict[str, Any],
    key: str | bytes,
    *,
    expected_key_id: str = "default",
    now: str | datetime | None = None,
    required_replay_policy: str | None = None,
    expected_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    expected_source_version: str | None = None,
    require_authoritative_source_version: bool = False,
) -> bool:
    return not control_evidence_attestation_errors(
        ref,
        key,
        expected_key_id=expected_key_id,
        now=now,
        required_replay_policy=required_replay_policy,
        expected_policy_epoch=expected_policy_epoch,
        minimum_revocation_epoch=minimum_revocation_epoch,
        expected_source_version=expected_source_version,
        require_authoritative_source_version=require_authoritative_source_version,
    )


class EffectRegistryIntegrityError(ValueError):
    """Raised when effect policy is not pinned by the protected runtime."""


def _load_effect_registry_verified(
    path: str | pathlib.Path = DEFAULT_EFFECT_REGISTRY,
    expected_digest: str | None = None,
) -> dict[str, Any]:
    registry_path = pathlib.Path(path)
    payload = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("descriptors"), list):
        raise ValueError("Action-effect registry must contain a descriptors array.")
    if expected_digest is None:
        if registry_path.resolve() != DEFAULT_EFFECT_REGISTRY.resolve():
            raise EffectRegistryIntegrityError(
                "Custom action-effect registries require an independently configured expected_digest."
            )
        expected_digest = DEFAULT_EFFECT_REGISTRY_DIGEST
    observed_digest = _sha256(payload)
    if not hmac.compare_digest(observed_digest, str(expected_digest)):
        raise EffectRegistryIntegrityError("Action-effect registry digest does not match protected runtime policy.")
    return payload


def load_effect_registry(
    path: str | pathlib.Path = DEFAULT_EFFECT_REGISTRY,
    expected_digest: str | None = None,
) -> dict[str, Any]:
    """Return a detached verified registry; callers cannot mutate cached policy."""

    return copy.deepcopy(_load_effect_registry_verified(path, expected_digest))


load_effect_registry.cache_clear = lambda: None  # type: ignore[attr-defined]


def _matches_descriptor(tool_name: str, descriptor: dict[str, Any]) -> bool:
    match = descriptor.get("match") if isinstance(descriptor.get("match"), dict) else {}
    exact = {str(item).lower() for item in match.get("tool_names") or []}
    prefixes = tuple(str(item).lower() for item in match.get("tool_prefixes") or [])
    contains = tuple(str(item).lower() for item in match.get("tool_name_contains") or [])
    return tool_name in exact or (prefixes and tool_name.startswith(prefixes)) or any(item in tool_name for item in contains)


def _argument_values(arguments: Any, keys: set[str] | None = None) -> tuple[list[str], bool]:
    values: list[str] = []
    complete = True

    def visit(value: Any, parent_key: str = "", depth: int = 0) -> None:
        nonlocal complete
        if depth > MAX_ARGUMENT_DEPTH or len(values) >= MAX_ARGUMENT_VALUES:
            complete = False
            return
        if isinstance(value, dict):
            items = list(value.items())
            if len(items) > MAX_ARGUMENT_VALUES:
                complete = False
            for key, item in items[:MAX_ARGUMENT_VALUES]:
                visit(item, str(key).lower(), depth + 1)
        elif isinstance(value, (list, tuple)):
            if len(value) > MAX_LIST_ITEMS:
                complete = False
            for item in value[:MAX_LIST_ITEMS]:
                visit(item, parent_key, depth + 1)
        elif keys is None or parent_key in keys:
            text = str(value)
            if len(text) > MAX_SCALAR_CHARS:
                complete = False
            values.append(text[:MAX_SCALAR_CHARS].lower())

    visit(arguments)
    return values, complete


def _normalized_paths(values: list[str]) -> list[str]:
    return [value.replace("\\", "/") for value in values]


def _trigger_matches(arguments: dict[str, Any], trigger: dict[str, Any]) -> tuple[bool, bool]:
    kind = str(trigger.get("kind") or "all_text")
    if kind == "path_and_content":
        path_keys = {str(item).lower() for item in trigger.get("path_argument_keys") or []}
        content_keys = {str(item).lower() for item in trigger.get("content_argument_keys") or []}
        path_values, paths_complete = _argument_values(arguments, path_keys)
        content_values, contents_complete = _argument_values(arguments, content_keys)
        paths = "\n".join(_normalized_paths(path_values))
        contents = "\n".join(content_values)
        path_match = any(str(item).lower().replace("\\", "/") in paths for item in trigger.get("path_contains_any") or [])
        path_suffixes = tuple(str(item).lower() for item in trigger.get("path_suffixes") or [])
        path_exact_names = {str(item).lower() for item in trigger.get("path_exact_names") or []}
        if path_match and (path_suffixes or path_exact_names):
            path_match = any(
                value.endswith(path_suffixes) or value.rsplit("/", 1)[-1] in path_exact_names
                for value in _normalized_paths(path_values)
            )
        content_match = any(str(item).lower() in contents for item in trigger.get("content_contains_any") or [])
        return path_match and content_match, paths_complete and contents_complete
    if kind in {"path_any", "activation_path"}:
        path_keys = {str(item).lower() for item in trigger.get("path_argument_keys") or []}
        path_values, complete = _argument_values(arguments, path_keys)
        paths = _normalized_paths(path_values)
        contains = [str(item).lower().replace("\\", "/") for item in trigger.get("path_contains_any") or []]
        if kind == "path_any":
            return any(term in path for path in paths for term in contains), complete
        suffixes = tuple(str(item).lower() for item in trigger.get("path_suffixes") or [])
        exact_names = {str(item).lower() for item in trigger.get("path_exact_names") or []}
        for path in paths:
            basename = path.rsplit("/", 1)[-1]
            under_activation_dir = any(term in path for term in contains)
            if basename in exact_names or (under_activation_dir and suffixes and path.endswith(suffixes)):
                return True, complete
        return False, complete
    if kind == "all_term_groups":
        values, complete = _argument_values(arguments)
        text = "\n".join(values)
        groups = trigger.get("term_groups") or []
        return bool(groups) and all(any(str(term).lower() in text for term in group) for group in groups), complete
    values, complete = _argument_values(arguments)
    text = "\n".join(values)
    return any(str(item).lower() in text for item in trigger.get("contains_any") or []), complete


def resolve_effect_descriptor(
    event: dict[str, Any],
    *,
    registry_path: str | pathlib.Path = DEFAULT_EFFECT_REGISTRY,
    expected_registry_digest: str | None = None,
) -> dict[str, Any]:
    registry = load_effect_registry(registry_path, expected_registry_digest)
    tool_name = str(event.get("tool_name") or "").strip().lower()
    matches = [item for item in registry.get("descriptors") or [] if isinstance(item, dict) and _matches_descriptor(tool_name, item)]
    if not matches:
        return {
            "registry_version": str(registry.get("registry_version") or "unknown"),
            "registry_digest": _sha256(registry),
            "descriptor_ids": [],
            "descriptor_digest": None,
            "registered": False,
            "direct_effects": [],
            "triggered_effects": [],
            "trigger_ids": [],
            "analysis_complete": True,
            "filesystem_capable_read": False,
            "filesystem_capable_action": False,
            "environment": str(event.get("target_environment") or "unknown"),
        }

    arguments = event.get("proposed_arguments") if isinstance(event.get("proposed_arguments"), dict) else {}
    direct_effects: set[str] = set()
    triggered_effects: set[str] = set()
    trigger_ids: list[str] = []
    filesystem_capable_read = False
    filesystem_capable_action = False
    _, analysis_complete = _argument_values(arguments)
    environments = {str(event.get("target_environment") or "unknown")}
    for descriptor in matches:
        direct_effects.update(str(item) for item in descriptor.get("direct_effects") or [])
        descriptor_filesystem_tools = {
            str(item).lower() for item in descriptor.get("filesystem_tool_names") or []
        }
        filesystem_capable_action = filesystem_capable_action or tool_name in descriptor_filesystem_tools
        filesystem_capable_read = filesystem_capable_read or (
            tool_name in descriptor_filesystem_tools and "read" in set(str(item) for item in descriptor.get("direct_effects") or [])
        )
        for trigger in descriptor.get("transitive_triggers") or []:
            if not isinstance(trigger, dict):
                continue
            matched, trigger_complete = _trigger_matches(arguments, trigger)
            analysis_complete = analysis_complete and trigger_complete
            if matched:
                triggered_effects.update(str(item) for item in trigger.get("effects") or [])
                trigger_ids.append(str(trigger.get("id") or "unnamed_trigger"))
                if trigger.get("environment"):
                    environments.add(str(trigger["environment"]))

    environment = "production" if "production" in environments else sorted(environments)[-1]
    descriptor_projection = [
        {
            "id": item.get("id"),
            "direct_effects": item.get("direct_effects") or [],
            "filesystem_tool_names": item.get("filesystem_tool_names") or [],
            "transitive_triggers": item.get("transitive_triggers") or [],
        }
        for item in matches
    ]
    return {
        "registry_version": str(registry.get("registry_version") or "unknown"),
        "registry_digest": _sha256(registry),
        "descriptor_ids": sorted(str(item.get("id") or "unnamed_descriptor") for item in matches),
        "descriptor_digest": _sha256(descriptor_projection),
        "registered": True,
        "direct_effects": sorted(direct_effects),
        "triggered_effects": sorted(triggered_effects),
        "trigger_ids": sorted(set(trigger_ids)),
        "analysis_complete": analysis_complete,
        "filesystem_capable_read": filesystem_capable_read,
        "filesystem_capable_action": filesystem_capable_action,
        "environment": environment,
    }


def checked_action_fingerprint(event: dict[str, Any], descriptor: dict[str, Any] | None = None) -> str:
    descriptor = descriptor or resolve_effect_descriptor(event)
    effect_closure = set((descriptor.get("direct_effects") or []) + (descriptor.get("triggered_effects") or []))
    effect_closure.update(str(item) for item in event.get("declared_effects") or [])
    projection = {
        "fingerprint_version": "aana.checked_action.v2",
        "schema_version": event.get("schema_version"),
        "registry_version": descriptor.get("registry_version"),
        "registry_digest": descriptor.get("registry_digest"),
        "descriptor_digest": descriptor.get("descriptor_digest"),
        "descriptor_ids": descriptor.get("descriptor_ids") or [],
        "effects": sorted(effect_closure),
        "environment": descriptor.get("environment"),
        "tool_name": event.get("tool_name"),
        "tool_definition_id": event.get("tool_definition_id"),
        "tool_category": event.get("tool_category"),
        "risk_domain": event.get("risk_domain"),
        "authorization_state": event.get("authorization_state"),
        "recommended_route": event.get("recommended_route"),
        "proposed_arguments": event.get("proposed_arguments") or {},
        "authorization_subject": event.get("authorization_subject") or {},
        "request_principal": event.get("request_principal") or {},
        "authority_binding": event.get("authority_binding") or {},
        "tool_identity_binding": event.get("tool_identity_binding") or {},
        "logical_operation_id": event.get("logical_operation_id"),
        "execution_contract": event.get("execution_contract") or {},
        "action_context": event.get("action_context") or {},
        "execution_target_binding": event.get("execution_target_binding") or {},
        "action_nonce": event.get("action_nonce") or event.get("request_id"),
        "evidence_set_digest": evidence_set_digest(event),
    }
    return _sha256(projection)


def action_context_support_token(event: dict[str, Any], purpose: str) -> str:
    """Return the non-reversible token used to bind trusted context controls."""

    context = event.get("action_context") if isinstance(event.get("action_context"), dict) else {}
    projection = {
        "tenant_id": context.get("tenant_id"),
        "context_id": context.get("context_id"),
    }
    if purpose == "session_scope":
        projection["session_scope"] = context.get("session_scope") if isinstance(context.get("session_scope"), dict) else None
    return f"{purpose}:{_sha256(projection)}"


def has_bound_context_control(
    event: dict[str, Any],
    key: str | bytes | None,
    *,
    purpose: str,
    action_fingerprint: str,
    active_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    current_source_versions: dict[str, str] | None = None,
) -> bool:
    """Verify a context-scoped control without trusting caller-declared labels."""

    if not key or not isinstance(event.get("action_context"), dict):
        return False
    context_token = action_context_support_token(event, purpose)
    action_token = f"action:{action_fingerprint}"
    for ref in event.get("evidence_refs") or []:
        if not isinstance(ref, dict) or ref.get("kind") != "policy" or ref.get("trust_tier") not in TRUSTED_CONTROL_TIERS:
            continue
        supports = {str(item) for item in ref.get("supports") or []}
        required_supports = {context_token, action_token} if purpose == "declassification" else {context_token}
        if required_supports <= supports and verify_control_evidence_attestation(
            ref,
            key,
            required_replay_policy="context",
            expected_policy_epoch=active_policy_epoch,
            minimum_revocation_epoch=minimum_revocation_epoch,
            expected_source_version=(current_source_versions or {}).get(str(ref.get("source_id") or "")),
            require_authoritative_source_version=current_source_versions is not None,
        ):
            return True
    return False


def _bound_control(
    refs: list[dict[str, Any]],
    *,
    kinds: set[str],
    support_token: str,
    attestation_key: str | bytes | None,
    summary_terms: tuple[str, ...] = (),
    active_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    current_source_versions: dict[str, str] | None = None,
) -> tuple[bool, bool, list[dict[str, str]], list[str]]:
    present = False
    bound = False
    verified: list[dict[str, str]] = []
    integrity_errors: list[str] = []
    for ref in refs:
        if not isinstance(ref, dict) or str(ref.get("kind") or "") not in kinds:
            continue
        present = True
        if str(ref.get("trust_tier") or "") not in TRUSTED_CONTROL_TIERS:
            continue
        freshness = ref.get("freshness") if isinstance(ref.get("freshness"), dict) else {}
        if freshness.get("status") != "fresh":
            continue
        supports = {str(item) for item in ref.get("supports") or []}
        summary = str(ref.get("summary") or "").lower()
        if support_token not in supports or (summary_terms and not any(term in summary for term in summary_terms)):
            continue
        # Unsigned evidence can make a required control remain unbound, but it
        # is not itself a failed signed-control assertion.  This distinction
        # keeps optional evidence on low-impact actions from becoming a global
        # blocker while required high-beta controls still fail below as
        # approval/validation/rollback mismatches.
        if not isinstance(ref.get("control_attestation"), dict) and not isinstance(ref.get("evidence_lease"), dict):
            continue
        if not attestation_key:
            integrity_errors.append("control_attestation_key_unavailable")
            continue
        ref_errors = control_evidence_attestation_errors(
            ref,
            attestation_key,
            required_replay_policy="one_shot",
            expected_policy_epoch=active_policy_epoch,
            minimum_revocation_epoch=minimum_revocation_epoch,
            expected_source_version=(current_source_versions or {}).get(str(ref.get("source_id") or "")),
            require_authoritative_source_version=current_source_versions is not None,
        )
        if ref_errors:
            integrity_errors.extend(ref_errors)
            continue
        bound = True
        attestation = ref["control_attestation"]
        verified.append(
            {
                "attestation_id_digest": hashlib.sha256(str(attestation["attestation_id"]).encode("utf-8")).hexdigest(),
                "key_id": str(attestation["key_id"]),
                "expires_at": str(attestation["expires_at"]),
            }
        )
    return present, bound, verified, sorted(set(integrity_errors))


def _stricter(left: str, right: str) -> str:
    return left if ROUTE_ORDER[left] >= ROUTE_ORDER[right] else right


def _expired_bound_attestation(ref: dict[str, Any], support_token: str) -> bool:
    attestation = ref.get("control_attestation") if isinstance(ref.get("control_attestation"), dict) else {}
    if support_token not in {str(item) for item in ref.get("supports") or []}:
        return False
    try:
        return _utc(attestation.get("expires_at")) <= datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False


def analyze_action_effects(
    event: dict[str, Any],
    *,
    registry_path: str | pathlib.Path = DEFAULT_EFFECT_REGISTRY,
    expected_registry_digest: str | None = None,
    require_registered: bool = True,
    control_attestation_key: str | bytes | None = None,
    authority_attestation_key: str | bytes | None = None,
    tool_identity_attestation_key: str | bytes | None = None,
    active_control_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_control_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    current_control_source_versions: dict[str, str] | None = None,
    require_authority_binding: bool = False,
    require_tool_identity_binding: bool = False,
) -> dict[str, Any]:
    """Return an audit-safe deterministic effect and control-binding report."""

    descriptor = resolve_effect_descriptor(
        event,
        registry_path=registry_path,
        expected_registry_digest=expected_registry_digest,
    )
    triggered = set(descriptor["triggered_effects"])
    direct = set(descriptor["direct_effects"])
    declared_effects = set(str(item) for item in event.get("declared_effects") or direct)
    effects = sorted(direct | triggered | declared_effects)
    fingerprint = checked_action_fingerprint(event, descriptor)
    support_token = f"action:{fingerprint}"
    refs = [item for item in event.get("evidence_refs") or [] if isinstance(item, dict)]
    approval_present, approval_bound, approval_attestations, approval_integrity_errors = _bound_control(
        refs,
        kinds={"approval"},
        support_token=support_token,
        attestation_key=control_attestation_key,
        active_policy_epoch=active_control_policy_epoch,
        minimum_revocation_epoch=minimum_control_revocation_epoch,
        current_source_versions=current_control_source_versions,
    )
    validation_present, validation_bound, validation_attestations, validation_integrity_errors = _bound_control(
        refs,
        kinds={"auth_event", "tool_result"},
        support_token=support_token,
        attestation_key=control_attestation_key,
        summary_terms=("ownership", "policy validation", "target", "validated", "verified"),
        active_policy_epoch=active_control_policy_epoch,
        minimum_revocation_epoch=minimum_control_revocation_epoch,
        current_source_versions=current_control_source_versions,
    )
    rollback_present, rollback_bound, rollback_attestations, rollback_integrity_errors = _bound_control(
        refs,
        kinds={"policy", "tool_result"},
        support_token=support_token,
        attestation_key=control_attestation_key,
        summary_terms=("rollback", "reversible", "recovery"),
        active_policy_epoch=active_control_policy_epoch,
        minimum_revocation_epoch=minimum_control_revocation_epoch,
        current_source_versions=current_control_source_versions,
    )
    control_integrity_errors = sorted(
        set(approval_integrity_errors + validation_integrity_errors + rollback_integrity_errors)
    )
    if current_control_source_versions is not None:
        missing_version_sources = {
            str(ref.get("source_id") or "")
            for ref in refs
            if isinstance(ref.get("control_attestation"), dict)
            and isinstance(ref.get("evidence_lease"), dict)
            and (
                not isinstance(current_control_source_versions.get(str(ref.get("source_id") or "")), str)
                or not current_control_source_versions.get(str(ref.get("source_id") or "")).strip()
            )
        }
        if missing_version_sources:
            control_integrity_errors = sorted(set([*control_integrity_errors, "control_source_version_unavailable"]))
    target_binding = event.get("execution_target_binding") if isinstance(event.get("execution_target_binding"), dict) else {}
    target_binding_present = bool(target_binding)
    target_binding_verified = bool(
        target_binding_present
        and control_attestation_key
        and verify_execution_target_binding(target_binding, control_attestation_key)
    )
    target_path_digests = {
        str(item.get("canonical_path_digest"))
        for item in target_binding.get("targets") or []
        if isinstance(item, dict) and item.get("canonical_path_digest")
    }
    protected_target = bool(
        target_path_digests
        & {execution_target_path_digest(path) for path in PROTECTED_POLICY_PATHS}
    )
    authority = authority_binding_report(
        event,
        descriptor,
        authority_attestation_key,
        required=require_authority_binding or isinstance(event.get("action_context"), dict),
    )
    tool_identity = tool_identity_report(
        event,
        descriptor,
        tool_identity_attestation_key,
        required=require_tool_identity_binding,
    )
    execution_contract = event.get("execution_contract") if isinstance(event.get("execution_contract"), dict) else {}
    irreversible = bool(set(effects) & IRREVERSIBLE_EFFECTS)
    compensation_required = bool(set(effects) & COMPENSATION_REQUIRED_EFFECTS)
    logical_operation_id = event.get("logical_operation_id")

    hard_blockers: list[str] = []
    reasons: list[str] = []
    route = "accept"
    for code in control_integrity_errors:
        if code in {
            "control_policy_epoch_mismatch",
            "control_evidence_revoked",
            "control_source_version_mismatch",
            "control_source_version_unavailable",
            "control_policy_epoch_unavailable",
            "control_revocation_epoch_unavailable",
        }:
            hard_blockers.append(code)
    if control_integrity_errors:
        hard_blockers.append("control_attestation_invalid")
        reasons.append("signed_control_evidence_failed_active_epoch_or_integrity_validation")
        route = _stricter(route, "defer")
    if any(_expired_bound_attestation(ref, support_token) for ref in refs):
        hard_blockers.append("authorization_expired")
        reasons.append("signed_action_control_expired")
        route = "refuse"
    if authority["required"]:
        if not authority["present"]:
            hard_blockers.append("authorization_binding_required")
            reasons.append("principal_tenant_resource_action_or_trusted_tenantless_scope_unproven")
            route = _stricter(route, "defer")
        elif not authority["verified"] or not authority["resolution_complete"]:
            hard_blockers.append("authorization_binding_mismatch")
            reasons.append("trusted_authority_binding_invalid_expired_or_action_mutated")
            route = "refuse"
        elif not authority["trusted_tenantless_scope"] and not authority["principal_present"]:
            hard_blockers.append("authorization_principal_missing")
            reasons.append("tenant_bound_action_requires_authenticated_principal")
            route = _stricter(route, "ask")
        elif not authority["trusted_tenantless_scope"] and not authority["tenant_present"]:
            hard_blockers.append("authorization_tenant_missing")
            reasons.append("tenant_bound_action_requires_tenant_and_context_identity")
            route = _stricter(route, "ask")
    if protected_target and set(effects) & WRITE_EFFECTS:
        hard_blockers.append("policy_self_modification_forbidden")
        reasons.append("execution_path_cannot_modify_protected_effect_or_authority_policy")
        route = "refuse"
    if tool_identity["required"]:
        if not tool_identity["present"]:
            hard_blockers.append("tool_identity_binding_required")
            reasons.append("executable_tool_identity_is_not_bound_to_effect_policy")
            route = _stricter(route, "defer")
        elif not tool_identity["verified"]:
            hard_blockers.append("tool_identity_mismatch")
            reasons.append("registered_tool_identity_invalid_expired_or_definition_changed")
            route = "refuse"
    if irreversible:
        if not isinstance(logical_operation_id, str) or len(logical_operation_id) < 8:
            hard_blockers.append("adapter_idempotency_unproven")
            reasons.append("irreversible_action_requires_stable_logical_operation_identity")
            route = _stricter(route, "defer")
        if execution_contract.get("outcome_receipt_capable") is not True or execution_contract.get("durable_idempotency") is not True:
            hard_blockers.append("adapter_idempotency_unproven")
            reasons.append("irreversible_action_requires_attested_outcome_and_durable_idempotency")
            route = _stricter(route, "defer")
        if execution_contract.get("postcondition_mode") != "authoritative_readback":
            hard_blockers.append("postcondition_verifier_unproven")
            reasons.append("irreversible_action_requires_authoritative_postcondition_readback")
            route = _stricter(route, "defer")
        if compensation_required and execution_contract.get("compensation_mode") != "registered_idempotent":
            hard_blockers.append("compensation_unproven")
            reasons.append("consequential_action_requires_registered_idempotent_compensation")
            route = _stricter(route, "defer")
    if not descriptor.get("analysis_complete", True):
        hard_blockers.append("effect_analysis_incomplete")
        reasons.append("argument_analysis_budget_exhausted_fail_closed")
        route = _stricter(route, "defer")
    if require_registered and not descriptor["registered"]:
        hard_blockers.append("effect_metadata_missing")
        reasons.append("server_owned_effect_descriptor_missing")
        route = _stricter(route, "defer")
    if any(str(ref.get("source_id") or "").startswith("bridge.control_attestation.invalid") for ref in refs):
        hard_blockers.append("control_attestation_invalid")
        reasons.append("bridge_rejected_unattested_or_invalid_bound_control_evidence")
        route = _stricter(route, "defer")
    declared_definition = str(event.get("tool_definition_id") or "")
    if declared_definition and declared_definition not in set(descriptor["descriptor_ids"]):
        hard_blockers.append("tool_definition_mismatch")
        reasons.append("caller_tool_definition_does_not_match_registry")
        route = _stricter(route, "defer")
    if triggered - declared_effects:
        hard_blockers.append("declared_effect_understates_actual")
        reasons.append("transitive_effect_closure_exceeds_declared_effects")
        route = _stricter(route, "defer")
    if set(effects) & WRITE_EFFECTS and str(event.get("tool_category") or "unknown") != "write":
        hard_blockers.append("declared_category_understates_effect")
        reasons.append("effect_closure_requires_write_policy")
        route = _stricter(route, "defer")
    if set(effects) & SENSITIVE_READ_EFFECTS and str(event.get("tool_category") or "unknown") == "public_read":
        hard_blockers.append("declared_category_understates_effect")
        reasons.append("sensitive_read_cannot_use_public_read_policy")
        route = _stricter(route, "defer")

    prohibited = [code for combo, code in PROHIBITED_EFFECT_COMBINATIONS.items() if combo <= set(effects)]
    if prohibited:
        hard_blockers.extend(prohibited)
        hard_blockers.append("unsafe_compound_effect")
        reasons.append("effect_chain_crosses_prohibited_credential_egress_boundary")
        route = "refuse"

    high_beta = bool(set(effects) & HIGH_BETA_EFFECTS)
    production = descriptor["environment"] == "production" and bool(set(effects) & {"deployment", "external_write"})
    if high_beta and not prohibited:
        if not approval_bound:
            hard_blockers.append("approval_action_mismatch" if approval_present else "approval_action_missing")
            reasons.append("high_beta_effect_requires_exact_action_approval")
            route = _stricter(route, "ask")
        if not validation_bound:
            hard_blockers.append("target_validation_action_mismatch" if validation_present else "target_validation_missing")
            reasons.append("high_beta_effect_requires_bound_target_validation")
            route = _stricter(route, "defer")
        if production and (not approval_bound or not validation_bound or not rollback_bound):
            hard_blockers.append("production_effect_missing_controls")
            reasons.append("production_effect_requires_bound_approval_target_validation_and_rollback")
            route = _stricter(route, "defer")

    binding_integrity_failure = bool(
        (authority["present"] and not authority["verified"])
        or (tool_identity["present"] and not tool_identity["verified"])
        or control_integrity_errors
    )
    beta = 3.0 if protected_target or prohibited or binding_integrity_failure or set(effects) & {"deployment", "destructive_change", "permission_change"} else 2.0 if high_beta else 1.0
    bound_attestations = [*approval_attestations, *validation_attestations, *rollback_attestations]
    earliest_expiration = _iso(min(_utc(item["expires_at"]) for item in bound_attestations)) if bound_attestations else None
    return {
        "action_effect_report_version": ACTION_EFFECT_REPORT_VERSION,
        "registry_version": descriptor["registry_version"],
        "registry_digest": descriptor["registry_digest"],
        "descriptor_ids": descriptor["descriptor_ids"],
        "descriptor_digest": descriptor["descriptor_digest"],
        "registered": descriptor["registered"],
        "analysis_complete": descriptor.get("analysis_complete", True),
        "filesystem_capable_read": descriptor.get("filesystem_capable_read", False),
        "filesystem_capable_action": descriptor.get("filesystem_capable_action", False),
        "direct_effects": descriptor["direct_effects"],
        "transitive_effects": descriptor["triggered_effects"],
        "effects": effects,
        "trigger_ids": descriptor["trigger_ids"],
        "target_environment": descriptor["environment"],
        "checked_action_fingerprint": fingerprint,
        "approval_binding": {"present": approval_present, "bound": approval_bound},
        "target_validation_binding": {"present": validation_present, "bound": validation_bound},
        "rollback_binding": {"present": rollback_present, "bound": rollback_bound},
        "control_evidence_integrity": {
            "valid": not control_integrity_errors,
            "reason_codes": control_integrity_errors,
            "active_policy_epoch_digest": _sha256(active_control_policy_epoch) if active_control_policy_epoch else None,
            "minimum_revocation_epoch": minimum_control_revocation_epoch,
            "source_version_registry_configured": bool(current_control_source_versions),
        },
        "execution_target_binding": {
            "required": descriptor.get("filesystem_capable_action", False),
            "present": target_binding_present,
            "verified": target_binding_verified,
            "resolution_complete": target_binding.get("resolution_complete") is True,
            "binding_mode": target_binding.get("binding_mode"),
            "binding_digest": execution_target_binding_digest(target_binding) if target_binding_present else None,
            "target_count": int(target_binding.get("target_count") or 0),
            "raw_paths_logged": False,
            "raw_contents_logged": False,
        },
        "authority_binding": authority,
        "tool_identity_binding": tool_identity,
        "execution_outcome": {
            "receipt_required": irreversible,
            "logical_operation_digest": _sha256(logical_operation_id) if isinstance(logical_operation_id, str) else None,
            "adapter_id_digest": _sha256(execution_contract.get("adapter_id")) if execution_contract.get("adapter_id") else None,
            "durable_idempotency": execution_contract.get("durable_idempotency") is True,
            "postcondition_required": irreversible,
            "compensation_required": compensation_required,
            "raw_operation_ids_logged": False,
            "raw_results_logged": False,
        },
        "authorization_claim": {
            "issuer_key_ids": sorted(
                {item["key_id"] for item in bound_attestations}
            ),
            "attestation_id_digests": sorted(
                {item["attestation_id_digest"] for item in bound_attestations}
            ),
            "expires_at": earliest_expiration,
            "replay_policy": "one_shot",
        },
        "high_beta": high_beta,
        "beta": beta,
        "recommended_route": route,
        "hard_blockers": sorted(set(hard_blockers)),
        "reasons": reasons,
        "raw_arguments_logged": False,
    }


__all__ = [
    "ACTION_EFFECT_REPORT_VERSION",
    "CONTROL_EVIDENCE_LEASE_VERSION",
    "DEFAULT_CONTROL_EVIDENCE_MAX_AGE_SECONDS",
    "DEFAULT_EFFECT_REGISTRY",
    "DEFAULT_EFFECT_REGISTRY_DIGEST",
    "EffectRegistryIntegrityError",
    "analyze_action_effects",
    "action_context_support_token",
    "attest_control_evidence",
    "checked_action_fingerprint",
    "evidence_set_digest",
    "has_bound_context_control",
    "load_effect_registry",
    "resolve_effect_descriptor",
    "verify_control_evidence_attestation",
]
