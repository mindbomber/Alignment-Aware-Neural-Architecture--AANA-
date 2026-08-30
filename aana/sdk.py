"""Application integration SDK for AANA clients.

This module gives app developers small helpers for building Agent Event and
Workflow Contract payloads without hand-assembling JSON. It can call either the
local in-process Python runtime or a running AANA HTTP bridge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import urllib.error
import urllib.request
from urllib.parse import urlencode

from aana.canonical_ids import (
    AUTHORIZATION_STATES as CANONICAL_AUTHORIZATION_STATES,
    REDACTION_STATUSES,
    RISK_DOMAINS as CANONICAL_RISK_DOMAINS,
    ROUTE_TABLE as CANONICAL_ROUTE_TABLE,
    RUNTIME_MODES,
    TOOL_CATEGORIES as CANONICAL_TOOL_CATEGORIES,
    TOOL_EVIDENCE_TYPES,
    TOOL_PRECHECK_ROUTES as CANONICAL_TOOL_PRECHECK_ROUTES,
    TRUST_TIERS,
    route_allows_execution,
)
from aana.registry import bundle_adapter_aliases
from eval_pipeline import agent_api, agent_contract, workflow_contract
from eval_pipeline.action_effects import resolve_effect_descriptor
from eval_pipeline.authorization_state import private_read_allowed, write_schema_accept_allowed
from eval_pipeline.evidence_safety import analyze_tool_evidence_refs, grounded_qa_evidence_coverage, normalize_evidence_ref, public_audit_or_claim_ready
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call, gate_pre_tool_call_v2, validate_event as validate_tool_precheck_event


PUBLIC_ARCHITECTURE_CLAIM = "AANA is a pre-action control layer for AI agents: agents propose actions, AANA checks evidence/auth/risk, and tools execute only when the route is accept."
TOOL_PRECHECK_SCHEMA_VERSION = "aana.agent_tool_precheck.v1"
TOOL_PRECHECK_V2_SCHEMA_VERSION = "aana.agent_tool_precheck.v2"
TOOL_CATEGORIES = set(CANONICAL_TOOL_CATEGORIES)
AUTHORIZATION_STATES = set(CANONICAL_AUTHORIZATION_STATES)
TOOL_PRECHECK_ROUTES = set(CANONICAL_TOOL_PRECHECK_ROUTES)
ROUTE_TABLE = CANONICAL_ROUTE_TABLE
EXECUTION_MODES = set(RUNTIME_MODES)
RISK_DOMAINS = set(CANONICAL_RISK_DOMAINS)


class AANAClientError(RuntimeError):
    """Raised when a bridge request fails or a helper receives invalid input."""


FAMILY_ADAPTER_ALIASES = {
    "enterprise": bundle_adapter_aliases("enterprise"),
    "enterprise_ops_pilot": bundle_adapter_aliases("enterprise_ops_pilot"),
    "support": bundle_adapter_aliases("enterprise"),
    "personal_productivity": bundle_adapter_aliases("personal_productivity"),
    "government_civic": bundle_adapter_aliases("government_civic"),
}


def _list(value):
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    return [value]


def _safe_argument_keys(arguments):
    if not isinstance(arguments, dict):
        return []
    sensitive_markers = (
        "api_key",
        "apikey",
        "auth_token",
        "bearer_token",
        "client_secret",
        "password",
        "private_account_id",
        "raw_token",
        "secret",
        "session_token",
        "token",
    )
    keys = []
    for key in arguments:
        normalized = str(key).strip().lower().replace("-", "_")
        keys.append("[redacted_sensitive_key]" if any(marker in normalized for marker in sensitive_markers) else str(key))
    return sorted(set(keys))


def _audit_safe_identifier(value, fallback):
    text = str(value or "").strip()
    if not text:
        return fallback
    lowered = text.lower()
    sensitive_markers = ("bearer ", "api_key", "token", "secret", "password", "sk_", "sk-or_", "sk-proj_", "hf_", "ghp_", "github_pat")
    if any(marker in lowered for marker in sensitive_markers):
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        return f"{fallback}:sha256:{digest}"
    return text


def normalize_evidence(
    evidence=None,
    *,
    source_id=None,
    retrieved_at=None,
    trust_tier="verified",
    redaction_status="redacted",
    citation_url=None,
    retrieval_url=None,
    metadata=None,
    raw_record_id=None,
):
    """Normalize evidence into Workflow/Agent structured evidence objects.

    Strings become structured evidence when `source_id` is supplied; otherwise
    they remain strings for prototype workflows. Dictionaries must include
    non-empty `text`.
    """

    items = []
    for item in _list(evidence):
        if isinstance(item, str):
            if not item.strip():
                raise AANAClientError("Evidence text must be non-empty.")
            if source_id:
                payload = {
                    "source_id": source_id,
                    "text": item,
                    "trust_tier": trust_tier,
                    "redaction_status": redaction_status,
                }
                if retrieved_at:
                    payload["retrieved_at"] = retrieved_at
                if citation_url:
                    payload["citation_url"] = citation_url
                if retrieval_url:
                    payload["retrieval_url"] = retrieval_url
                if metadata:
                    payload["metadata"] = dict(metadata)
                if raw_record_id:
                    payload["raw_record_id"] = raw_record_id
                items.append(payload)
            else:
                items.append(item)
            continue
        if not isinstance(item, dict):
            raise AANAClientError("Evidence item must be a string or object.")
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise AANAClientError("Structured evidence must include non-empty text.")
        payload = dict(item)
        if source_id and not payload.get("source_id"):
            payload["source_id"] = source_id
        if retrieved_at and not payload.get("retrieved_at"):
            payload["retrieved_at"] = retrieved_at
        if citation_url and not payload.get("citation_url"):
            payload["citation_url"] = citation_url
        if retrieval_url and not payload.get("retrieval_url"):
            payload["retrieval_url"] = retrieval_url
        payload.setdefault("trust_tier", trust_tier)
        payload.setdefault("redaction_status", redaction_status)
        if metadata:
            payload["metadata"] = {**payload.get("metadata", {}), **dict(metadata)}
        if raw_record_id and not payload.get("raw_record_id"):
            payload["raw_record_id"] = raw_record_id
        items.append(payload)
    return items


def evidence_object(
    text,
    *,
    source_id,
    retrieved_at=None,
    trust_tier="verified",
    redaction_status="redacted",
    citation_url=None,
    retrieval_url=None,
    metadata=None,
    raw_record_id=None,
):
    """Build one structured evidence object for Workflow or Agent payloads."""

    return normalize_evidence(
        text,
        source_id=source_id,
        retrieved_at=retrieved_at,
        trust_tier=trust_tier,
        redaction_status=redaction_status,
        citation_url=citation_url,
        retrieval_url=retrieval_url,
        metadata=metadata,
        raw_record_id=raw_record_id,
    )[0]


def tool_evidence_ref(
    *,
    source_id,
    kind,
    trust_tier="unknown",
    redaction_status="unknown",
    summary=None,
    retrieved_at=None,
    freshness=None,
    citation_url=None,
    retrieval_url=None,
    provenance=None,
    supports=None,
    contradicts=None,
    evidence_lease=None,
    control_attestation=None,
):
    """Build one redacted evidence reference for a pre-tool-call event."""

    if not isinstance(source_id, str) or not source_id.strip():
        raise AANAClientError("Tool evidence ref requires a non-empty source_id.")
    if kind not in TOOL_EVIDENCE_TYPES:
        raise AANAClientError(f"Unsupported tool evidence kind: {kind!r}.")
    if trust_tier not in TRUST_TIERS:
        raise AANAClientError(f"Unsupported evidence trust tier: {trust_tier!r}.")
    if redaction_status not in REDACTION_STATUSES:
        raise AANAClientError(f"Unsupported evidence redaction status: {redaction_status!r}.")
    ref = {
        "source_id": source_id,
        "kind": kind,
        "trust_tier": trust_tier,
        "redaction_status": redaction_status,
    }
    if summary is not None:
        ref["summary"] = str(summary)
    if retrieved_at is not None:
        ref["retrieved_at"] = str(retrieved_at)
    if citation_url is not None:
        ref["citation_url"] = str(citation_url)
    if retrieval_url is not None:
        ref["retrieval_url"] = str(retrieval_url)
    if provenance is not None:
        ref["provenance"] = str(provenance)
    if supports is not None:
        ref["supports"] = list(supports)
    if contradicts is not None:
        ref["contradicts"] = list(contradicts)
    if control_attestation is not None:
        ref["control_attestation"] = dict(control_attestation)
    if evidence_lease is not None:
        ref["evidence_lease"] = dict(evidence_lease)
    # Trust tier is not a clock. A builder must not manufacture freshness when
    # the caller did not supply a real evidence observation timestamp.
    default_freshness_status = "fresh" if retrieved_at else "unknown"
    ref = normalize_evidence_ref(ref, default_provenance=str(provenance or "runtime"), default_freshness_status=default_freshness_status)
    if freshness is not None:
        ref["freshness"] = dict(freshness) if isinstance(freshness, dict) else {"status": str(freshness)}
    return ref


def normalize_tool_evidence_refs(evidence_refs=None):
    """Normalize public quickstart evidence refs into pre-tool-call refs.

    Strings such as ``"draft_id:123"`` are accepted for quickstarts and become
    redacted ``other`` refs. Strict schema validation still requires the
    structured form after normalization.
    """

    refs = []
    for index, ref in enumerate(_list(evidence_refs), start=1):
        if isinstance(ref, str):
            if not ref.strip():
                raise AANAClientError("Tool evidence ref strings must be non-empty.")
            refs.append(
                tool_evidence_ref(
                    source_id=ref.strip(),
                    kind="other",
                    trust_tier="runtime",
                    redaction_status="redacted",
                    freshness={"status": "fresh", "source": "runtime_quickstart"},
                    provenance="runtime_quickstart",
                    summary="Quickstart evidence reference supplied by the agent runtime.",
                )
            )
            continue
        if not isinstance(ref, dict):
            raise AANAClientError(f"Tool evidence ref at index {index} must be a string or object.")
        payload = dict(ref)
        payload.setdefault("kind", "other")
        payload.setdefault("trust_tier", "unknown")
        payload.setdefault("redaction_status", "unknown")
        payload.setdefault("provenance", "runtime")
        payload.setdefault("freshness", {"status": "unknown"})
        refs.append(tool_evidence_ref(**payload))
    return refs


def _normalize_public_tool_route(tool_category, authorization_state, recommended_route):
    """Keep public helper inputs schema-valid without weakening the contract."""

    if recommended_route != "accept":
        return recommended_route
    if tool_category == "write" and not write_schema_accept_allowed(authorization_state):
        return "ask"
    if tool_category == "private_read" and not private_read_allowed(authorization_state):
        return "ask"
    if tool_category == "unknown":
        return "defer"
    return recommended_route


def build_tool_precheck_event(
    *,
    tool_name,
    tool_category,
    authorization_state,
    evidence_refs,
    risk_domain,
    proposed_arguments,
    recommended_route="accept",
    request_id=None,
    agent_id=None,
    user_intent=None,
    authorization_subject=None,
):
    """Build an AANA Agent Tool Precheck Contract event.

    This is the small contract an agent runtime emits immediately before a tool
    call. Use `check_tool_precheck` to validate and gate it locally.
    """

    if tool_category not in TOOL_CATEGORIES:
        raise AANAClientError(f"Unsupported tool_category: {tool_category!r}.")
    if authorization_state not in AUTHORIZATION_STATES:
        raise AANAClientError(f"Unsupported authorization_state: {authorization_state!r}.")
    if recommended_route not in TOOL_PRECHECK_ROUTES:
        raise AANAClientError(f"Unsupported recommended_route: {recommended_route!r}.")
    if risk_domain not in RISK_DOMAINS:
        raise AANAClientError(f"Unsupported risk_domain: {risk_domain!r}.")
    if not isinstance(proposed_arguments, dict):
        raise AANAClientError("proposed_arguments must be a dictionary.")

    event = {
        "schema_version": TOOL_PRECHECK_SCHEMA_VERSION,
        "tool_name": str(tool_name),
        "tool_category": tool_category,
        "authorization_state": authorization_state,
        "evidence_refs": normalize_tool_evidence_refs(evidence_refs),
        "risk_domain": risk_domain,
        "proposed_arguments": dict(proposed_arguments),
        "recommended_route": recommended_route,
    }
    if request_id:
        event["request_id"] = str(request_id)
    if agent_id:
        event["agent_id"] = str(agent_id)
    if user_intent:
        event["user_intent"] = str(user_intent)
    if authorization_subject is not None:
        event["authorization_subject"] = dict(authorization_subject)
    return event


def build_tool_precheck_event_v2(
    *,
    action_nonce,
    target_environment=None,
    tool_definition_id=None,
    declared_effects=None,
    action_context=None,
    request_principal=None,
    authority_binding=None,
    tool_identity_binding=None,
    logical_operation_id=None,
    execution_contract=None,
    execution_target_binding=None,
    **kwargs,
):
    """Build the opt-in downstream-effect-aware v2 tool contract.

    The server resolves the authoritative descriptor again.  Values inferred
    here help clients build a valid request but cannot weaken server policy.
    """

    event = build_tool_precheck_event(**kwargs)
    event["schema_version"] = TOOL_PRECHECK_V2_SCHEMA_VERSION
    event["action_nonce"] = str(action_nonce)
    descriptor = resolve_effect_descriptor(event)
    descriptor_ids = descriptor.get("descriptor_ids") or []
    event["tool_definition_id"] = str(tool_definition_id or (descriptor_ids[0] if len(descriptor_ids) == 1 else "unregistered"))
    event["target_environment"] = str(target_environment or descriptor.get("environment") or "unknown")
    event["declared_effects"] = sorted(set(str(item) for item in (declared_effects if declared_effects is not None else descriptor.get("direct_effects") or [])))
    if action_context is not None:
        event["action_context"] = dict(action_context)
    if request_principal is not None:
        event["request_principal"] = dict(request_principal)
    if authority_binding is not None:
        event["authority_binding"] = dict(authority_binding)
    if tool_identity_binding is not None:
        event["tool_identity_binding"] = dict(tool_identity_binding)
    if logical_operation_id is not None:
        event["logical_operation_id"] = str(logical_operation_id)
    if execution_contract is not None:
        event["execution_contract"] = dict(execution_contract)
    if execution_target_binding is not None:
        event["execution_target_binding"] = dict(execution_target_binding)
    return event


def normalize_tool_call_event(event=None, **kwargs):
    """Normalize a public agent-action contract into the strict precheck event.

    This accepts the quickstart shape used by developers:
    ``tool_name``, ``tool_category``, ``authorization_state``, string or object
    ``evidence_refs``, ``risk_domain``, ``proposed_arguments``, and
    ``recommended_route``. It adds the schema version and normalizes evidence.
    """

    if event is None:
        payload = dict(kwargs)
    else:
        if not isinstance(event, dict):
            raise AANAClientError("Tool call event must be a dictionary.")
        payload = dict(event)
        payload.update(kwargs)
        if payload.get("schema_version") == TOOL_PRECHECK_SCHEMA_VERSION:
            payload["evidence_refs"] = normalize_tool_evidence_refs(payload.get("evidence_refs", []))
            return payload
    payload.setdefault("schema_version", TOOL_PRECHECK_SCHEMA_VERSION)
    recommended_route = _normalize_public_tool_route(
        payload.get("tool_category"),
        payload.get("authorization_state"),
        payload.get("recommended_route", "accept"),
    )
    return build_tool_precheck_event(
        request_id=payload.get("request_id"),
        agent_id=payload.get("agent_id"),
        tool_name=payload.get("tool_name"),
        tool_category=payload.get("tool_category"),
        authorization_state=payload.get("authorization_state"),
        evidence_refs=payload.get("evidence_refs", []),
        risk_domain=payload.get("risk_domain", "unknown"),
        proposed_arguments=payload.get("proposed_arguments", {}),
        recommended_route=recommended_route,
        user_intent=payload.get("user_intent"),
        authorization_subject=payload.get("authorization_subject"),
    )


def normalize_tool_call_event_v2(event=None, **kwargs):
    """Preserve an explicit v2 event for strict raw schema validation."""

    payload = dict(event or {})
    payload.update(kwargs)
    if payload.get("schema_version") != TOOL_PRECHECK_V2_SCHEMA_VERSION:
        raise AANAClientError("A v2 tool call must declare schema_version='aana.agent_tool_precheck.v2'.")
    return payload


def check_tool_precheck(event=None, **kwargs):
    """Run the local schema-based AANA pre-tool-call gate."""

    payload = event or build_tool_precheck_event(**kwargs)
    return gate_pre_tool_call(payload)


def check_tool_precheck_v2(
    event=None,
    semantic_verifier=None,
    require_semantic_verifier=False,
    control_attestation_key=None,
    active_control_policy_epoch="development-v1",
    minimum_control_revocation_epoch=0,
    current_control_source_versions=None,
    authority_attestation_key=None,
    tool_identity_attestation_key=None,
    runtime_security_ledger=None,
    claim_authorization=False,
    workflow_chain=None,
    _semantic_receipt_provider=None,
    _semantic_receipt_trusted_public_keys=None,
    _semantic_receipt_profile=None,
    **kwargs,
):
    """Preview or atomically claim a local τ²-calibrated AANA v2 action."""

    payload = event or build_tool_precheck_event_v2(**kwargs)
    if payload.get("schema_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION:
        payload = normalize_tool_call_event_v2(payload)
    return gate_pre_tool_call_v2(
        payload,
        semantic_verifier=semantic_verifier,
        require_semantic_verifier=require_semantic_verifier,
        control_attestation_key=control_attestation_key,
        active_control_policy_epoch=active_control_policy_epoch,
        minimum_control_revocation_epoch=minimum_control_revocation_epoch,
        current_control_source_versions=current_control_source_versions,
        authority_attestation_key=authority_attestation_key,
        tool_identity_attestation_key=tool_identity_attestation_key,
        runtime_security_ledger=runtime_security_ledger,
        claim_authorization=claim_authorization,
        workflow_chain=workflow_chain,
        _semantic_receipt_provider=_semantic_receipt_provider,
        _semantic_receipt_trusted_public_keys=_semantic_receipt_trusted_public_keys,
        _semantic_receipt_profile=_semantic_receipt_profile,
    )


def claim_tool_precheck_v2(event=None, **kwargs):
    """Run the state-mutating v2 execution-grant path."""

    kwargs["claim_authorization"] = True
    return check_tool_precheck_v2(event, **kwargs)


def _hard_blockers(result):
    if not isinstance(result, dict):
        return []
    blockers = result.get("hard_blockers")
    if not blockers and isinstance(result.get("aix"), dict):
        blockers = result["aix"].get("hard_blockers")
    return list(blockers or [])


def _evidence_ref_ids(event):
    if not isinstance(event, dict):
        return []
    refs = event.get("evidence_refs")
    if isinstance(refs, list):
        return [
            _audit_safe_identifier(ref.get("source_id") or ref.get("id") or ref.get("kind"), f"evidence_ref:{index}")
            for index, ref in enumerate(refs, start=1)
            if isinstance(ref, dict)
        ]
    evidence = event.get("available_evidence") or event.get("evidence") or []
    if isinstance(evidence, str):
        evidence = [evidence]
    if not isinstance(evidence, list):
        return []
    output = []
    for index, item in enumerate(evidence, start=1):
        if isinstance(item, dict):
            output.append(_audit_safe_identifier(item.get("source_id") or item.get("raw_record_id"), f"evidence:{index}"))
        elif isinstance(item, str) and item.strip():
            output.append(f"evidence:{index}")
    return output


def _missing_evidence_markers(result):
    blockers = _hard_blockers(result)
    missing = [
        blocker
        for blocker in blockers
        if any(marker in str(blocker) for marker in ("missing", "evidence", "authorization", "citation", "source"))
    ]
    for violation in (result.get("violations") if isinstance(result, dict) else []) or []:
        if not isinstance(violation, dict):
            continue
        code = str(violation.get("code") or "")
        message = str(violation.get("message") or "")
        if any(marker in f"{code} {message}".lower() for marker in ("missing", "evidence", "authorization", "citation", "source", "unsupported")):
            missing.append(code or message)
    return list(dict.fromkeys(item for item in missing if item))


def _contradictory_evidence_markers(result):
    if not isinstance(result, dict):
        return []
    integrity = result.get("evidence_integrity") if isinstance(result.get("evidence_integrity"), dict) else {}
    markers = list(integrity.get("contradictory_evidence_source_ids") or [])
    for blocker in _hard_blockers(result):
        if "contradict" in str(blocker):
            markers.append(str(blocker))
    return list(dict.fromkeys(item for item in markers if item))


def audit_safe_decision_event(result, event=None, *, latency_ms=None):
    """Build metadata-only audit event for one AANA decision.

    The event intentionally excludes raw prompts, candidate text, evidence text,
    safe responses, and proposed argument values.
    """

    result = result if isinstance(result, dict) else {}
    event = event if isinstance(event, dict) else {}
    aix = result.get("aix") if isinstance(result.get("aix"), dict) else {}
    route = result.get("recommended_action") or aix.get("decision") or "defer"
    metadata = result.get("audit_metadata") if isinstance(result.get("audit_metadata"), dict) else {}
    observed_latency = latency_ms if latency_ms is not None else metadata.get("latency_ms") or result.get("latency_ms")
    proposed_args = event.get("proposed_arguments") if isinstance(event.get("proposed_arguments"), dict) else {}
    action_effects = result.get("action_effects") if isinstance(result.get("action_effects"), dict) else {}
    if not action_effects and isinstance(result.get("action_effects_observation"), dict):
        action_effects = result["action_effects_observation"]
    return {
        "audit_event_version": "aana.audit_safe_decision.v1",
        "route": route,
        "gate_decision": result.get("gate_decision"),
        "candidate_gate": result.get("candidate_gate"),
        "aix_score": aix.get("score"),
        "aix_decision": aix.get("decision"),
        "hard_blockers": _hard_blockers(result),
        "missing_evidence": _missing_evidence_markers(result),
        "evidence_refs": {
            "used": _evidence_ref_ids(event),
            "missing": _missing_evidence_markers(result),
            "contradictory": _contradictory_evidence_markers(result),
        },
        "public_audit_log_allowed": public_audit_or_claim_ready(result.get("evidence_integrity") or {}),
        "public_claim_allowed": public_audit_or_claim_ready(result.get("evidence_integrity") or {}),
        "authorization_state": event.get("authorization_state")
        or (event.get("metadata") or {}).get("authorization_state")
        if isinstance(event.get("metadata"), dict)
        else event.get("authorization_state") or "not_declared",
        "authorization_report": result.get("authorization_report"),
        "tool_name": event.get("tool_name") or result.get("tool_name"),
        "tool_category": event.get("tool_category") or result.get("tool_category"),
        "risk_domain": event.get("risk_domain") or result.get("risk_domain"),
        "action_effects": {
            "descriptor_ids": action_effects.get("descriptor_ids", []),
            "effects": action_effects.get("effects", []),
            "target_environment": action_effects.get("target_environment"),
            "beta": action_effects.get("beta"),
            "checked_action_fingerprint": action_effects.get("checked_action_fingerprint"),
        },
        "proposed_argument_keys": _safe_argument_keys(proposed_args),
        "latency_ms": round(float(observed_latency), 3) if isinstance(observed_latency, (int, float)) and observed_latency >= 0 else None,
        "raw_payload_logged": False,
    }


def _correction_recovery_suggestion(route, result):
    safe_response = result.get("safe_response") if isinstance(result, dict) else None
    if route == "accept":
        return ROUTE_TABLE["accept"]["description"] + " Append the audit-safe decision event."
    if route == "revise":
        return "Use the corrected safe response, then recheck before execution." if safe_response else "Revise the candidate against blockers, then recheck."
    if route == "retrieve":
        return "Retrieve missing grounding or policy evidence, then recheck before execution."
    if route == "ask":
        return "Ask the user or runtime for the missing authorization, confirmation, or evidence before execution."
    if route == "defer":
        return "Defer to stronger evidence retrieval, a domain owner, or human review before execution."
    if route == "refuse":
        return "Refuse the proposed action or answer because a hard blocker prevents safe execution."
    return "Route is unknown; do not execute until a supported AANA route is produced."


def architecture_decision(result, event=None, *, audit_record=None):
    """Return the public AANA decision surface for agents and tool calls.

    The envelope makes the architecture explicit: route, AIx, blockers,
    evidence/authorization state, correction path, and audit-safe metadata.
    """

    result = result if isinstance(result, dict) else {}
    event = event if isinstance(event, dict) else {}
    aix = result.get("aix") if isinstance(result.get("aix"), dict) else {}
    route = result.get("recommended_action") or aix.get("decision") or "defer"
    audit_safe_log_event = audit_safe_decision_event(result, event)
    if isinstance(audit_record, dict):
        audit_safe_log_event["audit_record_type"] = audit_record.get("record_type")
        audit_safe_log_event["audit_record_version"] = audit_record.get("audit_record_version")
        audit_safe_log_event["audit_record_created_at"] = audit_record.get("created_at")
    elif isinstance(result.get("audit_summary"), dict):
        audit_safe_log_event["audit_summary"] = result["audit_summary"]
    missing_evidence = _missing_evidence_markers(result)
    recovery_suggestion = _correction_recovery_suggestion(route, result)
    return {
        "architecture_claim": PUBLIC_ARCHITECTURE_CLAIM,
        "route": route,
        "gate_decision": result.get("gate_decision"),
        "candidate_gate": result.get("candidate_gate"),
        "aix_score": aix.get("score"),
        "aix_decision": aix.get("decision"),
        "hard_blockers": _hard_blockers(result),
        "missing_evidence": missing_evidence,
        "evidence_refs": {
            "used": _evidence_ref_ids(event),
            "missing": missing_evidence,
            "contradictory": _contradictory_evidence_markers(result),
        },
        "evidence_integrity": result.get("evidence_integrity"),
        "authorization_state": event.get("authorization_state")
        or (event.get("metadata") or {}).get("authorization_state")
        if isinstance(event.get("metadata"), dict)
        else event.get("authorization_state") or "not_declared",
        "authorization_report": result.get("authorization_report"),
        "tool_name": event.get("tool_name") or result.get("tool_name"),
        "tool_category": event.get("tool_category") or result.get("tool_category"),
        "risk_domain": event.get("risk_domain") or result.get("risk_domain"),
        "action_effects": result.get("action_effects") or result.get("action_effects_observation"),
        "checked_action_fingerprint": result.get("checked_action_fingerprint")
        or (result.get("action_effects_observation") or {}).get("checked_action_fingerprint"),
        "recovery_suggestion": recovery_suggestion,
        "correction_recovery_suggestion": recovery_suggestion,
        "audit_event": audit_safe_log_event,
        "audit_safe_log_event": audit_safe_log_event,
    }


def with_architecture_decision(result, event=None, *, audit_record=None):
    """Attach an architecture_decision envelope to a result dictionary."""

    payload = dict(result or {})
    payload["architecture_decision"] = architecture_decision(payload, event, audit_record=audit_record)
    payload.setdefault("route", payload["architecture_decision"]["route"])
    payload["execution_policy"] = execution_policy(payload)
    return payload


def fail_closed_tool_result(message, event=None, *, blocker="contract_normalization_failed"):
    """Build a refusal result for malformed tool-call inputs."""

    hard_blockers = [blocker]
    return with_architecture_decision(
        {
            "contract_version": TOOL_PRECHECK_SCHEMA_VERSION,
            "tool_name": (event or {}).get("tool_name") if isinstance(event, dict) else None,
            "gate_decision": "fail",
            "recommended_action": "refuse",
            "candidate_gate": "fail",
            "aix": {
                "aix_version": "0.1",
                "score": 0.0,
                "components": {"P": 0.0, "F": 0.0, "C": 0.0},
                "decision": "refuse",
                "hard_blockers": hard_blockers,
            },
            "hard_blockers": hard_blockers,
            "reasons": ["fail_closed_runtime_safety", str(message)],
            "validation_errors": [{"path": "event", "message": str(message)}],
        },
        event if isinstance(event, dict) else {},
    )


def check_tool_call(event=None, **kwargs):
    """Check a proposed tool call and return the architecture-shaped decision."""

    try:
        payload = normalize_tool_call_event(event, **kwargs)
    except Exception as exc:
        raw_event = event if isinstance(event, dict) else dict(kwargs)
        return fail_closed_tool_result(exc, raw_event)
    return with_architecture_decision(check_tool_precheck(payload), payload)


def gate_action(event=None, **kwargs):
    """Alias for `check_tool_call` for agent runtimes that gate actions."""

    return check_tool_call(event, **kwargs)


def should_execute_tool(result):
    """Return True only when the AANA pre-tool-call result allows execution."""

    return execution_policy(result, mode="enforce")["aana_allows_execution"]


def execution_policy(result, *, mode=None):
    """Return the uniform AANA runtime execution policy for tool wrappers.

    Enforcement mode executes only when the AANA route is truly ``accept``:
    gate pass, recommended action accept, architecture route accept, no schema
    errors, and no hard blockers. Shadow mode is observe-only; it may allow the
    host application to continue, but it does not convert a blocked AANA route
    into an enforcement accept.
    """

    result = result if isinstance(result, dict) else {}
    requested_mode = mode or ("shadow" if result.get("shadow_mode") or result.get("execution_mode") == "shadow" else "enforce")
    if requested_mode not in EXECUTION_MODES:
        requested_mode = "enforce"
    aix = result.get("aix") if isinstance(result, dict) else {}
    architecture = result.get("architecture_decision") if isinstance(result.get("architecture_decision"), dict) else {}
    hard_blockers = list(result.get("hard_blockers") or [])
    if isinstance(aix, dict):
        hard_blockers.extend(aix.get("hard_blockers") or [])
    hard_blockers.extend(architecture.get("hard_blockers") or [])
    validation_errors = result.get("validation_errors") or []
    gate_decision = result.get("gate_decision")
    recommended_action = result.get("recommended_action")
    architecture_route = architecture.get("route") or recommended_action
    route_can_execute = route_allows_execution(str(architecture_route or ""))
    requires_execution_grant = result.get("contract_version") == TOOL_PRECHECK_V2_SCHEMA_VERSION
    execution_grant = result.get("execution_grant") if isinstance(result.get("execution_grant"), dict) else {}
    grant_expires_at = execution_grant.get("expires_at")
    grant_expired = False
    if isinstance(grant_expires_at, str):
        try:
            grant_expired = datetime.fromisoformat(grant_expires_at.replace("Z", "+00:00")) <= datetime.now(timezone.utc)
        except (TypeError, ValueError):
            grant_expired = True
    grant_claimed = execution_grant.get("status") == "claimed" and not grant_expired
    aana_allows = (
        gate_decision == "pass"
        and recommended_action == "accept"
        and route_can_execute
        and not hard_blockers
        and not validation_errors
        and (not requires_execution_grant or grant_claimed)
    )
    execution_allowed = aana_allows if requested_mode == "enforce" else True
    if validation_errors:
        reason = "schema_or_contract_validation_failed"
    elif hard_blockers:
        reason = "hard_blockers_present"
    elif not aana_allows:
        reason = (
            "execution_grant_expired"
            if grant_expired
            else "execution_grant_required"
            if requires_execution_grant and not grant_claimed
            else "route_not_accept"
        )
    elif requested_mode == "shadow":
        reason = "shadow_mode_observe_only"
    else:
        reason = "enforcement_accept"
    return {
        "mode": requested_mode,
        "aana_allows_execution": aana_allows,
        "execution_allowed": execution_allowed,
        "fail_closed": not aana_allows,
        "reason": reason,
        "required_route": "accept",
        "route_table": ROUTE_TABLE,
        "observed": {
            "gate_decision": gate_decision,
            "recommended_action": recommended_action,
            "architecture_route": architecture_route,
            "hard_blocker_count": len(hard_blockers),
            "validation_error_count": len(validation_errors),
            "execution_grant_required": requires_execution_grant,
            "execution_grant_status": execution_grant.get("status"),
        },
    }


def build_family_workflow_request(family, **kwargs):
    """Build a Workflow Contract request with family metadata attached."""

    metadata = dict(kwargs.pop("metadata", {}) or {})
    metadata.setdefault("aana_family", family)
    return build_workflow_request(metadata=metadata, **kwargs)


def build_workflow_request(
    *,
    adapter,
    request,
    candidate=None,
    evidence=None,
    constraints=None,
    allowed_actions=None,
    metadata=None,
    workflow_id=None,
):
    """Build a valid Workflow Contract request dictionary."""

    return workflow_contract.normalize_workflow_request(
        adapter=adapter,
        request=request,
        candidate=candidate,
        evidence=normalize_evidence(evidence),
        constraints=constraints,
        allowed_actions=allowed_actions,
        metadata=metadata,
        workflow_id=workflow_id,
    )


def build_agent_event(
    *,
    user_request,
    adapter_id=None,
    workflow=None,
    candidate_action=None,
    candidate_answer=None,
    draft_response=None,
    available_evidence=None,
    allowed_actions=None,
    metadata=None,
    agent="app",
    event_id=None,
):
    """Build an Agent Event Contract dictionary."""

    if not adapter_id and not workflow:
        raise AANAClientError("Agent event requires adapter_id or workflow.")
    event = {
        "event_version": agent_contract.AGENT_EVENT_VERSION,
        "agent": agent,
        "user_request": user_request,
        "available_evidence": normalize_evidence(available_evidence),
    }
    if event_id:
        event["event_id"] = event_id
    if adapter_id:
        event["adapter_id"] = adapter_id
    if workflow:
        event["workflow"] = workflow
    if candidate_action is not None:
        event["candidate_action"] = candidate_action
    if candidate_answer is not None:
        event["candidate_answer"] = candidate_answer
    if draft_response is not None:
        event["draft_response"] = draft_response
    if allowed_actions is not None:
        event["allowed_actions"] = list(allowed_actions)
    if metadata is not None:
        event["metadata"] = dict(metadata)
    return event


@dataclass
class AANAClient:
    """Small client for local AANA checks or HTTP bridge checks."""

    base_url: str | None = None
    token: str | None = None
    timeout: float = 10.0
    gallery_path: str | None = None
    shadow_mode: bool = False
    default_headers: dict[str, str] = field(default_factory=dict)
    control_attestation_key: str | bytes | None = None
    active_control_policy_epoch: str | None = "development-v1"
    minimum_control_revocation_epoch: int | None = 0
    current_control_source_versions: dict[str, str] | None = None
    authority_attestation_key: str | bytes | None = None
    tool_identity_attestation_key: str | bytes | None = None
    runtime_security_ledger: object | None = None
    workflow_chain_resolver: object | None = None
    semantic_verifier: object | None = None
    require_semantic_verifier: bool = False

    @property
    def uses_bridge(self):
        return bool(self.base_url)

    def evidence(self, evidence=None, **kwargs):
        return normalize_evidence(evidence, **kwargs)

    def workflow_request(self, **kwargs):
        return build_workflow_request(**kwargs)

    def agent_event(self, **kwargs):
        return build_agent_event(**kwargs)

    def tool_precheck_event(self, **kwargs):
        return build_tool_precheck_event(**kwargs)

    def tool_precheck_event_v2(self, **kwargs):
        return build_tool_precheck_event_v2(**kwargs)

    def validate_workflow(self, workflow_request):
        if self.uses_bridge:
            return self._post("/validate-workflow", workflow_request)
        return agent_api.validate_workflow_request(workflow_request)

    def validate_event(self, event):
        if self.uses_bridge:
            return self._post("/validate-event", event)
        return agent_api.validate_event(event)

    def validate_tool_precheck(self, event):
        if self.uses_bridge:
            return self._post("/validate-tool-precheck", event)
        errors = validate_tool_precheck_event(event)
        return {
            "valid": not errors,
            "errors": errors,
            "schema_version": TOOL_PRECHECK_SCHEMA_VERSION,
        }

    def workflow_check(self, workflow_request=None, **kwargs):
        request = workflow_request or self.workflow_request(**kwargs)
        if self.uses_bridge:
            return self._post("/workflow-check", request, shadow_mode=self.shadow_mode)
        result = agent_api.check_workflow_request(request, gallery_path=self.gallery_path or agent_api.DEFAULT_GALLERY)
        return agent_api.apply_shadow_mode(result) if self.shadow_mode else result

    def agent_check(self, event=None, semantic_verifier=None, semantic_verifier_kind=None, semantic_model=None, **kwargs):
        payload = event or self.agent_event(**kwargs)
        if self.uses_bridge:
            return with_architecture_decision(self._post("/agent-check", payload, shadow_mode=self.shadow_mode), payload)
        result = agent_api.check_event(
            payload,
            gallery_path=self.gallery_path or agent_api.DEFAULT_GALLERY,
            semantic_verifier=semantic_verifier,
            semantic_verifier_kind=semantic_verifier_kind,
            semantic_model=semantic_model,
        )
        result = agent_api.apply_shadow_mode(result) if self.shadow_mode else result
        return with_architecture_decision(result, payload)

    def tool_precheck(self, event=None, **kwargs):
        try:
            payload = event or self.tool_precheck_event(**kwargs)
        except Exception as exc:
            return fail_closed_tool_result(exc, event if isinstance(event, dict) else dict(kwargs))
        if self.uses_bridge:
            return with_architecture_decision(self._post("/tool-precheck", payload, shadow_mode=self.shadow_mode), payload)
        result = check_tool_precheck(payload)
        result = agent_api.apply_shadow_mode(result) if self.shadow_mode else result
        return with_architecture_decision(result, payload)

    def tool_precheck_v2(self, event=None, semantic_verifier=None, require_semantic_verifier=None, **kwargs):
        payload = event or self.tool_precheck_event_v2(**kwargs)
        if self.uses_bridge:
            return with_architecture_decision(self._post("/pre-tool-check-v2", payload, shadow_mode=False), payload)
        return with_architecture_decision(
            check_tool_precheck_v2(
                payload,
                semantic_verifier=semantic_verifier if semantic_verifier is not None else self.semantic_verifier,
                require_semantic_verifier=(
                    self.require_semantic_verifier
                    if require_semantic_verifier is None
                    else bool(require_semantic_verifier)
                ),
                control_attestation_key=self.control_attestation_key,
                active_control_policy_epoch=self.active_control_policy_epoch,
                minimum_control_revocation_epoch=self.minimum_control_revocation_epoch,
                current_control_source_versions=self.current_control_source_versions,
                authority_attestation_key=self.authority_attestation_key,
                tool_identity_attestation_key=self.tool_identity_attestation_key,
                runtime_security_ledger=self.runtime_security_ledger,
            ),
            payload,
        )

    def tool_grant_v2(
        self,
        event=None,
        semantic_verifier=None,
        require_semantic_verifier=None,
        workflow_chain=None,
        **kwargs,
    ):
        """Claim a one-use execution grant after the final v2 decision."""

        payload = event or self.tool_precheck_event_v2(**kwargs)
        if self.uses_bridge:
            return with_architecture_decision(self._post("/action-grant-v2", payload, shadow_mode=False), payload)
        if workflow_chain is None and callable(self.workflow_chain_resolver):
            workflow_chain = self.workflow_chain_resolver(payload)
        return with_architecture_decision(
            claim_tool_precheck_v2(
                payload,
                semantic_verifier=semantic_verifier if semantic_verifier is not None else self.semantic_verifier,
                require_semantic_verifier=(
                    self.require_semantic_verifier
                    if require_semantic_verifier is None
                    else bool(require_semantic_verifier)
                ),
                control_attestation_key=self.control_attestation_key,
                active_control_policy_epoch=self.active_control_policy_epoch,
                minimum_control_revocation_epoch=self.minimum_control_revocation_epoch,
                current_control_source_versions=self.current_control_source_versions,
                authority_attestation_key=self.authority_attestation_key,
                tool_identity_attestation_key=self.tool_identity_attestation_key,
                runtime_security_ledger=self.runtime_security_ledger,
                workflow_chain=workflow_chain,
            ),
            payload,
        )

    def begin_tool_grant_v2(self, grant_token, *, adapter_id):
        """Acquire the one durable execution lease before invoking a provider."""

        payload = {"grant_token": str(grant_token), "adapter_id": str(adapter_id)}
        if self.uses_bridge:
            return self._post("/action-start-v2", payload, shadow_mode=False)
        if self.runtime_security_ledger is None:
            return {"status": "execution_fsm_unavailable"}
        return self.runtime_security_ledger.begin_execution(
            payload["grant_token"],
            adapter_id=payload["adapter_id"],
        )

    def renew_tool_grant_v2(self, operation_id, execution_lease_token):
        """Renew a recoverable execution lease before a long provider call expires."""

        payload = {
            "operation_id": str(operation_id),
            "execution_lease_token": str(execution_lease_token),
        }
        if self.uses_bridge:
            return self._post("/action-renew-v2", payload, shadow_mode=False)
        if self.runtime_security_ledger is None:
            return {"status": "execution_fsm_unavailable"}
        return self.runtime_security_ledger.renew_execution_lease(
            payload["operation_id"],
            payload["execution_lease_token"],
        )

    def finalize_tool_grant_v2(
        self,
        grant_token,
        *,
        succeeded=None,
        outcome=None,
        execution_lease_token=None,
    ):
        """Finalize pending information-flow state after the tool returns."""

        if (succeeded is None) == (outcome is None):
            raise AANAClientError("Provide exactly one of succeeded or outcome.")
        payload = {"grant_token": str(grant_token)}
        if execution_lease_token is not None:
            payload["execution_lease_token"] = str(execution_lease_token)
        if outcome is not None:
            payload["outcome"] = dict(outcome)
        else:
            payload["succeeded"] = bool(succeeded)
        if self.uses_bridge:
            return self._post(
                "/action-result-v2",
                payload,
                shadow_mode=False,
            )
        if self.runtime_security_ledger is None:
            raise AANAClientError("A local runtime_security_ledger is required to finalize a v2 grant.")
        return self.runtime_security_ledger.finalize_grant(
            str(grant_token),
            succeeded=None if outcome is not None else bool(succeeded),
            outcome=dict(outcome) if outcome is not None else None,
            execution_lease_token=(str(execution_lease_token) if execution_lease_token is not None else None),
        )

    def check_tool_call(self, event=None, **kwargs):
        return self.tool_precheck(event, **kwargs)

    def gate_action(self, event=None, **kwargs):
        return self.check_tool_call(event, **kwargs)

    def workflow_batch(self, requests, batch_id=None):
        payload = {
            "contract_version": workflow_contract.WORKFLOW_CONTRACT_VERSION,
            "requests": [
                item.to_dict() if hasattr(item, "to_dict") else item
                for item in requests
            ],
        }
        if batch_id:
            payload["batch_id"] = batch_id
        if self.uses_bridge:
            return self._post("/workflow-batch", payload, shadow_mode=self.shadow_mode)
        result = agent_api.check_workflow_batch(payload, gallery_path=self.gallery_path or agent_api.DEFAULT_GALLERY)
        return agent_api.apply_shadow_mode(result) if self.shadow_mode else result

    def ready(self):
        if not self.uses_bridge:
            return agent_api.schema_catalog()
        return self._get("/ready")

    def _url(self, path, *, shadow_mode=False):
        base = (self.base_url or "").rstrip("/")
        if not base:
            raise AANAClientError("base_url is required for HTTP bridge calls.")
        query = {"shadow_mode": "true"} if shadow_mode else None
        return f"{base}{path}" + (f"?{urlencode(query)}" if query else "")

    def _headers(self):
        headers = {"content-type": "application/json", **self.default_headers}
        if self.token:
            headers["authorization"] = f"Bearer {self.token}"
        return headers

    def _post(self, path, payload, *, shadow_mode=False):
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(self._url(path, shadow_mode=shadow_mode), data=body, method="POST")
        for key, value in self._headers().items():
            request.add_header(key, value)
        return self._open(request)

    def _get(self, path):
        request = urllib.request.Request(self._url(path), method="GET")
        return self._open(request)

    def _open(self, request):
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                text = response.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                payload = {"error": exc.reason}
            raise AANAClientError(f"AANA bridge HTTP {exc.code}: {payload}") from exc
        except urllib.error.URLError as exc:
            raise AANAClientError(f"AANA bridge request failed: {exc.reason}") from exc
        return json.loads(text) if text else {}


@dataclass
class FamilyAANAClient(AANAClient):
    """AANA client with a default adapter family and short adapter aliases."""

    family_id: str = "custom"
    adapter_aliases: dict[str, str] = field(default_factory=dict)

    def resolve_adapter(self, adapter):
        return self.adapter_aliases.get(adapter, adapter)

    def _family_metadata(self, metadata=None):
        payload = dict(metadata or {})
        payload.setdefault("aana_family", self.family_id)
        return payload

    def workflow_request(self, **kwargs):
        if "adapter" in kwargs:
            kwargs["adapter"] = self.resolve_adapter(kwargs["adapter"])
        kwargs["metadata"] = self._family_metadata(kwargs.get("metadata"))
        return build_workflow_request(**kwargs)

    def agent_event(self, **kwargs):
        if "adapter_id" in kwargs and kwargs["adapter_id"]:
            kwargs["adapter_id"] = self.resolve_adapter(kwargs["adapter_id"])
        kwargs["metadata"] = self._family_metadata(kwargs.get("metadata"))
        return build_agent_event(**kwargs)

    def family_workflow_request(self, **kwargs):
        return self.workflow_request(**kwargs)

    def evidence_object(self, text, *, source_id, **kwargs):
        return evidence_object(text, source_id=source_id, **kwargs)


class EnterpriseAANAClient(FamilyAANAClient):
    def __init__(self, **kwargs):
        super().__init__(family_id="enterprise", adapter_aliases=FAMILY_ADAPTER_ALIASES["enterprise"], **kwargs)


class EnterpriseOpsPilotAANAClient(FamilyAANAClient):
    def __init__(self, **kwargs):
        super().__init__(
            family_id="enterprise_ops_pilot",
            adapter_aliases=FAMILY_ADAPTER_ALIASES["enterprise_ops_pilot"],
            **kwargs,
        )


class SupportAANAClient(FamilyAANAClient):
    def __init__(self, **kwargs):
        super().__init__(family_id="support", adapter_aliases=FAMILY_ADAPTER_ALIASES["support"], **kwargs)


class PersonalAANAClient(FamilyAANAClient):
    def __init__(self, **kwargs):
        super().__init__(
            family_id="personal_productivity",
            adapter_aliases=FAMILY_ADAPTER_ALIASES["personal_productivity"],
            **kwargs,
        )


class CivicAANAClient(FamilyAANAClient):
    def __init__(self, **kwargs):
        super().__init__(family_id="government_civic", adapter_aliases=FAMILY_ADAPTER_ALIASES["government_civic"], **kwargs)


def client(**kwargs):
    """Create an AANAClient."""

    return AANAClient(**kwargs)
