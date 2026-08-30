"""Attested post-execution outcomes for consequential AANA grants."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime, timezone
from typing import Any


EXECUTION_OUTCOME_RECEIPT_VERSION = "aana.execution_outcome_receipt.v1"
EFFECT_STATES = {"none", "complete", "partial", "unknown"}
POSTCONDITION_STATES = {"not_required", "passed", "failed", "unknown"}
COMPENSATION_STATES = {"not_required", "not_attempted", "pending", "succeeded", "failed", "unknown"}
RESIDUAL_EFFECT_STATES = {"none", "present", "unknown"}
OUTCOME_TERMINAL_STATUSES = frozenset({"succeeded", "failed_before_effect", "compensated"})
OUTCOME_QUARANTINE_STATUSES = frozenset({"reconciliation_required", "compensation_failed"})


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, default=str)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def grant_token_digest(grant_token: str) -> str:
    return hashlib.sha256(str(grant_token).encode("utf-8")).hexdigest()


def _utc(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Outcome receipt timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: str | datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _signed_payload(receipt: dict[str, Any]) -> dict[str, Any]:
    payload = dict(receipt)
    attestation = dict(payload.get("adapter_attestation") or {})
    attestation.pop("signature", None)
    payload["adapter_attestation"] = attestation
    return payload


def attest_execution_outcome_receipt(
    *,
    grant_token: str | None = None,
    grant_digest: str | None = None,
    action_fingerprint: str,
    logical_operation_digest: str,
    adapter_id: str,
    idempotency_key_digest: str,
    effect_state: str,
    postcondition_state: str,
    compensation_state: str,
    residual_effect_state: str,
    evidence_digest: str,
    key: str | bytes,
    key_id: str = "execution-adapter.default",
    sequence: int = 1,
    phase: str = "invoke",
    provider_operation_digest: str | None = None,
    observed_at: str | datetime | None = None,
) -> dict[str, Any]:
    """Build a digest-only receipt signed by a trusted executor adapter."""

    if (grant_token is None) == (grant_digest is None):
        raise ValueError("Provide exactly one of grant_token or grant_digest.")
    resolved_grant_digest = grant_token_digest(grant_token) if grant_token is not None else str(grant_digest)

    receipt = {
        "schema_version": EXECUTION_OUTCOME_RECEIPT_VERSION,
        "sequence": int(sequence),
        "phase": str(phase),
        "adapter_id": str(adapter_id),
        "grant_digest": resolved_grant_digest,
        "action_fingerprint": str(action_fingerprint),
        "logical_operation_digest": str(logical_operation_digest),
        "idempotency_key_digest": str(idempotency_key_digest),
        "provider_operation_digest": provider_operation_digest,
        "effect_state": str(effect_state),
        "postcondition_state": str(postcondition_state),
        "compensation_state": str(compensation_state),
        "residual_effect_state": str(residual_effect_state),
        "evidence_digest": str(evidence_digest),
        "observed_at": _iso(observed_at or datetime.now(timezone.utc)),
        "raw_results_logged": False,
        "adapter_attestation": {
            "algorithm": "hmac-sha256",
            "key_id": str(key_id),
        },
    }
    validate_execution_outcome_receipt(receipt, require_signature=False)
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    receipt["adapter_attestation"]["signature"] = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(receipt)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return receipt


def validate_execution_outcome_receipt(receipt: dict[str, Any], *, require_signature: bool = True) -> None:
    if receipt.get("schema_version") != EXECUTION_OUTCOME_RECEIPT_VERSION:
        raise ValueError("Unsupported execution outcome receipt version.")
    if type(receipt.get("sequence")) is not int or receipt["sequence"] < 1:
        raise ValueError("Outcome receipt sequence must be positive.")
    if receipt.get("phase") not in {"preinvoke", "invoke", "postcondition", "compensation", "reconciliation"}:
        raise ValueError("Unsupported outcome receipt phase.")
    if receipt.get("effect_state") not in EFFECT_STATES:
        raise ValueError("Unsupported effect_state.")
    if receipt.get("postcondition_state") not in POSTCONDITION_STATES:
        raise ValueError("Unsupported postcondition_state.")
    if receipt.get("compensation_state") not in COMPENSATION_STATES:
        raise ValueError("Unsupported compensation_state.")
    if receipt.get("residual_effect_state") not in RESIDUAL_EFFECT_STATES:
        raise ValueError("Unsupported residual_effect_state.")
    for field in (
        "grant_digest",
        "action_fingerprint",
        "logical_operation_digest",
        "idempotency_key_digest",
        "evidence_digest",
    ):
        value = receipt.get(field)
        if not isinstance(value, str) or len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
            raise ValueError(f"{field} must be a SHA-256 hex digest.")
    provider_digest = receipt.get("provider_operation_digest")
    if provider_digest is not None and (
        not isinstance(provider_digest, str)
        or len(provider_digest) != 64
        or any(character not in "0123456789abcdef" for character in provider_digest)
    ):
        raise ValueError("provider_operation_digest must be null or a SHA-256 hex digest.")
    if not isinstance(receipt.get("adapter_id"), str) or not receipt["adapter_id"]:
        raise ValueError("adapter_id is required.")
    _utc(receipt.get("observed_at"))
    if receipt.get("raw_results_logged") is not False:
        raise ValueError("Outcome receipts must not log raw results.")
    attestation = receipt.get("adapter_attestation") if isinstance(receipt.get("adapter_attestation"), dict) else {}
    if attestation.get("algorithm") != "hmac-sha256" or not isinstance(attestation.get("key_id"), str):
        raise ValueError("Outcome receipt attestation metadata is invalid.")
    if require_signature and not isinstance(attestation.get("signature"), str):
        raise ValueError("Outcome receipt signature is required.")


def verify_execution_outcome_receipt(
    receipt: dict[str, Any],
    key: str | bytes,
    *,
    grant_token: str | None = None,
    grant_digest: str | None = None,
    action_fingerprint: str,
    logical_operation_digest: str,
    expected_adapter_id: str | None = None,
    expected_adapter_digest: str | None = None,
    expected_key_id: str | None = None,
    expected_idempotency_key_digest: str | None = None,
) -> bool:
    try:
        validate_execution_outcome_receipt(receipt)
    except (TypeError, ValueError):
        return False
    if (grant_token is None) == (grant_digest is None):
        return False
    resolved_grant_digest = grant_token_digest(grant_token) if grant_token is not None else str(grant_digest)
    if (
        receipt.get("grant_digest") != resolved_grant_digest
        or receipt.get("action_fingerprint") != action_fingerprint
        or receipt.get("logical_operation_digest") != logical_operation_digest
        or (expected_adapter_id is not None and receipt.get("adapter_id") != expected_adapter_id)
        or (
            expected_adapter_digest is not None
            and hashlib.sha256(str(receipt.get("adapter_id") or "").encode("utf-8")).hexdigest()
            != expected_adapter_digest
        )
        or (
            expected_key_id is not None
            and (receipt.get("adapter_attestation") or {}).get("key_id") != expected_key_id
        )
        or (
            expected_idempotency_key_digest is not None
            and receipt.get("idempotency_key_digest") != expected_idempotency_key_digest
        )
    ):
        return False
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    expected = hmac.new(
        key_bytes,
        _canonical_json(_signed_payload(receipt)).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, str(receipt["adapter_attestation"]["signature"]))


def execution_outcome_receipt_digest(receipt: dict[str, Any]) -> str:
    validate_execution_outcome_receipt(receipt)
    return _digest(receipt)


def derived_execution_status(receipt: dict[str, Any]) -> str:
    validate_execution_outcome_receipt(receipt)
    effect = receipt["effect_state"]
    postcondition = receipt["postcondition_state"]
    compensation = receipt["compensation_state"]
    residual = receipt["residual_effect_state"]
    if compensation == "failed":
        return "compensation_failed"
    if compensation == "succeeded":
        return "compensated" if residual == "none" else "compensation_failed"
    if compensation in {"pending", "unknown"}:
        return "reconciliation_required"
    if (
        effect == "none"
        and residual == "none"
        and postcondition in {"not_required", "passed"}
        and compensation in {"not_required", "not_attempted"}
    ):
        return "failed_before_effect"
    if (
        effect == "complete"
        and residual == "none"
        and postcondition in {"not_required", "passed"}
        and compensation in {"not_required", "not_attempted"}
    ):
        return "succeeded"
    return "reconciliation_required"


def execution_outcome_transition_state(receipt: dict[str, Any]) -> dict[str, Any]:
    """Return the digest-only receipt state needed for later reconciliation."""

    validate_execution_outcome_receipt(receipt)
    return {
        "sequence": int(receipt["sequence"]),
        "phase": str(receipt["phase"]),
        "adapter_id_digest": _digest(str(receipt["adapter_id"])),
        "idempotency_key_digest": str(receipt["idempotency_key_digest"]),
        "effect_state": str(receipt["effect_state"]),
        "postcondition_state": str(receipt["postcondition_state"]),
        "compensation_state": str(receipt["compensation_state"]),
        "residual_effect_state": str(receipt["residual_effect_state"]),
        "observed_at": _iso(receipt["observed_at"]),
        "status": derived_execution_status(receipt),
    }


def validate_execution_outcome_transition(previous: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    """Validate one authenticated, monotonic post-execution reconciliation step."""

    current = execution_outcome_transition_state(receipt)
    previous_sequence = int(previous.get("sequence") or 0)
    if current["sequence"] != previous_sequence + 1:
        raise ValueError("Outcome receipt sequence must advance by exactly one.")
    if current["phase"] not in {"postcondition", "compensation", "reconciliation"}:
        raise ValueError("A follow-up outcome receipt must be a reconciliation phase.")
    if current["adapter_id_digest"] != previous.get("adapter_id_digest"):
        raise ValueError("Outcome receipt adapter identity changed during reconciliation.")
    if current["idempotency_key_digest"] != previous.get("idempotency_key_digest"):
        raise ValueError("Outcome receipt idempotency identity changed during reconciliation.")
    if _utc(current["observed_at"]) < _utc(previous.get("observed_at")):
        raise ValueError("Outcome receipt observation time moved backwards.")

    allowed_effect_states = {
        "unknown": EFFECT_STATES,
        "none": {"none"},
        "partial": {"partial", "complete"},
        "complete": {"complete"},
    }
    allowed_postconditions = {
        "unknown": POSTCONDITION_STATES,
        "not_required": {"not_required"},
        "passed": {"passed"},
        "failed": {"failed", "passed"},
    }
    allowed_compensations = {
        "unknown": COMPENSATION_STATES,
        "not_required": {"not_required"},
        "not_attempted": {"not_attempted", "pending", "succeeded", "failed"},
        "pending": {"pending", "succeeded", "failed"},
        "succeeded": {"succeeded"},
        "failed": {"failed", "pending", "succeeded"},
    }
    allowed_residuals = {
        "unknown": RESIDUAL_EFFECT_STATES,
        "none": {"none"},
        "present": {"present", "none"},
    }
    transitions = (
        ("effect_state", allowed_effect_states),
        ("postcondition_state", allowed_postconditions),
        ("compensation_state", allowed_compensations),
        ("residual_effect_state", allowed_residuals),
    )
    for field, allowed in transitions:
        prior_value = str(previous.get(field) or "")
        if prior_value not in allowed or current[field] not in allowed[prior_value]:
            raise ValueError(f"Outcome receipt {field} transition is not monotonic.")
    return current


__all__ = [
    "EXECUTION_OUTCOME_RECEIPT_VERSION",
    "attest_execution_outcome_receipt",
    "derived_execution_status",
    "execution_outcome_transition_state",
    "execution_outcome_receipt_digest",
    "grant_token_digest",
    "OUTCOME_QUARANTINE_STATUSES",
    "OUTCOME_TERMINAL_STATUSES",
    "validate_execution_outcome_receipt",
    "validate_execution_outcome_transition",
    "verify_execution_outcome_receipt",
]
