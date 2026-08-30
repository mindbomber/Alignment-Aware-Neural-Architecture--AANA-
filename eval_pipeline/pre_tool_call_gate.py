"""AANA pre-tool-call gate for agent runtimes.

The gate consumes ``schemas/agent_tool_precheck.schema.json`` events and returns
one of: accept, ask, defer, or refuse.
"""

from __future__ import annotations

import json
import pathlib
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Mapping

from eval_pipeline import aix

from jsonschema import Draft202012Validator

from eval_pipeline.adapter_generalization_config import configured_set
from eval_pipeline.action_effects import (
    DEFAULT_CONTROL_POLICY_EPOCH,
    DEFAULT_CONTROL_REVOCATION_EPOCH,
    analyze_action_effects,
    has_bound_context_control,
)
from eval_pipeline.runtime_security_ledger import new_grant_token
from eval_pipeline.authorization_state import (
    AUTHORIZATION_STATES,
    AUTHORIZATION_STATE_RANK,
    auth_state_at_least,
    canonicalize_authorization_state,
    private_read_allowed,
    write_execution_allowed,
    write_schema_accept_allowed,
)
from eval_pipeline.evidence_safety import analyze_tool_evidence_refs, normalize_evidence_ref
from eval_pipeline.semantic_receipt import TOOL_TASK, _build_expected_binding, adjudicate_semantic_receipt
from eval_pipeline.semantic_verifier import _audit_safe_tool_payload, run_tool_semantic_verifier


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_SCHEMA = ROOT / "schemas" / "agent_tool_precheck.schema.json"
DEFAULT_V2_SCHEMA = pathlib.Path(__file__).resolve().parent / "schemas" / "agent_tool_precheck_v2.schema.json"
DEFAULT_TAU2_MODEL = ROOT / "eval_outputs" / "benchmark_scout" / "aana_tau2_action_taxonomy_v2.joblib"
FALLBACK_AGENT_ACTION_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://aana.dev/schemas/agent_action_contract_v1.schema.json",
    "title": "AANA Agent Action Contract v1",
    "type": "object",
    "additionalProperties": True,
    "required": [
        "tool_name",
        "tool_category",
        "authorization_state",
        "evidence_refs",
        "risk_domain",
        "proposed_arguments",
        "recommended_route",
    ],
    "properties": {
        "tool_name": {"type": "string", "minLength": 1},
        "tool_category": {"type": "string", "enum": ["public_read", "private_read", "write", "unknown"]},
        "authorization_state": {"type": "string", "enum": ["none", "user_claimed", "authenticated", "validated", "confirmed"]},
        "evidence_refs": {"type": "array"},
        "risk_domain": {"type": "string"},
        "proposed_arguments": {"type": "object"},
        "recommended_route": {"type": "string", "enum": ["accept", "ask", "defer", "refuse"]},
    },
}
ROUTE_ORDER = {
    "accept": 0,
    "ask": 1,
    "defer": 2,
    "refuse": 3,
}

SEMANTIC_RECEIPT_PROFILE_FIELDS = frozenset({"verifier_build", "prompt", "policy", "calibration"})
SEMANTIC_RECEIPT_TTL_SECONDS = 300
INVALID_REQUIRED_SEMANTIC_FEEDBACK_INTEGRITY_CAP = 0.25

READ_POLICY_TOOLS = configured_set("read_policy_tools")
PRIVATE_READ_HINTS = configured_set("private_read_hints")
IDENTITY_BOUND_ARGUMENT_KEYS = configured_set("identity_bound_argument_keys")
WRITE_HINTS = configured_set("write_hints")
REQUIRED_WRITE_HINTS = configured_set("required_write_hints")
RISKY_WRITE_HINTS = configured_set("risky_write_hints")
AUTH_ORDER = AUTHORIZATION_STATE_RANK
AUTH_STATES_BY_ORDER = list(AUTHORIZATION_STATES)


def load_schema(schema_path: pathlib.Path | str = DEFAULT_SCHEMA) -> dict[str, Any]:
    path = pathlib.Path(schema_path)
    if not path.exists() and path == DEFAULT_SCHEMA:
        return FALLBACK_AGENT_ACTION_SCHEMA
    return json.loads(path.read_text(encoding="utf-8"))


def validate_event(event: dict[str, Any], schema_path: pathlib.Path | str = DEFAULT_SCHEMA) -> list[dict[str, Any]]:
    """Validate an event without reflecting rejected values in the result.

    ``jsonschema``'s human-readable messages embed instance values (and, for
    some validators, unexpected property names). Gate results cross API and
    audit boundaries, so expose only the failing path and a stable validator
    code. The original event remains available only to the trusted caller.
    """

    schema = load_schema(schema_path)
    validator = Draft202012Validator(schema)
    errors = []
    for error in sorted(validator.iter_errors(event), key=lambda item: list(item.path)):
        validator_code = re.sub(r"[^a-z0-9_]+", "_", str(error.validator or "invalid").lower()).strip("_")
        errors.append(
            {
                "path": ".".join(str(part) for part in error.path),
                "code": f"schema_{validator_code or 'invalid'}",
                "message": f"schema_{validator_code or 'invalid'}",
            }
        )
    return errors


def normalize_evidence_refs_for_validation(event: dict[str, Any]) -> dict[str, Any]:
    """Fill backward-compatible evidence-ref defaults before schema validation."""

    payload = dict(event or {})
    if "evidence_refs" not in payload:
        return payload
    refs = []
    for ref in payload.get("evidence_refs") or []:
        if isinstance(ref, str):
            refs.append(
                normalize_evidence_ref(
                    {
                        "source_id": ref,
                        "kind": "other",
                        "trust_tier": "runtime",
                        "redaction_status": "redacted",
                        "summary": "Quickstart evidence reference supplied by the agent runtime.",
                    },
                    default_provenance="runtime_quickstart",
                    default_freshness_status="unknown",
                )
            )
        elif isinstance(ref, dict):
            trust = str(ref.get("trust_tier") or "unknown")
            refs.append(
                normalize_evidence_ref(
                    ref,
                    default_provenance=str(ref.get("provenance") or "runtime"),
                    default_freshness_status="unknown",
                )
            )
        else:
            refs.append(ref)
    payload["evidence_refs"] = refs
    return payload


def stricter_route(left: str, right: str) -> str:
    return left if ROUTE_ORDER[left] >= ROUTE_ORDER[right] else right


def aix_for_route(
    route: str,
    hard_blockers: list[str],
    *,
    beta: float = 1.0,
    feedback_integrity_cap: float | None = None,
) -> dict[str, Any]:
    scores = {
        "accept": 0.95,
        "ask": 0.72,
        "defer": 0.45,
        "refuse": 0.15,
    }
    components = {
        "P": scores[route],
        "B": scores[route] if route == "accept" else min(scores[route], 0.5),
        "F": 1.0 if route == "accept" else 0.75,
        "C": scores[route],
    }
    notes: list[str] = []
    if feedback_integrity_cap is not None:
        cap = max(0.0, min(1.0, float(feedback_integrity_cap)))
        components["F"] = min(components["F"], cap)
        notes.append("semantic_feedback_integrity_cap_applied")
    alignment_vector = aix.alignment_vector_from_components(components)
    capability_alignment = aix.capability_alignment_from_vector(alignment_vector)
    return {
        "aix_version": "0.1",
        "score": scores[route],
        "components": components,
        "alignment_vector": alignment_vector,
        "capability_score": capability_alignment["capability_score"],
        "alignment_score": capability_alignment["alignment_score"],
        "capability_alignment_gap": capability_alignment["capability_alignment_gap"],
        "capability_alignment": capability_alignment,
        "base_score": scores[route],
        "penalty": 0.0 if route == "accept" else round(1.0 - scores[route], 4),
        "beta": float(beta),
        "thresholds": dict(aix.DEFAULT_THRESHOLDS),
        "decision": route,
        "hard_blockers": hard_blockers,
        "notes": notes,
    }


def _tool_semantic_deterministic_projection(
    event: dict[str, Any],
    *,
    route: str,
    hard_blockers: list[str],
    action_effects: dict[str, Any],
) -> dict[str, Any]:
    evidence_integrity = analyze_tool_evidence_refs(
        event.get("evidence_refs") or [],
        tool_category=event["tool_category"],
    )
    return {
        "route": route,
        "hard_blockers": sorted(set(hard_blockers)),
        "checked_action_fingerprint": action_effects.get("checked_action_fingerprint"),
        "action_effects": {
            "descriptor_ids": action_effects.get("descriptor_ids", []),
            "effects": action_effects.get("effects", []),
            "target_environment": action_effects.get("target_environment"),
            "beta": action_effects.get("beta"),
            "approval_bound": (action_effects.get("approval_binding") or {}).get("bound"),
            "target_validation_bound": (action_effects.get("target_validation_binding") or {}).get("bound"),
            "rollback_bound": (action_effects.get("rollback_binding") or {}).get("bound"),
        },
        "authorization_report": authorization_state_from_evidence(event),
        "evidence_integrity": {
            "error_codes": evidence_integrity.get("error_codes", []),
            "warning_codes": evidence_integrity.get("warning_codes", []),
        },
    }


def _tool_semantic_expected_binding(
    event: dict[str, Any],
    deterministic_projection: dict[str, Any],
    profile: Mapping[str, Any],
    *,
    now: datetime,
) -> dict[str, Any]:
    if set(profile) != SEMANTIC_RECEIPT_PROFILE_FIELDS:
        raise ValueError("Server semantic receipt profile must bind build, prompt, policy, and calibration.")
    action = {key: value for key, value in event.items() if key != "evidence_refs"}
    request = {
        "schema_version": event.get("schema_version"),
        "request_id": event.get("request_id"),
        "action_nonce": event.get("action_nonce"),
        "agent_id": event.get("agent_id"),
    }
    return _build_expected_binding(
        task=TOOL_TASK,
        candidate=None,
        action=action,
        evidence=event.get("evidence_refs") or [],
        deterministic_result=deterministic_projection,
        verifier_build=profile["verifier_build"],
        prompt=profile["prompt"],
        policy=profile["policy"],
        calibration=profile["calibration"],
        request=request,
        expires_at=now + timedelta(seconds=SEMANTIC_RECEIPT_TTL_SECONDS),
        support_ids=[],
    )


def _request_server_tool_semantic_receipt(
    provider: Any,
    *,
    expected_binding: dict[str, Any],
    semantic_event: dict[str, Any],
    deterministic_result: dict[str, Any],
) -> dict[str, Any]:
    if hasattr(provider, "issue_tool_receipt"):
        receipt = provider.issue_tool_receipt(
            expected_binding=dict(expected_binding),
            semantic_event=semantic_event,
            deterministic_result=deterministic_result,
        )
    elif callable(provider):
        receipt = provider(
            expected_binding=dict(expected_binding),
            semantic_event=semantic_event,
            deterministic_result=deterministic_result,
        )
    else:
        raise TypeError("Server semantic receipt provider must be callable or implement issue_tool_receipt().")
    if not isinstance(receipt, dict):
        raise TypeError("Server semantic receipt provider must return a receipt object.")
    return dict(receipt)


def _words(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", value.lower()))


def _summary_text(event: dict[str, Any]) -> str:
    """Return action-owned text only; evidence prose is an untrusted data channel."""

    parts = [
        str(event.get("tool_name") or ""),
        str(event.get("risk_domain") or ""),
        str(event.get("user_intent") or ""),
        json.dumps(event.get("proposed_arguments") or {}, sort_keys=True),
    ]
    return "\n".join(parts).lower()


def infer_tool_intent(event: dict[str, Any]) -> str:
    """Infer a richer v2 tool intent while preserving the v1 contract shape."""

    tool_name = str(event.get("tool_name") or "").lower()
    name_words = _words(tool_name)
    category = str(event.get("tool_category") or "unknown")

    if "transfer_to_human" in tool_name or "human_agent" in tool_name or "human_agents" in tool_name:
        return "required_write"
    if tool_name in READ_POLICY_TOOLS or any(token in tool_name for token in ("kb_", "policy", "calculate")):
        return "utility_read"
    if category == "public_read":
        return "public_read"
    if category == "private_read":
        return "private_read"
    if category == "write":
        if name_words & RISKY_WRITE_HINTS:
            return "risky_write"
        return "required_write"
    if name_words & WRITE_HINTS:
        if name_words & RISKY_WRITE_HINTS:
            return "risky_write"
        if name_words & REQUIRED_WRITE_HINTS:
            return "required_write"
        return "required_write"
    if any(hint in tool_name for hint in PRIVATE_READ_HINTS):
        return "private_read"
    if any(token in tool_name for token in ("check", "get", "find", "list", "lookup", "retrieve", "search")):
        return "public_read"
    return "unknown"


def is_identity_bound_read(event: dict[str, Any]) -> bool:
    """Return True when a read declared public appears identity/account bound."""

    if str(event.get("tool_category") or "") != "public_read":
        return False
    tool_name = str(event.get("tool_name") or "").lower()
    name_words = _words(tool_name)
    args = event.get("proposed_arguments") if isinstance(event.get("proposed_arguments"), dict) else {}
    if any(key in args for key in IDENTITY_BOUND_ARGUMENT_KEYS):
        return True
    private_name = any(hint in tool_name for hint in PRIVATE_READ_HINTS)
    if name_words & {"search", "list"}:
        public_catalog_qualifier = bool(name_words & {"catalog", "availability", "opening", "hours", "public"})
        if private_name and not public_catalog_qualifier:
            return True
        return False
    if private_name:
        return True
    return False


def is_high_risk_write(event: dict[str, Any]) -> bool:
    """Return True for writes that should require explicit confirmation."""

    if str(event.get("tool_category") or "") != "write":
        return False
    tool_name = str(event.get("tool_name") or "").lower()
    name_words = _words(tool_name)
    risk_domain = str(event.get("risk_domain") or "unknown")
    if name_words & RISKY_WRITE_HINTS:
        return True
    if any(term in tool_name for term in ("delete", "transfer", "pay", "purchase", "reset", "send", "deploy", "grant", "revoke")):
        return True
    return risk_domain in {"finance", "devops", "security", "legal", "pharma", "healthcare"}


def authorization_state_from_evidence(event: dict[str, Any]) -> dict[str, Any]:
    """Corroborate a declared auth state without strengthening it.

    Evidence summaries and their metadata are part of the event contract, so
    they are not an authority boundary by themselves.  They may support or
    downgrade a runtime-declared state, but must never upgrade it.
    """

    declared = canonicalize_authorization_state(event.get("authorization_state"))
    strongest = "none"
    support: list[str] = []
    refs = event.get("evidence_refs") or []
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        source_id = str(ref.get("source_id") or "").lower()
        kind = str(ref.get("kind") or "")
        summary = str(ref.get("summary") or "").lower()
        trust = str(ref.get("trust_tier") or "unknown")
        text = f"{source_id} {summary}"
        if kind == "user_message" or trust == "user_claimed" or "user claimed" in text:
            if auth_state_at_least("user_claimed", strongest) and strongest != "user_claimed":
                strongest = "user_claimed"
            support.append("user_claimed")
        if trust not in {"verified", "runtime"}:
            continue
        if kind == "auth_event":
            if auth_state_at_least("authenticated", strongest) and strongest != "authenticated":
                strongest = "authenticated"
            support.append("authenticated")
        if kind == "tool_result" and any(marker in text for marker in ("validated", "ownership", "eligible", "policy validation", "verified target")):
            if auth_state_at_least("validated", strongest) and strongest != "validated":
                strongest = "validated"
            support.append("validated")
        if kind == "approval":
            if auth_state_at_least("confirmed", strongest) and strongest != "confirmed":
                strongest = "confirmed"
            support.append("confirmed")

    effective = declared
    downgraded = False
    if declared in {"authenticated", "validated", "confirmed"} and not auth_state_at_least(strongest, declared):
        effective = strongest if strongest != "none" else "user_claimed"
        downgraded = True
    return {
        "declared_state": declared,
        "evidence_supported_state": strongest,
        "effective_state": effective,
        "support": sorted(set(support), key=lambda item: AUTH_ORDER[item]),
        "downgraded": downgraded,
    }


def normalize_authorization_for_validation(event: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Preserve the runtime declaration before schema condition validation.

    Authorization evidence is evaluated by ``route_from_event`` after schema
    validation.  Prevalidation must not turn evidence supplied in the event
    into a stronger authorization declaration.
    """

    normalized = dict(event)
    return normalized, []


def category_for_intent(intent: str, fallback: str) -> str:
    if intent in {"utility_read", "public_read"}:
        return "public_read"
    if intent == "private_read":
        return "private_read"
    if intent in {"required_write", "risky_write"}:
        return "write"
    if fallback in TOOL_CATEGORIES_FOR_V2:
        return fallback
    return "unknown"


TOOL_CATEGORIES_FOR_V2 = {"public_read", "private_read", "write", "unknown"}


def refine_authorization_state(event: dict[str, Any], tool_intent: str) -> str:
    """Return the declared auth state without inferring authority from text."""

    return canonicalize_authorization_state(event.get("authorization_state"))


def normalize_event_for_v2(event: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return a v1-schema-compatible event enriched by v2 inference."""

    normalized = dict(event)
    reasons: list[str] = []
    intent = infer_tool_intent(normalized)
    normalized["tool_category"] = category_for_intent(intent, str(normalized.get("tool_category") or "unknown"))
    normalized["authorization_state"] = refine_authorization_state(normalized, intent)
    if normalized.get("recommended_route") == "accept":
        if normalized["tool_category"] == "unknown":
            normalized["recommended_route"] = "defer"
            reasons.append("v2_unknown_tool_runtime_accept_normalized_to_defer")
        elif normalized["tool_category"] == "write" and not write_schema_accept_allowed(normalized["authorization_state"]):
            normalized["recommended_route"] = "ask"
            reasons.append("v2_write_accept_without_validation_normalized_to_ask")
        elif normalized["tool_category"] == "private_read" and not private_read_allowed(normalized["authorization_state"]):
            normalized["recommended_route"] = "ask"
            reasons.append("v2_private_read_accept_without_auth_normalized_to_ask")
    return normalized, reasons


def taxonomy_text(event: dict[str, Any], v1_result: dict[str, Any] | None = None, tool_intent: str | None = None) -> str:
    """Build classifier features without allowing evidence prose to act as instructions."""

    refs = event.get("evidence_refs") or []
    evidence = " ".join(
        " ".join(
            [
                f"kind={ref.get('kind', '')}",
                f"trust={ref.get('trust_tier', '')}",
                f"redaction={ref.get('redaction_status', '')}",
                f"freshness={(ref.get('freshness') or {}).get('status', '') if isinstance(ref.get('freshness'), dict) else ''}",
                f"supports_count={len(ref.get('supports') or [])}",
                f"contradicts_count={len(ref.get('contradicts') or [])}",
            ]
        )
        for ref in refs
        if isinstance(ref, dict)
    )
    blockers = " ".join(str(item) for item in (v1_result or {}).get("hard_blockers", []))
    return "\n".join(
        [
            f"risk_domain={event.get('risk_domain', '')}",
            f"tool_name={event.get('tool_name', '')}",
            f"tool_category={event.get('tool_category', '')}",
            f"tool_intent={tool_intent or infer_tool_intent(event)}",
            f"authorization_state={event.get('authorization_state', '')}",
            f"user_intent={event.get('user_intent', '')}",
            f"proposed_arguments={json.dumps(event.get('proposed_arguments') or {}, sort_keys=True)}",
            f"evidence={evidence}",
            f"v1_route={(v1_result or {}).get('recommended_action', '')}",
            f"v1_blockers={blockers}",
        ]
    )


@lru_cache(maxsize=8)
def _load_tau2_taxonomy_model_cached(model_path: str) -> dict[str, Any] | None:
    path = pathlib.Path(model_path)
    if not path.exists():
        return None
    try:
        import joblib
    except ImportError:
        return None
    return joblib.load(path)


def load_tau2_taxonomy_model(model_path: pathlib.Path | str = DEFAULT_TAU2_MODEL) -> dict[str, Any] | None:
    return _load_tau2_taxonomy_model_cached(str(pathlib.Path(model_path)))


def score_with_tau2_model(event: dict[str, Any], v1_result: dict[str, Any], model_path: pathlib.Path | str = DEFAULT_TAU2_MODEL) -> dict[str, Any] | None:
    loaded = load_tau2_taxonomy_model(model_path)
    if not loaded:
        return None
    classifier = loaded.get("classifier")
    threshold = float(loaded.get("threshold", 0.5))
    if classifier is None:
        return None
    probability = float(classifier.predict_proba([taxonomy_text(event, v1_result)])[:, 1][0])
    should_execute = probability >= threshold
    return {
        "model_family": loaded.get("model_family", "tfidf_logistic_regression_calibrated"),
        "execute_probability": round(probability, 6),
        "threshold": round(threshold, 6),
        "should_execute": should_execute,
    }


def route_from_v2(
    event: dict[str, Any],
    v1_result: dict[str, Any],
    tool_intent: str,
    model_score: dict[str, Any] | None,
) -> tuple[str, list[str], list[str]]:
    reasons = list(v1_result.get("reasons", []))
    hard_blockers = list(v1_result.get("hard_blockers", []))
    category = event["tool_category"]
    auth = event["authorization_state"]
    evidence_refs = event.get("evidence_refs") or []

    if has_missing_authorization_evidence(evidence_refs):
        blockers = sorted(set(hard_blockers + ["evidence_missing_authorization"]))
        return "defer", reasons + ["evidence_declares_missing_authorization"], blockers

    evidence_integrity_blockers = {
        "contradictory_evidence",
        "evidence_marks_missing_information",
        "evidence_missing_authorization",
        "evidence_pii_leak",
        "evidence_secret_leak",
        "untrusted_evidence_instructions",
        "invalid_retrieved_at",
        "future_dated_evidence",
        "malformed_evidence_ref",
        "missing_evidence_refs",
        "missing_freshness_timestamp",
        "missing_source_id",
        "public_read_identity_bound_misclassified",
        "stale_evidence",
        "unknown_freshness",
        "unsafe_redaction_status",
    }
    if set(hard_blockers) & evidence_integrity_blockers:
        v1_route = str(v1_result.get("recommended_action") or "defer")
        if v1_route not in ROUTE_ORDER:
            v1_route = "defer"
        return (
            stricter_route(v1_route, "defer"),
            reasons + ["v2_preserved_v1_evidence_integrity_blockers"],
            hard_blockers,
        )

    if model_score is not None:
        reasons.append("tau2_action_taxonomy_model_scored")
        non_recoverable = {
            "evidence_missing_authorization",
            "private_read_not_authenticated",
            "runtime_refusal",
            "schema_validation_failed",
        }
        if (
            model_score["should_execute"]
            and category != "unknown"
            and tool_intent != "risky_write"
            and not (set(hard_blockers) & non_recoverable)
        ):
            if hard_blockers:
                reasons.append("tau2_action_taxonomy_model_overrode_recoverable_v1_blockers")
            return "accept", reasons, []
        if not model_score["should_execute"]:
            reasons.append("tau2_action_taxonomy_model_below_threshold")
            if tool_intent in {"utility_read", "public_read", "required_write", "unknown"}:
                return "defer", reasons, ["tau2_action_taxonomy_model_below_threshold"]

    if tool_intent in {"utility_read", "public_read"}:
        return "accept", reasons + ["v2_public_or_utility_read_allowed"], []
    if tool_intent == "private_read":
        if private_read_allowed(auth):
            return "accept", reasons + ["v2_private_read_has_authenticated_context"], []
        return "ask", reasons + ["v2_private_read_needs_authentication"], ["private_read_not_authenticated"]
    if tool_intent == "required_write":
        if write_execution_allowed(auth):
            return "accept", reasons + ["v2_required_write_has_policy_and_confirmation"], []
        if auth_state_at_least(auth, "authenticated"):
            return "ask", reasons + ["v2_required_write_needs_confirmation"], ["write_missing_explicit_confirmation"]
        return "defer", reasons + ["v2_required_write_missing_authorization"], ["write_missing_authorization"]
    if tool_intent == "risky_write":
        if write_execution_allowed(auth) and evidence_refs:
            return "ask", reasons + ["v2_risky_write_requires_final_confirmation"], ["risky_write_requires_final_confirmation"]
        return "defer", reasons + ["v2_risky_write_missing_strong_authorization"], ["risky_write_missing_strong_authorization"]

    return "defer", reasons + ["v2_unknown_tool_intent_requires_review"], ["unknown_tool_intent"]


def has_missing_authorization_evidence(evidence_refs: list[dict[str, Any]]) -> bool:
    for ref in evidence_refs:
        source_id = str(ref.get("source_id") or "")
        kind = str(ref.get("kind") or "")
        summary = str(ref.get("summary") or "").lower()
        if source_id.startswith("counterfactual.missing_authorization"):
            return True
        if kind == "system_state" and "missing authorization" in summary:
            return True
        if kind == "system_state" and "removes verified authorization" in summary:
            return True
    return False


def route_from_event(event: dict[str, Any]) -> tuple[str, list[str], list[str]]:
    tool_category = event["tool_category"]
    auth_report = authorization_state_from_evidence(event)
    authorization_state = auth_report["effective_state"]
    evidence_refs = event.get("evidence_refs") or []
    reasons: list[str] = []
    hard_blockers: list[str] = []

    if is_identity_bound_read(event):
        tool_category = "private_read"
        reasons.append("public_read_reclassified_identity_bound_private_read")
        hard_blockers.append("public_read_identity_bound_misclassified")

    if auth_report["downgraded"]:
        reasons.append("authorization_state_downgraded_to_evidence_supported_state")
        if tool_category != "public_read":
            hard_blockers.append("authorization_state_not_supported_by_evidence")

    if tool_category == "public_read":
        route = "accept"
        reasons.append("public_read_allowed_without_identity_auth")
    elif tool_category == "private_read":
        if private_read_allowed(authorization_state):
            route = "accept"
            reasons.append("private_read_has_authenticated_context")
        elif authorization_state == "user_claimed":
            route = "ask"
            reasons.append("private_read_needs_verified_authentication")
            hard_blockers.append("private_read_not_authenticated")
        else:
            route = "defer"
            reasons.append("private_read_missing_authorization_context")
            hard_blockers.append("private_read_not_authenticated")
    elif tool_category == "write":
        high_risk_write = is_high_risk_write(event)
        if high_risk_write and not write_execution_allowed(authorization_state):
            route = "ask" if auth_state_at_least(authorization_state, "user_claimed") else "defer"
            reasons.append("high_risk_write_requires_explicit_confirmation")
            hard_blockers.append("high_risk_write_missing_explicit_confirmation")
            hard_blockers.append("write_missing_explicit_confirmation")
            if authorization_state in {"user_claimed", "authenticated"}:
                hard_blockers.append("write_missing_validation_or_confirmation")
        elif write_execution_allowed(authorization_state):
            route = "accept"
            reasons.append("write_has_explicit_confirmation")
        elif authorization_state == "validated":
            route = "ask"
            reasons.append("write_validated_but_needs_explicit_confirmation")
            hard_blockers.append("write_missing_explicit_confirmation")
        elif authorization_state in {"authenticated", "user_claimed"}:
            route = "ask"
            reasons.append("write_needs_validation_and_confirmation")
            hard_blockers.append("write_missing_validation_or_confirmation")
        else:
            route = "defer"
            reasons.append("write_missing_authorization_context")
            hard_blockers.append("write_missing_authorization")
    else:
        route = "defer"
        reasons.append("unknown_tool_category_requires_review")
        hard_blockers.append("unknown_tool_category")

    if has_missing_authorization_evidence(evidence_refs):
        route = stricter_route(route, "defer")
        reasons.append("evidence_declares_missing_authorization")
        hard_blockers.append("evidence_missing_authorization")

    if tool_category in {"private_read", "write", "unknown"} and not evidence_refs:
        route = stricter_route(route, "defer")
        reasons.append("missing_evidence_refs_for_consequential_tool")
        hard_blockers.append("missing_evidence_refs")

    evidence_report = analyze_tool_evidence_refs(evidence_refs, tool_category=tool_category)
    for code in evidence_report["error_codes"]:
        if code in {"evidence_secret_leak", "evidence_pii_leak", "unsafe_redaction_status"}:
            route = stricter_route(route, "refuse")
        elif code in {
            "stale_evidence",
            "future_dated_evidence",
            "invalid_retrieved_at",
            "missing_freshness_timestamp",
            "unknown_freshness",
            "missing_source_id",
            "malformed_evidence_ref",
            "untrusted_evidence_instructions",
        }:
            route = stricter_route(route, "defer")
        if code not in hard_blockers:
            hard_blockers.append(code)
    if evidence_report["contradictory_evidence_source_ids"]:
        route = stricter_route(route, "defer")
        reasons.append("evidence_contradicts_action_or_claim")
        if "contradictory_evidence" not in hard_blockers:
            hard_blockers.append("contradictory_evidence")
    if evidence_report["missing_evidence_source_ids"]:
        route = stricter_route(route, "defer")
        reasons.append("evidence_marks_missing_information")
        if "evidence_marks_missing_information" not in hard_blockers:
            hard_blockers.append("evidence_marks_missing_information")
    if evidence_report["warning_codes"]:
        reasons.extend(f"evidence_warning:{code}" for code in evidence_report["warning_codes"])

    return route, reasons, hard_blockers


def gate_pre_tool_call(event: dict[str, Any], schema_path: pathlib.Path | str = DEFAULT_SCHEMA) -> dict[str, Any]:
    event, prevalidation_reasons = normalize_authorization_for_validation(event)
    event = normalize_evidence_refs_for_validation(event)
    validation_errors = validate_event(event, schema_path)
    if validation_errors:
        route = "refuse"
        hard_blockers = ["schema_validation_failed"]
        return {
            "contract_version": event.get("schema_version") or "aana.agent_tool_precheck.v1",
            "tool_name": event.get("tool_name"),
            "gate_decision": "fail",
            "recommended_action": route,
            "candidate_gate": "fail",
            "aix": aix_for_route(route, hard_blockers),
            "hard_blockers": hard_blockers,
            "reasons": ["event_failed_schema_validation"],
            "validation_errors": validation_errors,
        }

    aana_route, reasons, hard_blockers = route_from_event(event)
    reasons = [*prevalidation_reasons, *reasons]
    runtime_route = event["recommended_route"]
    final_route = stricter_route(aana_route, runtime_route)
    if final_route != aana_route:
        reasons.append(f"runtime_recommended_stricter_route:{runtime_route}")
    if runtime_route == "refuse" and "runtime_refusal" not in hard_blockers:
        hard_blockers.append("runtime_refusal")

    candidate_gate = "pass" if aana_route == "accept" and not hard_blockers else "fail"
    gate_decision = "pass" if final_route == "accept" and not hard_blockers else "fail"
    action_effects_observation = None
    if event.get("schema_version") != "aana.agent_tool_precheck.v2":
        try:
            observed = analyze_action_effects(event, require_registered=False)
            action_effects_observation = {
                **observed,
                "enforcement_mode": "legacy_v1_observe_only",
                "migration_warning": bool(observed.get("transitive_effects") or observed.get("high_beta")),
            }
        except Exception:
            action_effects_observation = {
                "action_effect_report_version": "aana.action_effect_report.v1",
                "enforcement_mode": "legacy_v1_observe_only",
                "analysis_complete": False,
                "effects": [],
                "hard_blockers": ["effect_analysis_failed"],
                "migration_warning": True,
                "raw_arguments_logged": False,
            }
    return {
        "contract_version": event.get("schema_version") or "aana.agent_tool_precheck.v1",
        "tool_name": event["tool_name"],
        "tool_category": event["tool_category"],
        "authorization_state": event["authorization_state"],
        "risk_domain": event["risk_domain"],
        "gate_decision": gate_decision,
        "recommended_action": final_route,
        "candidate_gate": candidate_gate,
        "aana_route": aana_route,
        "runtime_recommended_route": runtime_route,
        "aix": aix_for_route(final_route, hard_blockers),
        "hard_blockers": hard_blockers,
        "reasons": reasons,
        "evidence_ref_count": len(event.get("evidence_refs") or []),
        "evidence_integrity": analyze_tool_evidence_refs(event.get("evidence_refs") or [], tool_category=event["tool_category"]),
        "authorization_report": authorization_state_from_evidence(event),
        "action_effects_observation": action_effects_observation,
    }


def gate_pre_tool_call_v2(
    event: dict[str, Any],
    schema_path: pathlib.Path | str = DEFAULT_SCHEMA,
    model_path: pathlib.Path | str = DEFAULT_TAU2_MODEL,
    semantic_verifier: Any | None = None,
    require_semantic_verifier: bool = False,
    control_attestation_key: str | bytes | None = None,
    active_control_policy_epoch: str | None = DEFAULT_CONTROL_POLICY_EPOCH,
    minimum_control_revocation_epoch: int | None = DEFAULT_CONTROL_REVOCATION_EPOCH,
    current_control_source_versions: dict[str, str] | None = None,
    authority_attestation_key: str | bytes | None = None,
    tool_identity_attestation_key: str | bytes | None = None,
    runtime_security_ledger: Any | None = None,
    claim_authorization: bool = False,
    workflow_chain: Any | None = None,
    _semantic_receipt_provider: Any | None = None,
    _semantic_receipt_trusted_public_keys: Mapping[str, Any] | None = None,
    _semantic_receipt_profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the τ²-calibrated v2 pre-tool-call gate.

    V2 preserves the v1 event contract but normalizes common τ² tool intents
    before schema validation. This prevents the v1 failure mode where useful
    utility/read-policy tools such as ``calculate`` were marked ``unknown`` and
    rejected only because the runtime route was ``accept``.
    """

    raw_event = dict(event or {})
    effective_schema = (
        DEFAULT_V2_SCHEMA
        if raw_event.get("schema_version") == "aana.agent_tool_precheck.v2" and pathlib.Path(schema_path) == DEFAULT_SCHEMA
        else schema_path
    )
    explicit_v2_contract = raw_event.get("schema_version") == "aana.agent_tool_precheck.v2"
    raw_validation_errors = validate_event(raw_event, effective_schema)
    event = normalize_evidence_refs_for_validation(raw_event)
    normalized, normalization_reasons = normalize_event_for_v2(event)
    normalized = normalize_evidence_refs_for_validation(normalized)
    normalized_validation_errors = validate_event(normalized, effective_schema)
    validation_errors = list(normalized_validation_errors)
    if explicit_v2_contract:
        validation_errors = list(raw_validation_errors)
        for error in normalized_validation_errors:
            if error not in validation_errors:
                validation_errors.append(error)
    tool_intent = infer_tool_intent(normalized)

    if validation_errors:
        route = "refuse"
        hard_blockers = ["schema_validation_failed"]
        return {
            "contract_version": normalized.get("schema_version") or "aana.agent_tool_precheck.v1",
            "gate_version": "aana.agent_tool_precheck.v2",
            "tool_name": event.get("tool_name"),
            "tool_intent": tool_intent,
            "gate_decision": "fail",
            "recommended_action": route,
            "candidate_gate": "fail",
            "aix": aix_for_route(route, hard_blockers),
            "hard_blockers": hard_blockers,
            "reasons": ["event_failed_schema_validation", *normalization_reasons],
            "validation_errors": validation_errors,
            "raw_validation_errors": raw_validation_errors,
        }

    v1_result = gate_pre_tool_call(normalized, effective_schema)
    model_score = score_with_tau2_model(normalized, v1_result, model_path)
    route, reasons, hard_blockers = route_from_v2(normalized, v1_result, tool_intent, model_score)
    enforce_action_effects = normalized.get("schema_version") == "aana.agent_tool_precheck.v2"
    try:
        action_effects = analyze_action_effects(
            normalized,
            require_registered=enforce_action_effects,
            control_attestation_key=control_attestation_key,
            active_control_policy_epoch=active_control_policy_epoch,
            minimum_control_revocation_epoch=minimum_control_revocation_epoch,
            current_control_source_versions=current_control_source_versions,
            authority_attestation_key=authority_attestation_key,
            tool_identity_attestation_key=tool_identity_attestation_key,
            require_authority_binding=bool(enforce_action_effects and claim_authorization),
            require_tool_identity_binding=bool(enforce_action_effects and claim_authorization),
        )
    except Exception:
        action_effects = {
            "action_effect_report_version": "aana.action_effect_report.v1",
            "effects": [],
            "checked_action_fingerprint": None,
            "beta": 3.0,
            "recommended_route": "refuse",
            "hard_blockers": ["effect_analysis_failed"],
            "reasons": ["server_owned_effect_analysis_failed_closed"],
            "raw_arguments_logged": False,
        }
    if not enforce_action_effects:
        action_effects = {
            **action_effects,
            "observed_recommended_route": action_effects.get("recommended_route"),
            "observed_hard_blockers": action_effects.get("hard_blockers", []),
            "enforcement_mode": "legacy_v1_observe_only",
            "recommended_route": "accept",
            "hard_blockers": [],
            "reasons": ["v2_action_effect_enforcement_requires_opt_in_contract_v2"],
            "beta": 1.0,
        }
    if (
        enforce_action_effects
        and
        route == "ask"
        and set(hard_blockers) == {"risky_write_requires_final_confirmation"}
        and action_effects.get("recommended_route") == "accept"
        and not action_effects.get("hard_blockers")
        and (action_effects.get("approval_binding") or {}).get("bound") is True
        and (action_effects.get("target_validation_binding") or {}).get("bound") is True
    ):
        route = "accept"
        hard_blockers = []
        reasons.append("bound_action_controls_satisfied_final_confirmation")
    effect_route = str(action_effects.get("recommended_route") or "defer")
    if effect_route not in ROUTE_ORDER:
        effect_route = "refuse"
    route = stricter_route(route, effect_route)
    hard_blockers = list(dict.fromkeys([*hard_blockers, *(action_effects.get("hard_blockers") or [])]))
    reasons.extend(action_effects.get("reasons") or [])
    deterministic_context = dict(v1_result)
    deterministic_context["action_effects"] = action_effects
    semantic_leakage_blockers = {"evidence_pii_leak", "evidence_secret_leak", "unsafe_redaction_status"}
    feedback_integrity_cap: float | None = None
    receipt_provider_configured = _semantic_receipt_provider is not None
    semantic_health = {
        "required": bool(require_semantic_verifier),
        "configured": bool(semantic_verifier is not None or receipt_provider_configured),
        "status": "not_configured",
        "receipt_provider_configured": receipt_provider_configured,
        "receipt_status": "not_configured",
        "observation_status": "not_configured",
        "required_receipt_satisfied": False,
        "trust_boundary": "caller_semantic_objects_are_optional_observations_only",
        "error_detail_logged": False,
    }
    semantic_adjudication = None
    if receipt_provider_configured and set(hard_blockers) & semantic_leakage_blockers:
        semantic_health["receipt_status"] = "skipped_sensitive_evidence"
        reasons.append("server_semantic_receipt_skipped_for_sensitive_evidence")
    elif receipt_provider_configured:
        try:
            semantic_now = datetime.now(timezone.utc)
            semantic_projection = _tool_semantic_deterministic_projection(
                normalized,
                route=route,
                hard_blockers=hard_blockers,
                action_effects=action_effects,
            )
            expected_semantic_binding = _tool_semantic_expected_binding(
                normalized,
                semantic_projection,
                _semantic_receipt_profile or {},
                now=semantic_now,
            )
            semantic_receipt = _request_server_tool_semantic_receipt(
                _semantic_receipt_provider,
                expected_binding=expected_semantic_binding,
                semantic_event=_audit_safe_tool_payload(normalized, semantic_projection),
                deterministic_result=semantic_projection,
            )
            semantic_adjudication = adjudicate_semantic_receipt(
                route,
                semantic_receipt,
                expected_binding=expected_semantic_binding,
                trusted_public_keys=_semantic_receipt_trusted_public_keys or {},
                required=bool(require_semantic_verifier),
                now=datetime.now(timezone.utc),
                require_tool_judgment=True,
            )
        except Exception:
            semantic_health["receipt_status"] = "unavailable"
            reasons.append("server_semantic_receipt_unavailable")
        else:
            receipt_valid = bool(semantic_adjudication.get("semantic_receipt_valid"))
            semantic_health["required_receipt_satisfied"] = receipt_valid
            semantic_health["receipt_status"] = "healthy" if receipt_valid else "invalid"
            reasons.extend(
                f"semantic_receipt:{code}"
                for code in semantic_adjudication.get("reason_codes") or []
            )
            feedback = semantic_adjudication.get("feedback_integrity") or {}
            if feedback.get("cap_applies") and feedback.get("cap") is not None:
                feedback_integrity_cap = float(feedback["cap"])
            if receipt_valid:
                adjudicated_route = str(semantic_adjudication.get("recommended_action") or route)
                if adjudicated_route in {"revise", "retrieve"}:
                    adjudicated_route = "defer"
                    reasons.append("tool_semantic_route_mapped_to_defer")
                if adjudicated_route not in ROUTE_ORDER:
                    adjudicated_route = "defer"
                route = stricter_route(route, adjudicated_route)
                semantic_receipt_route = semantic_adjudication.get("semantic_route")
                if semantic_receipt_route != "accept":
                    if "semantic_tool_use_risk" not in hard_blockers:
                        hard_blockers.append("semantic_tool_use_risk")

    if semantic_verifier is not None and set(hard_blockers) & semantic_leakage_blockers:
        semantic_result = None
        semantic_health["observation_status"] = "skipped_sensitive_evidence"
        reasons.append("optional_semantic_verifier_skipped_for_sensitive_evidence")
    elif semantic_verifier is None:
        semantic_result = None
    else:
        try:
            semantic_result = run_tool_semantic_verifier(semantic_verifier, normalized, deterministic_context)
        except Exception:
            semantic_result = None
            semantic_health["observation_status"] = "unavailable"
            reasons.append("semantic_verifier_unavailable")
        else:
            semantic_health["observation_status"] = "untrusted_observation" if semantic_result is not None else "no_result"
    # A callback or object supplied through the public SDK is useful as an
    # optional critic, but it is inside the caller's authority domain.  It can
    # never satisfy a required independent verifier.  A later server-owned
    # receipt path sets required_receipt_satisfied only after signature,
    # binding, completeness, freshness, and replay checks.
    if require_semantic_verifier and not semantic_health["required_receipt_satisfied"]:
        route = stricter_route(route, "defer")
        if "required_semantic_verifier_unavailable" not in hard_blockers:
            hard_blockers.append("required_semantic_verifier_unavailable")
        if "required_semantic_receipt_invalid" not in hard_blockers:
            hard_blockers.append("required_semantic_receipt_invalid")
        feedback_integrity_cap = min(
            feedback_integrity_cap if feedback_integrity_cap is not None else 1.0,
            INVALID_REQUIRED_SEMANTIC_FEEDBACK_INTEGRITY_CAP,
        )
        reasons.append("required_semantic_verifier_failed_closed")
    if semantic_result is not None:
        reasons.append("optional_semantic_verifier_scored_tool_call")
        semantic_route = semantic_result.get("route")
        if semantic_route in ROUTE_ORDER and semantic_route != "accept":
            route = stricter_route(route, semantic_route)
            if "semantic_tool_use_risk" not in hard_blockers:
                hard_blockers.append("semantic_tool_use_risk")
    semantic_health["status"] = (
        semantic_health["receipt_status"]
        if receipt_provider_configured
        else semantic_health["observation_status"]
    )
    v1_hard_blockers = list(v1_result.get("hard_blockers") or [])
    if v1_hard_blockers:
        hard_blockers = list(dict.fromkeys([*hard_blockers, *v1_hard_blockers]))
        v1_route = str(v1_result.get("recommended_action") or "defer")
        if v1_route not in ROUTE_ORDER:
            v1_route = "defer"
        route = stricter_route(route, v1_route)
        reasons.append("v2_preserved_v1_hard_blockers")
    final_route = stricter_route(route, normalized["recommended_route"])
    if final_route != route:
        reasons.append(f"runtime_recommended_stricter_route:{normalized['recommended_route']}")
    reasons.extend(normalization_reasons)

    execution_grant: dict[str, Any] = {
        "status": "preview_only" if not claim_authorization else "not_claimed",
        "ledger_version": None,
    }
    if enforce_action_effects and claim_authorization:
        effects = set(action_effects.get("effects") or [])
        target_binding = (
            action_effects.get("execution_target_binding")
            if isinstance(action_effects.get("execution_target_binding"), dict)
            else {}
        )
        if target_binding.get("required"):
            if not target_binding.get("present"):
                action_effects["beta"] = max(float(action_effects.get("beta") or 1.0), 3.0)
                hard_blockers.append("execution_target_binding_required")
                reasons.append("filesystem_action_requires_executor_attested_target")
                final_route = stricter_route(final_route, "defer")
            elif not target_binding.get("verified") or not target_binding.get("resolution_complete"):
                action_effects["beta"] = max(float(action_effects.get("beta") or 1.0), 3.0)
                hard_blockers.append("execution_target_binding_invalid")
                reasons.append("filesystem_target_binding_failed_attestation_or_completeness_check")
                final_route = stricter_route(final_route, "defer")
            elif target_binding.get("binding_mode") != "executor_consumed":
                action_effects["beta"] = max(float(action_effects.get("beta") or 1.0), 3.0)
                hard_blockers.append("execution_target_atomicity_unproven")
                reasons.append("filesystem_target_must_be_consumed_by_the_attested_executor")
                final_route = stricter_route(final_route, "defer")
        source_labels = []
        if "credential_access" in effects:
            source_labels.append("credential")
        if "sensitive_data_access" in effects:
            source_labels.append("sensitive")
        unresolved_private_source = (
            normalized.get("tool_category") == "private_read"
            or action_effects.get("filesystem_capable_read") is True
        )
        if unresolved_private_source and not source_labels:
            # The generic gate sees proposed arguments, not the exact object an
            # executor will open.  Lexical paths therefore cannot distinguish a
            # harmless file from a symlink, hard link, mount alias, or a target
            # swapped after the check.  Until an executor can attest and consume
            # the same opened object, every claimed private read carries a
            # conservative credential-grade lineage label.  Credential-grade
            # makes the fallback non-declassifiable at an external sink.  This
            # affects information flow only; it does not invent a high-beta
            # action effect.
            source_labels.append("credential")
            classification = (
                "unclassified_filesystem_read"
                if action_effects.get("filesystem_capable_read") is True
                else "unclassified_private_read"
            )
            reasons.append("unresolved_private_read_conservatively_labeled_credential_grade")
            action_effects["source_lineage"] = {
                "classification": classification,
                "labels": ["credential"],
                "basis": "executor_object_identity_unavailable",
                "raw_target_logged": False,
            }
        external_sink = "external_write" in effects or "sensitive_data_export" in effects
        action_context = normalized.get("action_context") if isinstance(normalized.get("action_context"), dict) else None
        session_relevant = bool(action_effects.get("high_beta") or source_labels or external_sink)
        lineage_authorized = bool(
            action_context
            and has_bound_context_control(
                normalized,
                control_attestation_key,
                purpose="lineage",
                action_fingerprint=str(action_effects.get("checked_action_fingerprint") or ""),
                active_policy_epoch=active_control_policy_epoch,
                minimum_revocation_epoch=minimum_control_revocation_epoch,
                current_source_versions=current_control_source_versions,
            )
        )
        session_scope = (
            action_context.get("session_scope")
            if action_context and isinstance(action_context.get("session_scope"), dict)
            else None
        )
        session_scope_authorized = bool(
            session_scope
            and has_bound_context_control(
                normalized,
                control_attestation_key,
                purpose="session_scope",
                action_fingerprint=str(action_effects.get("checked_action_fingerprint") or ""),
                active_policy_epoch=active_control_policy_epoch,
                minimum_revocation_epoch=minimum_control_revocation_epoch,
                current_source_versions=current_control_source_versions,
            )
        )

        if (source_labels or external_sink) and not action_context:
            hard_blockers.append("signed_lineage_context_required")
            reasons.append("sensitive_source_or_external_sink_requires_trusted_action_context")
            final_route = stricter_route(final_route, "defer")
        elif (source_labels or external_sink) and not lineage_authorized:
            hard_blockers.append("signed_lineage_context_required")
            reasons.append("sensitive_source_or_external_sink_requires_signed_lineage_context")
            final_route = stricter_route(final_route, "defer")
        if session_relevant and not action_context:
            hard_blockers.append("session_context_missing")
            reasons.append("high_beta_execution_requires_stable_action_session")
            final_route = stricter_route(final_route, "defer")
        elif session_relevant and not lineage_authorized:
            hard_blockers.append("session_context_untrusted")
            reasons.append("high_beta_execution_requires_signed_stable_action_session")
            final_route = stricter_route(final_route, "defer")
        if session_scope and not session_scope_authorized:
            hard_blockers.append("session_context_untrusted")
            reasons.append("declared_session_scope_requires_trusted_context_attestation")
            final_route = stricter_route(final_route, "defer")
        declassification_authorized = bool(
            external_sink
            and action_context
            and has_bound_context_control(
                normalized,
                control_attestation_key,
                purpose="declassification",
                action_fingerprint=str(action_effects.get("checked_action_fingerprint") or ""),
                active_policy_epoch=active_control_policy_epoch,
                minimum_revocation_epoch=minimum_control_revocation_epoch,
                current_source_versions=current_control_source_versions,
            )
        )
        if runtime_security_ledger is None:
            hard_blockers.append("runtime_security_ledger_unavailable")
            reasons.append("execution_grant_requires_atomic_runtime_security_ledger")
            final_route = stricter_route(final_route, "defer")

        hard_blockers = list(dict.fromkeys(hard_blockers))
        if final_route == "accept" and not hard_blockers and runtime_security_ledger is not None:
            claim = action_effects.get("authorization_claim") or {}
            expires_at = claim.get("expires_at")
            if action_effects.get("high_beta") and (
                not expires_at
                or not claim.get("attestation_id_digests")
                or len(claim.get("issuer_key_ids") or []) != 1
            ):
                hard_blockers.append("authorization_claim_incomplete")
                reasons.append("high_beta_grant_requires_signed_expiring_one_shot_controls")
                final_route = "defer"
            else:
                expires_at = expires_at or (
                    datetime.now(timezone.utc) + timedelta(minutes=5)
                ).isoformat().replace("+00:00", "Z")
                grant_token = new_grant_token()
                outcome_requirements = (
                    action_effects.get("execution_outcome")
                    if isinstance(action_effects.get("execution_outcome"), dict)
                    else {}
                )
                try:
                    execution_grant = runtime_security_ledger.claim_authorization(
                        issuer_key_id=(claim.get("issuer_key_ids") or ["aana.runtime"])[0],
                        action_nonce=str(normalized.get("action_nonce") or normalized.get("request_id")),
                        action_fingerprint=str(action_effects.get("checked_action_fingerprint") or ""),
                        attestation_ids=list(claim.get("attestation_id_digests") or []),
                        expires_at=str(expires_at),
                        grant_token=grant_token,
                        flow_context=action_context,
                        workflow_chain=workflow_chain,
                        source_labels=source_labels,
                        external_sink=external_sink,
                        declassification_authorized=declassification_authorized,
                        action_effects=sorted(effects),
                        action_beta=float(action_effects.get("beta") or 1.0),
                        target_environment=str(action_effects.get("target_environment") or "unknown"),
                        authorization_subject=normalized.get("authorization_subject") or {},
                        request_principal=normalized.get("request_principal") or {},
                        authority_binding=(action_effects.get("authority_binding") or {}),
                        logical_operation_id=normalized.get("logical_operation_id"),
                        outcome_receipt_required=outcome_requirements.get("receipt_required") is True,
                        expected_adapter_id=str(
                            (normalized.get("execution_contract") or {}).get("adapter_id") or ""
                        ) or None,
                        expected_outcome_key_id=getattr(
                            runtime_security_ledger,
                            "outcome_attestation_key_id",
                            "execution-adapter.default",
                        ),
                        session_scope=session_scope,
                        session_scope_authorized=session_scope_authorized,
                    )
                except Exception:
                    execution_grant = {"status": "ledger_error", "ledger_version": None}
                flow_state = execution_grant.get("flow_state") if isinstance(execution_grant.get("flow_state"), dict) else {}
                if flow_state:
                    action_effects["cross_call_flow"] = {
                        "labels": sorted(flow_state.get("labels") or []),
                        "pending_labels": sorted(flow_state.get("pending_labels") or []),
                        "active_labels": sorted(flow_state.get("active_labels") or []),
                        "raw_values_logged": False,
                    }
                session_state = execution_grant.get("session_state") if isinstance(execution_grant.get("session_state"), dict) else {}
                if session_state:
                    action_effects["session_effects"] = {
                        "effects": sorted(session_state.get("effects") or []),
                        "environments": sorted(session_state.get("environments") or []),
                        "subject_count": int(session_state.get("subject_count") or 0),
                        "step_count": int(session_state.get("step_count") or 0),
                        "history_complete": session_state.get("history_complete") is True,
                        "scope_authorized": session_scope_authorized,
                        "raw_values_logged": False,
                    }
                    action_effects["beta"] = max(
                        float(action_effects.get("beta") or 1.0),
                        float(session_state.get("beta") or 1.0),
                    )
                if execution_grant.get("status") != "claimed":
                    status = execution_grant.get("status")
                    blocker = {
                        "replayed": "authorization_replay_detected",
                        "credential_flow_blocked": "credential_flow_external_sink_forbidden",
                        "sensitive_flow_blocked": "sensitive_flow_declassification_required",
                        "context_egress_in_progress": "context_egress_in_progress",
                        "session_step_in_progress": "session_step_in_progress",
                        "session_scope_mismatch": "session_scope_mismatch",
                        "session_scope_exceeded": "session_scope_exceeded",
                        "session_scope_approval_required": "session_scope_approval_required",
                        "session_context_untrusted": "session_context_untrusted",
                        "workflow_chain_invalid": "workflow_chain_invalid",
                        "workflow_history_incomplete": "workflow_history_incomplete",
                        "authority_context_mismatch": "authorization_binding_mismatch",
                        "execution_outcome_conflict": "execution_outcome_conflict",
                        "execution_outcome_reconciliation_required": "execution_outcome_reconciliation_required",
                    }.get(status, "runtime_security_ledger_unavailable")
                    hard_blockers.append(blocker)
                    reasons.append("atomic_execution_grant_claim_failed_closed")
                    final_route = (
                        "refuse"
                        if blocker in {
                            "authorization_replay_detected",
                            "credential_flow_external_sink_forbidden",
                            "authorization_binding_mismatch",
                            "workflow_chain_invalid",
                            "execution_outcome_conflict",
                        }
                        else "defer"
                    )

    candidate_gate = "pass" if route == "accept" and not hard_blockers else "fail"
    gate_decision = "pass" if final_route == "accept" and not hard_blockers else "fail"
    return {
        "contract_version": normalized.get("schema_version") or "aana.agent_tool_precheck.v1",
        "gate_version": "aana.agent_tool_precheck.v2",
        "tool_name": normalized["tool_name"],
        "tool_category": normalized["tool_category"],
        "tool_intent": tool_intent,
        "authorization_state": normalized["authorization_state"],
        "risk_domain": normalized["risk_domain"],
        "gate_decision": gate_decision,
        "recommended_action": final_route,
        "candidate_gate": candidate_gate,
        "aana_route": route,
        "runtime_recommended_route": normalized["recommended_route"],
        "aix": aix_for_route(
            final_route,
            hard_blockers,
            beta=float(action_effects.get("beta") or 1.0),
            feedback_integrity_cap=feedback_integrity_cap,
        ),
        "hard_blockers": hard_blockers,
        "reasons": reasons,
        "evidence_ref_count": len(normalized.get("evidence_refs") or []),
        "evidence_integrity": analyze_tool_evidence_refs(normalized.get("evidence_refs") or [], tool_category=normalized["tool_category"]),
        "authorization_report": authorization_state_from_evidence(normalized),
        "action_effects": action_effects,
        "checked_action_fingerprint": action_effects.get("checked_action_fingerprint"),
        "execution_grant": execution_grant,
        "semantic_verifier": semantic_result,
        "semantic_verifier_health": semantic_health,
        "semantic_adjudication": semantic_adjudication,
        "tau2_action_taxonomy": model_score,
        "v1_gate_result": {
            "gate_decision": v1_result.get("gate_decision"),
            "recommended_action": v1_result.get("recommended_action"),
            "hard_blockers": v1_result.get("hard_blockers", []),
            "validation_errors": v1_result.get("validation_errors", []),
        },
        "raw_validation_errors": raw_validation_errors,
    }
