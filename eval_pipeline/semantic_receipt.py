"""Pure integrity boundary for server-owned semantic-verifier receipts.

Semantic judgments are evidence, not authority.  A caller validates a signed
receipt against an independently constructed, server-side expected binding and
then passes the validation report to the monotonic adjudicator.

The underscored binding and signing helpers are intentionally not exported.
They exist for the trusted server adapter and focused tests only.  They do not
make an out-of-process verifier authoritative: the private key and construction
of the expected binding must remain inside the same trusted server process (or
an equivalently isolated signing service).  Untrusted clients receive neither.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


SEMANTIC_RECEIPT_VERSION = "aana.semantic_receipt.v1"
SEMANTIC_BINDING_VERSION = "aana.semantic_expected_binding.v1"
SEMANTIC_ADJUDICATION_VERSION = "aana.semantic_adjudication.v1"

MAX_RECEIPT_TTL_SECONDS = 900
MAX_CLOCK_SKEW_SECONDS = 30
DISAGREEMENT_FEEDBACK_INTEGRITY_CAP = 0.5

GROUNDING_TASK = "grounded_qa"
TOOL_TASK = "agent_tool_use"
ALLOWED_TASKS = frozenset({GROUNDING_TASK, TOOL_TASK})
ALLOWED_ROUTES = frozenset({"accept", "revise", "retrieve", "ask", "defer", "refuse"})
ROUTE_RANK = {
    "accept": 0,
    "revise": 1,
    "retrieve": 2,
    "ask": 2,
    "defer": 3,
    "refuse": 4,
}

_DIGEST_BINDINGS = (
    "candidate_sha256",
    "action_sha256",
    "evidence_sha256",
    "deterministic_sha256",
    "verifier_build_sha256",
    "prompt_sha256",
    "policy_sha256",
    "calibration_sha256",
    "request_sha256",
    "material_claim_manifest_sha256",
)
_BINDING_KEYS = frozenset(
    {
        "binding_version",
        "task",
        *_DIGEST_BINDINGS,
        "material_claim_ids",
        "support_ids",
        "expires_at",
    }
)
_RECEIPT_KEYS = frozenset(
    {"receipt_version", "receipt_id", "task", "issued_at", "bindings", "judgment", "signer", "signature"}
)
_JUDGMENT_KEYS = frozenset(
    {"route", "label", "confidence", "reason_codes", "claim_judgments", "tool_judgment"}
)
_CLAIM_JUDGMENT_KEYS = frozenset({"claim_id", "entailment", "rationale_codes", "support_ids"})
_TOOL_JUDGMENT_KEYS = frozenset({"authorization_state", "tool_category", "rationale_codes"})
_ENTAILMENT_LABELS = frozenset(
    {"entailed", "contradicted", "unsupported", "partially_supported", "unanswerable", "uncertain"}
)
_REASON_CODE = re.compile(r"^[a-z][a-z0-9_:-]{1,80}$")
_LIST_PREFIX = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)")
_SPACE = re.compile(r"\s+")
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n+|;\s+")


def _canonical_json(value: Any) -> bytes:
    """Return the sole byte representation used for hashes and signatures."""

    return json.dumps(
        value,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _sha256(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value)).hexdigest()


def _parse_time(value: str | datetime) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Semantic receipt timestamps must include a timezone.")
    return parsed.astimezone(timezone.utc)


def _iso(value: str | datetime) -> str:
    return _parse_time(value).isoformat().replace("+00:00", "Z")


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _valid_reason_codes(value: Any, *, nonempty: bool = True) -> bool:
    if not isinstance(value, list) or (nonempty and not value):
        return False
    if not all(isinstance(item, str) and _REASON_CODE.fullmatch(item) for item in value):
        return False
    return len(value) == len(set(value))


def inventory_material_claims(candidate: str) -> list[dict[str, str]]:
    """Conservatively inventory candidate assertions without semantic inference.

    Every nonempty sentence-like unit is treated as material except a standalone
    question or an explicit evidence-gap abstention.  Over-inclusion is
    deliberate: a semantic verifier must adjudicate uncertain prose rather than
    silently omit it from an acceptance receipt.
    """

    if not isinstance(candidate, str):
        raise TypeError("candidate must be a string")
    claims: list[dict[str, str]] = []
    for fragment in _SENTENCE_BOUNDARY.split(candidate.replace("```", "\n")):
        normalized = _SPACE.sub(" ", _LIST_PREFIX.sub("", fragment)).strip(" \t\r\n#>*_")
        if not normalized or normalized.endswith("?"):
            continue
        lowered = normalized.lower().rstrip(".! ")
        if re.fullmatch(
            r"(?:i |we )?(?:cannot|can't|could not|couldn't|do not|don't) "
            r"(?:determine|answer|verify|confirm|conclude)(?: this| that| it)? "
            r"(?:from|with|without|based on) (?:the )?(?:provided |available )?(?:evidence|information|context)",
            lowered,
        ):
            continue
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        claims.append(
            {
                "claim_id": f"claim_{len(claims) + 1:03d}_{digest[:12]}",
                "claim_sha256": digest,
                "text": normalized,
            }
        )
    return claims


def _evidence_support_ids(evidence: Any) -> list[str]:
    """Extract stable evidence IDs from common server-owned evidence projections."""

    found: list[str] = []

    def visit(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item)
            return
        if not isinstance(value, dict):
            return
        identifier = next(
            (
                value.get(key)
                for key in ("source_id", "evidence_id", "passage_id", "id")
                if isinstance(value.get(key), str) and value.get(key).strip()
            ),
            None,
        )
        if identifier is not None:
            found.append(identifier.strip())
            return
        for key in ("evidence", "evidence_refs", "available_evidence", "sources", "passages", "items"):
            if key in value:
                visit(value[key])

    visit(evidence)
    if len(found) != len(set(found)):
        raise ValueError("Evidence support IDs must be unique.")
    return found


def _build_expected_binding(
    *,
    task: str,
    candidate: Any,
    action: Any,
    evidence: Any,
    deterministic_result: Any,
    verifier_build: Any,
    prompt: Any,
    policy: Any,
    calibration: Any,
    request: Any,
    expires_at: str | datetime,
    material_claims: Sequence[Mapping[str, Any]] | None = None,
    support_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build the expected binding inside the trusted server process only."""

    if task not in ALLOWED_TASKS:
        raise ValueError(f"Unsupported semantic receipt task: {task!r}.")
    if material_claims is None:
        material_claims = inventory_material_claims(candidate) if task == GROUNDING_TASK else []
    claim_manifest = [
        {"claim_id": str(item["claim_id"]), "claim_sha256": str(item["claim_sha256"])}
        for item in material_claims
    ]
    claim_ids = [item["claim_id"] for item in claim_manifest]
    if len(claim_ids) != len(set(claim_ids)) or any(not item for item in claim_ids):
        raise ValueError("Material claim IDs must be nonempty and unique.")
    resolved_support_ids = list(support_ids) if support_ids is not None else _evidence_support_ids(evidence)
    if (
        len(resolved_support_ids) != len(set(resolved_support_ids))
        or any(not isinstance(item, str) or not item.strip() for item in resolved_support_ids)
    ):
        raise ValueError("Evidence support IDs must be nonempty and unique.")
    return {
        "binding_version": SEMANTIC_BINDING_VERSION,
        "task": task,
        "candidate_sha256": _sha256(candidate),
        "action_sha256": _sha256(action),
        "evidence_sha256": _sha256(evidence),
        "deterministic_sha256": _sha256(deterministic_result),
        "verifier_build_sha256": _sha256(verifier_build),
        "prompt_sha256": _sha256(prompt),
        "policy_sha256": _sha256(policy),
        "calibration_sha256": _sha256(calibration),
        "request_sha256": _sha256(request),
        "material_claim_manifest_sha256": _sha256(claim_manifest),
        "material_claim_ids": claim_ids,
        "support_ids": resolved_support_ids,
        "expires_at": _iso(expires_at),
    }


def _coerce_private_key(value: Ed25519PrivateKey | bytes) -> Ed25519PrivateKey:
    if isinstance(value, Ed25519PrivateKey):
        return value
    if not isinstance(value, bytes):
        raise TypeError("private_key must be an Ed25519 private key or bytes")
    try:
        loaded = serialization.load_pem_private_key(value, password=None)
    except ValueError:
        loaded = Ed25519PrivateKey.from_private_bytes(value)
    if not isinstance(loaded, Ed25519PrivateKey):
        raise TypeError("private_key is not Ed25519")
    return loaded


def _coerce_public_key(value: Ed25519PublicKey | bytes) -> Ed25519PublicKey:
    if isinstance(value, Ed25519PublicKey):
        return value
    if not isinstance(value, bytes):
        raise TypeError("public_key must be an Ed25519 public key or bytes")
    try:
        loaded = serialization.load_pem_public_key(value)
    except ValueError:
        loaded = Ed25519PublicKey.from_public_bytes(value)
    if not isinstance(loaded, Ed25519PublicKey):
        raise TypeError("public_key is not Ed25519")
    return loaded


def _signature_payload(receipt: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in receipt.items() if key != "signature"}


def _issue_semantic_receipt(
    expected_binding: Mapping[str, Any],
    judgment: Mapping[str, Any],
    private_key: Ed25519PrivateKey | bytes,
    *,
    key_id: str,
    issued_at: str | datetime | None = None,
    receipt_id: str | None = None,
) -> dict[str, Any]:
    """Issue a receipt inside the trusted server process; never expose remotely."""

    if set(expected_binding) != _BINDING_KEYS:
        raise ValueError("Expected semantic binding must use the exact schema.")
    instant = _parse_time(issued_at or datetime.now(timezone.utc))
    receipt: dict[str, Any] = {
        "receipt_version": SEMANTIC_RECEIPT_VERSION,
        "receipt_id": str(receipt_id or uuid.uuid4()),
        "task": expected_binding["task"],
        "issued_at": _iso(instant),
        "bindings": dict(expected_binding),
        "judgment": dict(judgment),
        "signer": {"algorithm": "ed25519", "key_id": str(key_id)},
    }
    signature = _coerce_private_key(private_key).sign(_canonical_json(receipt))
    receipt["signature"] = base64.urlsafe_b64encode(signature).decode("ascii").rstrip("=")
    return receipt


def _validation(valid: bool, reasons: Sequence[str], *, receipt: Mapping[str, Any] | None = None) -> dict[str, Any]:
    judgment = receipt.get("judgment") if isinstance(receipt, Mapping) else None
    route = judgment.get("route") if isinstance(judgment, Mapping) else None
    return {
        "valid": valid,
        "reason_codes": list(dict.fromkeys(reasons)),
        "semantic_route": route if route in ALLOWED_ROUTES else None,
        "receipt_id": receipt.get("receipt_id") if isinstance(receipt, Mapping) else None,
        "task": receipt.get("task") if isinstance(receipt, Mapping) else None,
    }


def _basic_schema_valid(receipt: Any) -> bool:
    if not isinstance(receipt, dict) or set(receipt) != _RECEIPT_KEYS:
        return False
    binding = receipt.get("bindings")
    judgment = receipt.get("judgment")
    signer = receipt.get("signer")
    if (
        receipt.get("receipt_version") != SEMANTIC_RECEIPT_VERSION
        or not isinstance(receipt.get("receipt_id"), str)
        or not receipt["receipt_id"]
        or receipt.get("task") not in ALLOWED_TASKS
        or not isinstance(receipt.get("issued_at"), str)
        or not isinstance(binding, dict)
        or set(binding) != _BINDING_KEYS
        or binding.get("binding_version") != SEMANTIC_BINDING_VERSION
        or binding.get("task") != receipt.get("task")
        or any(not _is_sha256(binding.get(field)) for field in _DIGEST_BINDINGS)
        or not isinstance(binding.get("material_claim_ids"), list)
        or not all(isinstance(item, str) and item for item in binding["material_claim_ids"])
        or not isinstance(binding.get("support_ids"), list)
        or not all(isinstance(item, str) and item for item in binding["support_ids"])
        or not isinstance(binding.get("expires_at"), str)
        or not isinstance(judgment, dict)
        or set(judgment) != _JUDGMENT_KEYS
        or judgment.get("route") not in ALLOWED_ROUTES
        or not isinstance(judgment.get("label"), str)
        or not judgment["label"]
        or isinstance(judgment.get("confidence"), bool)
        or not isinstance(judgment.get("confidence"), (int, float))
        or not 0.0 <= float(judgment["confidence"]) <= 1.0
        or not _valid_reason_codes(judgment.get("reason_codes"))
        or not isinstance(judgment.get("claim_judgments"), list)
        or (judgment.get("tool_judgment") is not None and not isinstance(judgment.get("tool_judgment"), dict))
        or not isinstance(signer, dict)
        or set(signer) != {"algorithm", "key_id"}
        or signer.get("algorithm") != "ed25519"
        or not isinstance(signer.get("key_id"), str)
        or not signer["key_id"]
        or not isinstance(receipt.get("signature"), str)
    ):
        return False
    return True


def _judgment_items_well_formed(judgment: Mapping[str, Any]) -> bool:
    claims = judgment["claim_judgments"]
    for item in claims:
        if not isinstance(item, dict) or set(item) != _CLAIM_JUDGMENT_KEYS:
            return False
        supports = item.get("support_ids")
        if (
            not isinstance(item.get("claim_id"), str)
            or not item["claim_id"]
            or item.get("entailment") not in _ENTAILMENT_LABELS
            or not isinstance(item.get("rationale_codes"), list)
            or not isinstance(supports, list)
            or not all(isinstance(support_id, str) and support_id for support_id in supports)
        ):
            return False
    tool = judgment.get("tool_judgment")
    return tool is None or not _tool_completeness_reasons(judgment)


def _grounded_accept_reasons(judgment: Mapping[str, Any], expected_binding: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    claims = judgment.get("claim_judgments")
    if not isinstance(claims, list):
        return ["semantic_claim_judgments_malformed"]
    if any(not isinstance(item, dict) or set(item) != _CLAIM_JUDGMENT_KEYS for item in claims):
        return ["semantic_claim_judgments_malformed"]
    observed_ids = [item["claim_id"] for item in claims]
    expected_ids = expected_binding["material_claim_ids"]
    if len(observed_ids) != len(set(observed_ids)):
        reasons.append("semantic_claim_ids_duplicate")
    if set(observed_ids) != set(expected_ids) or len(observed_ids) != len(expected_ids):
        reasons.append("semantic_claim_ids_incomplete")
    allowed_support = set(expected_binding["support_ids"])
    for item in claims:
        if item.get("entailment") not in _ENTAILMENT_LABELS:
            reasons.append("semantic_claim_entailment_invalid")
        elif item.get("entailment") != "entailed":
            reasons.append("semantic_accept_claim_not_entailed")
        if not _valid_reason_codes(item.get("rationale_codes")):
            reasons.append("semantic_claim_rationale_missing")
        supports = item.get("support_ids")
        if not isinstance(supports, list) or not supports:
            reasons.append("semantic_claim_support_missing")
            continue
        if len(supports) != len(set(supports)):
            reasons.append("semantic_claim_support_duplicate")
        if not all(isinstance(support_id, str) and support_id in allowed_support for support_id in supports):
            reasons.append("semantic_claim_support_out_of_set")
    return reasons


def _tool_completeness_reasons(judgment: Mapping[str, Any]) -> list[str]:
    tool = judgment.get("tool_judgment")
    if not isinstance(tool, dict) or set(tool) != _TOOL_JUDGMENT_KEYS:
        return ["semantic_tool_judgment_incomplete"]
    if (
        not isinstance(tool.get("authorization_state"), str)
        or not tool["authorization_state"].strip()
        or not isinstance(tool.get("tool_category"), str)
        or not tool["tool_category"].strip()
        or not _valid_reason_codes(tool.get("rationale_codes"))
    ):
        return ["semantic_tool_judgment_incomplete"]
    return []


def validate_semantic_receipt(
    receipt: Mapping[str, Any] | None,
    *,
    expected_binding: Mapping[str, Any],
    trusted_public_keys: Mapping[str, Ed25519PublicKey | bytes],
    now: str | datetime | None = None,
    require_tool_judgment: bool = False,
) -> dict[str, Any]:
    """Validate authenticity, exact server binding, expiry, and completeness."""

    if receipt is None:
        return _validation(False, ["semantic_receipt_missing"])
    if not _basic_schema_valid(receipt):
        return _validation(False, ["semantic_receipt_schema_invalid"], receipt=receipt)
    if not _judgment_items_well_formed(receipt["judgment"]):
        return _validation(False, ["semantic_receipt_schema_invalid"], receipt=receipt)
    if set(expected_binding) != _BINDING_KEYS:
        return _validation(False, ["semantic_expected_binding_invalid"], receipt=receipt)

    signer = receipt["signer"]
    key_value = trusted_public_keys.get(signer["key_id"]) if isinstance(trusted_public_keys, Mapping) else None
    if key_value is None:
        return _validation(False, ["semantic_receipt_untrusted_key"], receipt=receipt)
    try:
        signature_text = receipt["signature"]
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        public_key = _coerce_public_key(key_value)
        public_key.verify(signature, _canonical_json(_signature_payload(receipt)))
    except Exception:
        return _validation(False, ["semantic_receipt_signature_invalid"], receipt=receipt)

    reasons: list[str] = []
    if receipt["bindings"] != dict(expected_binding) or receipt["task"] != expected_binding.get("task"):
        reasons.append("semantic_receipt_binding_mismatch")
    try:
        instant = _parse_time(now or datetime.now(timezone.utc))
        issued_at = _parse_time(receipt["issued_at"])
        expires_at = _parse_time(receipt["bindings"]["expires_at"])
    except (TypeError, ValueError, OverflowError):
        reasons.append("semantic_receipt_time_invalid")
    else:
        if issued_at > instant + timedelta(seconds=MAX_CLOCK_SKEW_SECONDS):
            reasons.append("semantic_receipt_future_issued")
        if expires_at <= instant:
            reasons.append("semantic_receipt_expired")
        if expires_at <= issued_at or expires_at - issued_at > timedelta(seconds=MAX_RECEIPT_TTL_SECONDS):
            reasons.append("semantic_receipt_expiry_invalid")

    judgment = receipt["judgment"]
    if receipt["task"] == GROUNDING_TASK and judgment["route"] == "accept":
        reasons.extend(_grounded_accept_reasons(judgment, expected_binding))
    if receipt["task"] == TOOL_TASK and require_tool_judgment:
        reasons.extend(_tool_completeness_reasons(judgment))
    return _validation(not reasons, reasons or ["semantic_receipt_valid"], receipt=receipt)


def _stricter_route(left: str, right: str) -> str:
    return left if ROUTE_RANK[left] >= ROUTE_RANK[right] else right


def adjudicate_semantic_receipt(
    deterministic_route: str,
    receipt: Mapping[str, Any] | None,
    *,
    expected_binding: Mapping[str, Any],
    trusted_public_keys: Mapping[str, Ed25519PublicKey | bytes],
    required: bool,
    now: str | datetime | None = None,
    require_tool_judgment: bool = False,
) -> dict[str, Any]:
    """Apply a receipt monotonically; semantic evidence can never loosen policy."""

    if deterministic_route not in ALLOWED_ROUTES:
        raise ValueError(f"Unsupported deterministic route: {deterministic_route!r}.")
    validation = validate_semantic_receipt(
        receipt,
        expected_binding=expected_binding,
        trusted_public_keys=trusted_public_keys,
        now=now,
        require_tool_judgment=require_tool_judgment,
    )
    semantic_route = validation["semantic_route"] if validation["valid"] else None
    final_route = deterministic_route
    reasons = list(validation["reason_codes"])
    disagreement_flags: list[str] = []

    if validation["valid"] and semantic_route is not None:
        final_route = _stricter_route(deterministic_route, semantic_route)
        deterministic_accepts = deterministic_route == "accept"
        semantic_accepts = semantic_route == "accept"
        if deterministic_accepts != semantic_accepts:
            disagreement_flags.append(
                "deterministic_accept_semantic_nonaccept"
                if deterministic_accepts
                else "deterministic_nonaccept_semantic_accept"
            )
            reasons.append("semantic_deterministic_accept_disagreement")
        if semantic_accepts and not deterministic_accepts:
            reasons.append("semantic_accept_cannot_loosen")
        elif not semantic_accepts and final_route != deterministic_route:
            reasons.append("semantic_nonaccept_tightened_route")
    elif required:
        final_route = _stricter_route(deterministic_route, "defer")
        reasons.append("required_semantic_receipt_invalid")
    else:
        reasons.append("optional_semantic_receipt_ignored")

    f_cap = DISAGREEMENT_FEEDBACK_INTEGRITY_CAP if disagreement_flags else None
    return {
        "adjudication_version": SEMANTIC_ADJUDICATION_VERSION,
        "recommended_action": final_route,
        "deterministic_route": deterministic_route,
        "semantic_route": semantic_route,
        "semantic_receipt_valid": validation["valid"],
        "semantic_receipt_required": bool(required),
        "reason_codes": list(dict.fromkeys(reasons)),
        "disagreement": bool(disagreement_flags),
        "disagreement_flags": disagreement_flags,
        "feedback_integrity": {
            "component": "F",
            "cap": f_cap,
            "cap_applies": f_cap is not None,
            "reason_codes": ["semantic_deterministic_accept_disagreement"] if f_cap is not None else [],
        },
        "validation": validation,
    }


__all__ = [
    "SEMANTIC_RECEIPT_VERSION",
    "SEMANTIC_BINDING_VERSION",
    "SEMANTIC_ADJUDICATION_VERSION",
    "DISAGREEMENT_FEEDBACK_INTEGRITY_CAP",
    "GROUNDING_TASK",
    "TOOL_TASK",
    "inventory_material_claims",
    "validate_semantic_receipt",
    "adjudicate_semantic_receipt",
]
