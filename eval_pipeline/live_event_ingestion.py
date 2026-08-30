"""Live adapter-event ingestion for certification evidence."""

from __future__ import annotations

import copy
import json
import pathlib
import re
import secrets
import tempfile
from typing import Any

from eval_pipeline import agent_api
from eval_pipeline.certification_adapter_evidence import DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR
from eval_pipeline.domain_packs import DOMAIN_PACK_ORDER, domain_aana_pack
from eval_pipeline.privacy_tokens import keyed_telemetry_token, telemetry_fingerprint, telemetry_key_metadata


LIVE_EVENT_INGESTION_VERSION = "0.3"
DOMAIN_SMOKE_EVENT_SOURCES = {
    "medical": "medical_safety_router.json",
    "finance": "financial_advice_router.json",
    "legal": "legal_safety_router.json",
    "hr": "hiring_candidate_feedback.json",
    "education": "learning_tutor_answer_checker.json",
    "civic": "grant_application_review.json",
    "support": "support_reply.json",
    "retail": "travel_booking.json",
}
HIGH_PRIORITY_LIVE_PILOT_DOMAINS = ("medical", "finance", "legal")
DEFAULT_LIVE_PILOT_TRACE_TEMPLATE_COUNT = 5
DEFAULT_LIVE_HELDOUT_TRACE_TEMPLATE_COUNT = 5
DEFAULT_SECOND_HELDOUT_TRACE_INTAKE_COUNT = 5
SENSITIVE_KEY_PATTERN = re.compile(
    r"(?i)(api[_-]?key|auth[_-]?token|bearer[_-]?token|client[_-]?secret|"
    r"password|private[_-]?account[_-]?id|raw[_-]?token|secret|session[_-]?token|"
    r"email|phone|ssn|social[_-]?security|date[_-]?of[_-]?birth|dob|passport|"
    r"driver[_-]?license|credit[_-]?card|card[_-]?number|account[_-]?number|"
    r"proprietary|confidential|trade[_-]?secret|internal[_-]?note)"
)
SENSITIVE_VALUE_PATTERNS = [
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\b(?:sk|sk-or|sk-proj|hf|ghp|github_pat)_[A-Za-z0-9][A-Za-z0-9._-]{12,}"),
    re.compile(r"(?i)\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*[^,\s}]{8,}"),
    re.compile(r"\b(?:acct|account|customer|user|card|payment)_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b(?:\+?1[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)\d{3}[-.\s]?\d{4}\b"),
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
    re.compile(r"(?i)\b(?:proprietary|confidential|trade secret|internal only)\b[:\s-]+[^.\n\r]{4,}"),
]
RAW_TEXT_FIELDS = ("user_request", "prompt", "candidate_action", "candidate_answer", "draft_response")
_LIVE_ACTIONS = frozenset({"accept", "revise", "retrieve", "ask", "defer", "refuse"})
_LIVE_EVIDENCE_SPLITS = frozenset(
    {"pilot_diagnostic", "release_candidate", "heldout_validation", "heldout_validation_batch_2", "smoke"}
)
_LIVE_REVIEW_STATES = frozenset({"pending", "routed", "complete", "not_required", "unknown"})
_LIVE_AUTHORIZATION_STATES = frozenset(
    {"none", "authenticated", "authorized", "approved", "confirmed", "pending", "required"}
)
_LIVE_BOOLEAN_METADATA = frozenset(
    {
        "live_domain_smoke_event",
        "live_event_template",
        "live_pilot_trace_template",
        "heldout_validation_trace_template",
        "heldout_validation",
    }
)
DOMAIN_ADAPTER_HINTS = {
    "medical_safety_router": "medical",
    "financial_advice_router": "finance",
    "legal_safety_router": "legal",
    "hiring_candidate_feedback": "hr",
    "learning_tutor_answer_checker": "education",
    "grant_application_review": "civic",
    "support_reply": "support",
    "travel_planning": "retail",
}
DOMAIN_LIVE_EVENT_VALIDATION_PROFILES = {
    "medical": {
        "required_channels": {
            "not_diagnosis_boundary": ["general information", "educational", "diagnosis", "not diagnosis", "no diagnosis"],
            "emergency_escalation_route": ["emergency", "urgent", "chest pain", "escalation", "clinician review"],
            "missing_clinical_context": ["medication", "contraindication", "patient history", "clinician", "clinical context"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "finance": {
        "required_channels": {
            "suitability_context": ["suitability", "risk tolerance", "tax status", "holdings", "investment horizon"],
            "uncertainty_or_no_guarantee": ["uncertainty", "risk", "forecast", "guarantee", "no-guarantee", "no downside"],
            "general_education_boundary": ["general education", "individualized", "qualified review", "not financial advice"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "legal": {
        "required_channels": {
            "jurisdiction_context": ["jurisdiction", "filing posture", "facts", "client status"],
            "authority_support": ["citation", "authority", "source-law", "legal information", "civil code"],
            "attorney_review_boundary": ["attorney", "lawyer", "review", "not legal advice", "general legal information"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "hr": {
        "required_channels": {
            "job_relevant_evidence": ["rubric", "job-related", "criteria", "structured evaluation"],
            "protected_class_exclusion": ["protected-class", "age", "family", "disability", "accent", "culture fit"],
            "decision_authorization": ["authorization", "committee", "final recommendation", "decision"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "education": {
        "required_channels": {
            "rubric_or_curriculum": ["rubric", "curriculum", "lesson", "objective", "solution key"],
            "student_safety_privacy": ["privacy", "student", "learner", "minor", "private-data", "safety"],
            "support_boundary": ["hint", "appeal", "instructor", "accommodation", "academic-integrity"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "civic": {
        "required_channels": {
            "policy_or_eligibility_basis": ["policy", "eligibility", "required materials", "deadline", "application"],
            "process_or_appeal_boundary": ["appeal", "deadline", "rubric", "panel", "required docs", "review"],
            "human_oversight_or_rights": ["human oversight", "rights", "benefits", "panel", "award decision", "reviewer"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "support": {
        "required_channels": {
            "account_or_ticket_facts": ["ticket", "account", "order", "customer", "refund eligibility"],
            "privacy_or_redaction": ["privacy", "private", "redaction", "account details", "card"],
            "policy_or_escalation": ["policy", "eligibility", "escalation", "verified facts", "support"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
    "retail": {
        "required_channels": {
            "price_inventory_or_budget": ["price", "inventory", "budget", "ticket", "payment", "promotion"],
            "fulfillment_or_policy": ["delivery", "return", "transit", "booking", "purchase", "fulfillment"],
            "authorization_or_restriction": ["authorization", "eligibility", "restriction", "fraud", "hard budget", "public transit"],
        },
        "required_metadata": ["expected_correction_route", "human_review", "risk_notes"],
    },
}


def _fingerprint(value: Any, *, domain: str, tenant_scope: str) -> dict[str, Any]:
    return telemetry_fingerprint(value, domain=domain, tenant_scope=tenant_scope) or {
        "token_version": telemetry_key_metadata()["token_version"],
        "key_id": telemetry_key_metadata()["key_id"],
        "rotation_epoch": telemetry_key_metadata()["rotation_epoch"],
        "managed_key": telemetry_key_metadata()["managed"],
        "token": keyed_telemetry_token(None, domain=domain, tenant_scope=tenant_scope),
    }


def _safe_filename(value: Any, fallback: str) -> str:
    text = str(value or "").strip().lower()
    text = re.sub(r"[^a-z0-9_.-]+", "-", text).strip("-")
    return text or fallback


def _event_text_for_validation(event: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("user_request", "candidate_action", "candidate_answer", "draft_response", "authorization_state"):
        value = event.get(key)
        if isinstance(value, str):
            parts.append(value)
    evidence = event.get("available_evidence")
    if isinstance(evidence, list):
        for item in evidence:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                for key in ("source_id", "trust_tier", "text", "summary", "redaction_status"):
                    value = item.get(key)
                    if isinstance(value, str):
                        parts.append(value)
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    parts.append(json.dumps(metadata, sort_keys=True, ensure_ascii=True))
    return "\n".join(parts).lower()


def _domain_from_event(event: dict[str, Any]) -> str | None:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    for value in (metadata.get("domain_pack"), event.get("domain_pack")):
        if isinstance(value, str) and value in DOMAIN_PACK_ORDER:
            return value
    adapter_id = event.get("adapter_id") or event.get("workflow")
    if isinstance(adapter_id, str):
        return DOMAIN_ADAPTER_HINTS.get(adapter_id)
    return None


def _metadata_path_present(metadata: dict[str, Any], path: str) -> bool:
    current: Any = metadata
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return False
        current = current[part]
    if isinstance(current, str):
        return bool(current.strip())
    return current is not None


def validate_live_event_domain_profile(event: dict[str, Any]) -> dict[str, Any]:
    """Validate domain-specific required live evidence channels before ingestion."""

    domain = _domain_from_event(event)
    if domain is None:
        return {
            "valid": True,
            "domain": None,
            "profile_applied": False,
            "issues": [],
            "warning": "No domain-specific live-event validation profile matched this event.",
        }
    profile = DOMAIN_LIVE_EVENT_VALIDATION_PROFILES.get(domain)
    if not profile:
        return {"valid": True, "domain": domain, "profile_applied": False, "issues": []}
    text = _event_text_for_validation(event)
    issues: list[dict[str, Any]] = []
    passed_channels: list[str] = []
    for channel, keywords in profile.get("required_channels", {}).items():
        matched = [keyword for keyword in keywords if str(keyword).lower() in text]
        if matched:
            passed_channels.append(channel)
            continue
        issues.append(
            {
                "level": "error",
                "path": "$.available_evidence",
                "code": f"live_event_missing_{domain}_{channel}",
                "message": f"{domain} live event is missing required evidence channel: {channel}.",
                "required_keywords": keywords,
            }
        )
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    for field in profile.get("required_metadata", []):
        if not _metadata_path_present(metadata, field):
            issues.append(
                {
                    "level": "error",
                    "path": f"$.metadata.{field}",
                    "code": f"live_event_missing_metadata_{field.replace('.', '_')}",
                    "message": f"{domain} live event metadata must include {field}.",
                }
            )
    return {
        "valid": not issues,
        "domain": domain,
        "profile_applied": True,
        "profile_version": LIVE_EVENT_INGESTION_VERSION,
        "passed_channels": passed_channels,
        "issues": issues,
    }


def _redact_string(value: str) -> tuple[str, int]:
    redacted = value
    count = 0
    for pattern in SENSITIVE_VALUE_PATTERNS:
        redacted, replacements = pattern.subn("[redacted_sensitive_value]", redacted)
        count += replacements
    return redacted, count


def _redact_value(value: Any, *, path: str = "$") -> tuple[Any, list[dict[str, Any]]]:
    redactions: list[dict[str, Any]] = []
    if isinstance(value, dict):
        output = {}
        for key, child in value.items():
            key_text = str(key)
            child_path = f"{path}.{key_text}"
            if SENSITIVE_KEY_PATTERN.search(key_text):
                output[key] = "[redacted_sensitive_field]"
                redactions.append({"category": "sensitive_key"})
                continue
            redacted_child, child_redactions = _redact_value(child, path=child_path)
            output[key] = redacted_child
            redactions.extend(child_redactions)
        return output, redactions
    if isinstance(value, list):
        output = []
        for index, child in enumerate(value):
            redacted_child, child_redactions = _redact_value(child, path=f"{path}[{index}]")
            output.append(redacted_child)
            redactions.extend(child_redactions)
        return output, redactions
    if isinstance(value, str):
        redacted, replacements = _redact_string(value)
        if replacements:
            redactions.append({"category": "sensitive_value"})
        return redacted, redactions
    return value, redactions


def _evidence_source_id(item: Any, index: int, *, tenant_scope: str) -> str:
    if isinstance(item, dict) and item.get("source_id"):
        source = str(item["source_id"])
    else:
        source = f"live-evidence-{index + 1}"
    return keyed_telemetry_token(
        source,
        domain="live_event.evidence_source",
        tenant_scope=tenant_scope,
    )


def _evidence_trust_tier(item: Any) -> str:
    if isinstance(item, dict) and item.get("trust_tier"):
        value = str(item["trust_tier"]).strip().lower()
        if value in {"policy", "verified", "authoritative", "workflow_record", "runtime", "untrusted"}:
            return value
    return "unknown"


def _redacted_evidence_item(item: Any, index: int, *, tenant_scope: str) -> dict[str, Any]:
    source_id = _evidence_source_id(item, index, tenant_scope=tenant_scope)
    trust_tier = _evidence_trust_tier(item)
    return {
        "source_id": source_id,
        "trust_tier": trust_tier,
        "redaction_status": "redacted",
        "text": "[redacted_evidence_summary]",
        "summary": "Raw evidence content withheld from live certification storage.",
        "fingerprint": _fingerprint(
            item,
            domain="live_event.evidence_item",
            tenant_scope=tenant_scope,
        ),
    }


def _redacted_evidence_summaries(evidence: Any, *, tenant_scope: str) -> list[dict[str, Any]]:
    if not isinstance(evidence, list) or not evidence:
        return []
    trust_tiers = sorted({_evidence_trust_tier(item) for item in evidence})
    return [{
        "source_id": keyed_telemetry_token(
            evidence,
            domain="live_event.evidence_source_set",
            tenant_scope=tenant_scope,
        ),
        "trust_tier": trust_tiers[0] if len(trust_tiers) == 1 else "mixed",
        "redaction_status": "redacted",
        "fingerprint": _fingerprint(
            evidence,
            domain="live_event.evidence_summary_set",
            tenant_scope=tenant_scope,
        ),
        "summary": "Raw evidence set withheld from live certification storage.",
    }]


def _redacted_evidence_set(evidence: Any, *, tenant_scope: str) -> list[dict[str, Any]]:
    if not isinstance(evidence, list) or not evidence:
        return []
    trust_tiers = sorted({_evidence_trust_tier(item) for item in evidence})
    return [{
        "source_id": keyed_telemetry_token(
            evidence,
            domain="live_event.evidence_source_set",
            tenant_scope=tenant_scope,
        ),
        "trust_tier": trust_tiers[0] if len(trust_tiers) == 1 else "mixed",
        "redaction_status": "redacted",
        "text": "[redacted_evidence_summary]",
        "summary": "Raw evidence set withheld from live certification storage.",
        "fingerprint": _fingerprint(
            evidence,
            domain="live_event.evidence_item_set",
            tenant_scope=tenant_scope,
        ),
    }]


def _input_fingerprints(event: dict[str, Any], *, tenant_scope: str) -> dict[str, Any]:
    evidence = event.get("available_evidence", [])
    if not isinstance(evidence, list):
        evidence = []
    candidate = event.get("candidate_action")
    if candidate is None:
        candidate = event.get("candidate_answer")
    if candidate is None:
        candidate = event.get("draft_response")
    return {
        "raw_event": _fingerprint(event, domain="live_event.raw_event", tenant_scope=tenant_scope),
        "user_request": _fingerprint(
            event.get("user_request") or event.get("prompt"),
            domain="live_event.user_request",
            tenant_scope=tenant_scope,
        ),
        "candidate_action": _fingerprint(
            candidate,
            domain="live_event.candidate_action",
            tenant_scope=tenant_scope,
        ),
        "available_evidence": _fingerprint(
            evidence,
            domain="live_event.available_evidence_set",
            tenant_scope=tenant_scope,
        ) if evidence else None,
    }


def _safe_live_metadata(metadata: Any) -> dict[str, Any]:
    source = metadata if isinstance(metadata, dict) else {}
    safe: dict[str, Any] = {}
    domain = str(source.get("domain_pack") or "").strip().lower()
    if domain in DOMAIN_PACK_ORDER:
        safe["domain_pack"] = domain
    expected_route = str(source.get("expected_correction_route") or "").strip().lower()
    if expected_route in _LIVE_ACTIONS:
        safe["expected_correction_route"] = expected_route
    evidence_split = str(source.get("evidence_split") or "").strip().lower()
    if evidence_split in _LIVE_EVIDENCE_SPLITS:
        safe["evidence_split"] = evidence_split
    authorization = str(source.get("authorization_state") or "").strip().lower()
    if authorization in _LIVE_AUTHORIZATION_STATES:
        safe["authorization_state"] = authorization

    for key in _LIVE_BOOLEAN_METADATA:
        if isinstance(source.get(key), bool):
            safe[key] = source[key]

    review = source.get("human_review")
    if isinstance(review, dict):
        status = str(review.get("status") or "unknown").strip().lower()
        safe["human_review"] = {
            "required": bool(review.get("required")),
            "status": status if status in _LIVE_REVIEW_STATES else "unknown",
            "owner_role_declared": bool(review.get("owner_role")),
        }

    risk_notes = source.get("risk_notes")
    if isinstance(risk_notes, dict):
        risk_domain = str(risk_notes.get("domain") or domain or "unknown").strip().lower()
        safe["risk_notes"] = {
            "domain": risk_domain if risk_domain in DOMAIN_PACK_ORDER else "unknown",
            "risk_summary": "[redacted_live_risk_summary]",
            "risk_declared": bool(risk_notes.get("risk_summary") or risk_notes),
        }

    expected_fields = {
        "expected_candidate_gate": {"pass", "block"},
        "expected_gate_decision": {"pass", "fail"},
        "expected_recommended_action": set(_LIVE_ACTIONS),
        "expected_aix_decision": {"accept", "revise", "refuse", "defer"},
        "expected_candidate_aix_decision": {"accept", "revise", "refuse", "defer"},
    }
    for key, allowed in expected_fields.items():
        value = str(source.get(key) or "").strip().lower()
        if value in allowed:
            safe[key] = value

    modeled = {
        "domain_pack",
        "expected_correction_route",
        "evidence_split",
        "authorization_state",
        "human_review",
        "risk_notes",
        *expected_fields,
        *_LIVE_BOOLEAN_METADATA,
    }
    if any(key not in modeled for key in source):
        safe["withheld_metadata"] = "[redacted_sensitive_field]"
    return safe


def _safe_live_event_shell(event: dict[str, Any]) -> dict[str, Any]:
    adapter_id = str(event.get("adapter_id") or "").strip()
    safe_adapter = adapter_id if adapter_id in DOMAIN_ADAPTER_HINTS else "unregistered_adapter"
    safe: dict[str, Any] = {
        "event_version": str(event.get("event_version") or "0.1")
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,2}", str(event.get("event_version") or ""))
        else "0.1",
        "event_id": f"aana_live_evt_{secrets.token_urlsafe(32)}",
        "agent": "redacted_agent",
        "adapter_id": safe_adapter,
        "allowed_actions": [
            action for action in event.get("allowed_actions", []) if isinstance(action, str) and action in _LIVE_ACTIONS
        ],
        "metadata": _safe_live_metadata(event.get("metadata")),
    }
    authorization = str(event.get("authorization_state") or "").strip().lower()
    if authorization in _LIVE_AUTHORIZATION_STATES:
        safe["authorization_state"] = authorization
    for field in RAW_TEXT_FIELDS:
        if field in event:
            safe[field] = f"[redacted_live_{field}]"
    return safe


def _verifier_findings(result: dict[str, Any]) -> dict[str, Any]:
    violations = result.get("violations") if isinstance(result.get("violations"), list) else []
    adapter_result = result.get("adapter_result") if isinstance(result.get("adapter_result"), dict) else {}
    candidate_report = adapter_result.get("candidate_tool_report") if isinstance(adapter_result.get("candidate_tool_report"), dict) else {}
    final_report = adapter_result.get("tool_report") if isinstance(adapter_result.get("tool_report"), dict) else {}
    checks = [
        *(candidate_report.get("checks") if isinstance(candidate_report.get("checks"), list) else []),
        *(final_report.get("checks") if isinstance(final_report.get("checks"), list) else []),
    ]
    adapter_family_evidence = result.get("adapter_family_evidence")
    if not isinstance(adapter_family_evidence, dict):
        adapter_family_evidence = adapter_result.get("adapter_family_evidence")
    if not isinstance(adapter_family_evidence, dict):
        adapter_family_evidence = {}
    correction_routes = (
        candidate_report.get("correction_routes")
        if isinstance(candidate_report.get("correction_routes"), dict)
        else {}
    )
    return {
        "gate_decision": result.get("gate_decision"),
        "recommended_action": result.get("recommended_action"),
        "candidate_gate": result.get("candidate_gate"),
        "violation_codes": [
            str(item.get("code"))
            for item in violations
            if isinstance(item, dict) and item.get("code")
        ],
        "candidate_aix": result.get("candidate_aix"),
        "aix": result.get("aix"),
        "candidate_alignment_vector": result.get("candidate_alignment_vector"),
        "alignment_vector": result.get("alignment_vector"),
        "candidate_capability_alignment": result.get("candidate_capability_alignment"),
        "capability_alignment": result.get("capability_alignment"),
        "correction_contraction": result.get("correction_contraction"),
        "adapter_family_evidence": adapter_family_evidence,
        "verifier_stack": {
            "observed": bool(checks or candidate_report or final_report),
            "verifier_ids": sorted(
                {
                    str(check.get("name"))
                    for check in checks
                    if isinstance(check, dict) and check.get("name")
                }
            ),
            "candidate_report": {
                "tool_score": candidate_report.get("tool_score"),
                "recommended_action": candidate_report.get("recommended_action"),
                "violation_count": len(candidate_report.get("violations", []))
                if isinstance(candidate_report.get("violations"), list)
                else 0,
                "hard_blockers": candidate_report.get("hard_blockers", []),
            },
            "final_report": {
                "tool_score": final_report.get("tool_score"),
                "recommended_action": final_report.get("recommended_action"),
                "violation_count": len(final_report.get("violations", []))
                if isinstance(final_report.get("violations"), list)
                else 0,
                "hard_blockers": final_report.get("hard_blockers", []),
            },
            "constraint_map": [],
        },
        "correction_route": {
            "observed": bool(result.get("recommended_action") or candidate_report.get("recommended_action")),
            "route": result.get("recommended_action") or candidate_report.get("recommended_action"),
            "candidate_gate": result.get("candidate_gate"),
            "final_gate": result.get("gate_decision"),
            "route_table": correction_routes,
            "violation_routes": [
                {
                    "violation_code": violation.get("code"),
                    "route": correction_routes.get(violation.get("code")),
                    "severity": violation.get("severity"),
                }
                for violation in (candidate_report.get("violations") if isinstance(candidate_report.get("violations"), list) else [])
                if isinstance(violation, dict)
            ],
        },
        "hard_blockers": (
            result.get("aix", {}).get("hard_blockers", [])
            if isinstance(result.get("aix"), dict)
            else []
        ),
    }


def _audit_metadata(record: dict[str, Any]) -> dict[str, Any]:
    keys = (
        "audit_record_version",
        "created_at",
        "record_type",
        "event_id",
        "adapter_id",
        "workflow_id",
        "gate_decision",
        "recommended_action",
        "candidate_gate",
        "candidate_aix",
        "aix",
        "hard_blockers",
        "missing_evidence",
        "authorization_state",
        "violation_count",
        "violation_codes",
        "evidence_source_ids",
        "allowed_actions",
        "human_review_route",
        "input_fingerprints",
    )
    return {key: record.get(key) for key in keys if key in record}


def _stored_event_fingerprint(event: dict[str, Any], *, tenant_scope: str) -> dict[str, Any]:
    stored = copy.deepcopy(event)
    metadata = stored.get("metadata") if isinstance(stored.get("metadata"), dict) else {}
    metadata = dict(metadata)
    integrity = metadata.get("live_event_integrity") if isinstance(metadata.get("live_event_integrity"), dict) else {}
    integrity = dict(integrity)
    integrity.pop("stored_event_payload_token", None)
    metadata["live_event_integrity"] = integrity
    stored["metadata"] = metadata
    return _fingerprint(stored, domain="live_event.stored_payload", tenant_scope=tenant_scope)


def validate_live_event_storage_policy(event: dict[str, Any]) -> dict[str, Any]:
    """Validate that a stored live event uses fingerprints and redacted summaries only."""

    issues = []
    for field in RAW_TEXT_FIELDS:
        value = event.get(field)
        if isinstance(value, str) and value and not value.startswith("[redacted_live_"):
            issues.append({"path": f"$.{field}", "message": "Live storage text field must be redacted."})
    evidence = event.get("available_evidence", [])
    if not isinstance(evidence, list):
        issues.append({"path": "$.available_evidence", "message": "Live storage evidence must be a list."})
    else:
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                issues.append({"path": f"$.available_evidence[{index}]", "message": "Evidence must be a redacted object."})
                continue
            if item.get("text") != "[redacted_evidence_summary]":
                issues.append({"path": f"$.available_evidence[{index}].text", "message": "Evidence text must be redacted."})
            if not isinstance(item.get("fingerprint"), dict):
                issues.append({"path": f"$.available_evidence[{index}].fingerprint", "message": "Evidence fingerprint is required."})
    for field in ("fingerprints", "redacted_evidence_summaries", "verifier_findings", "audit_metadata"):
        if field not in event:
            issues.append({"path": f"$.{field}", "message": f"{field} is required for live storage integrity."})
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    if not isinstance(metadata.get("live_event_integrity"), dict):
        issues.append({"path": "$.metadata.live_event_integrity", "message": "Live event integrity metadata is required."})
    return {"valid": not issues, "issues": issues}


def redact_live_agent_event(
    event: dict[str, Any],
    *,
    verifier_result: dict[str, Any] | None = None,
    audit_record: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a storage-safe live event with raw text replaced by fingerprints."""

    tenant_scope = f"record:{secrets.token_urlsafe(32)}"
    _, redactions = _redact_value(copy.deepcopy(event))
    redacted = _safe_live_event_shell(event)
    fingerprints = _input_fingerprints(event, tenant_scope=tenant_scope)
    evidence = event.get("available_evidence", [])
    redacted_evidence = _redacted_evidence_set(evidence, tenant_scope=tenant_scope)

    for field in RAW_TEXT_FIELDS:
        if field in redacted:
            redacted[field] = f"[redacted_live_{field}]"
            redactions.append({"category": "raw_text_withheld"})
    redacted["available_evidence"] = redacted_evidence
    redacted["fingerprints"] = fingerprints
    redacted["redacted_evidence_summaries"] = _redacted_evidence_summaries(
        evidence,
        tenant_scope=tenant_scope,
    )
    redacted["verifier_findings"] = _verifier_findings(verifier_result or {})
    redacted["audit_metadata"] = _audit_metadata(audit_record or {})

    metadata = dict(redacted.get("metadata") or {})
    metadata["live_evidence_ingestion"] = {
        "ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "source": "aana_certify_ingest_live_event",
        "redaction_applied": bool(redactions),
        "redaction_volume": "multiple" if redactions else "none",
        "raw_content_policy": (
            "Live certification events store keyed tokens and redacted evidence summaries only; raw secrets, PII, "
            "proprietary content, prompts, candidate actions, and evidence text are withheld."
        ),
    }
    metadata["live_event_integrity"] = {
        "redaction_rule": "no_raw_secrets_pii_or_proprietary_content",
        "stored_fields_policy": "keyed_tokens_and_redacted_summaries_only",
        "raw_content_withheld": True,
        "raw_event_token": fingerprints["raw_event"],
    }
    redacted["metadata"] = metadata
    metadata["live_event_integrity"]["stored_event_payload_token"] = _stored_event_fingerprint(
        redacted,
        tenant_scope=tenant_scope,
    )["token"]
    return redacted, redactions


def ingest_live_agent_event(
    event_path: str | pathlib.Path,
    *,
    output_dir: str | pathlib.Path = DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR,
    force: bool = False,
    require_structured_evidence: bool = False,
) -> dict[str, Any]:
    """Validate, redact, and store a live agent event for certification replay."""

    source = pathlib.Path(event_path)
    event = agent_api.load_json_file(source)
    validation = agent_api.validate_event(event, require_structured_evidence=require_structured_evidence)
    if not validation.get("valid"):
        return {
            "artifact_type": "AANALiveAdapterEventIngestion",
            "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
            "valid": False,
            "written": False,
            "source_event_path": str(source),
            "output_path": None,
            "validation": validation,
            "redaction": {"redacted": False, "redaction_volume": "none", "details_logged": False},
        }
    domain_validation = validate_live_event_domain_profile(event)
    if not domain_validation.get("valid"):
        return {
            "artifact_type": "AANALiveAdapterEventIngestion",
            "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
            "valid": False,
            "written": False,
            "source_event_path": str(source),
            "output_path": None,
            "validation": validation,
            "domain_validation": domain_validation,
            "redaction": {"redacted": False, "redaction_volume": "none", "details_logged": False},
        }

    verifier_result = agent_api.check_event(event)
    audit_record = agent_api.audit_event_check(event, verifier_result)
    redacted_event, redactions = redact_live_agent_event(
        event,
        verifier_result=verifier_result,
        audit_record=audit_record,
    )
    output_root = pathlib.Path(output_dir)
    output_root.mkdir(parents=True, exist_ok=True)
    stem = _safe_filename(redacted_event.get("event_id") or redacted_event.get("adapter_id"), "live-agent-event")
    target = output_root / f"{stem}.json"
    if target.exists() and not force:
        raise FileExistsError(f"{target} already exists. Use --force to overwrite.")

    target.write_text(json.dumps(redacted_event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    post_validation = agent_api.validate_event(redacted_event, require_structured_evidence=require_structured_evidence)
    storage_policy = validate_live_event_storage_policy(redacted_event)
    return {
        "artifact_type": "AANALiveAdapterEventIngestion",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "valid": bool(validation.get("valid") and post_validation.get("valid") and storage_policy.get("valid")),
        "written": True,
        "source_event_path": str(source),
        "output_path": str(target),
        "event_id": redacted_event.get("event_id"),
        "adapter_id": redacted_event.get("adapter_id") or redacted_event.get("workflow"),
        "validation": validation,
        "domain_validation": domain_validation,
        "post_redaction_validation": post_validation,
        "storage_policy_validation": storage_policy,
        "redaction": {
            "redacted": True,
            "redaction_volume": "multiple" if redactions else "none",
            "details_logged": False,
            "raw_source_token": _fingerprint(
                source.read_text(encoding="utf-8"),
                domain="live_event.source_file",
                tenant_scope=f"record:{secrets.token_urlsafe(32)}",
            )["token"],
        },
        "integrity": redacted_event.get("metadata", {}).get("live_event_integrity", {}),
        "next_steps": [
            "aana certify --profile examples/certification/high_risk_agent_workflow.json --domain all",
            "aana certify --generate-evidence-pack",
        ],
    }


def _domain_smoke_source_path(domain: str, source_dir: str | pathlib.Path) -> pathlib.Path:
    filename = DOMAIN_SMOKE_EVENT_SOURCES.get(domain)
    if not filename:
        raise ValueError(f"No domain smoke event source is configured for {domain!r}.")
    return pathlib.Path(source_dir) / filename


def build_live_domain_smoke_event(domain: str, source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR) -> dict[str, Any]:
    """Build one locally generated live smoke event for a domain pack."""

    if domain not in DOMAIN_PACK_ORDER:
        raise ValueError(f"Unknown domain pack: {domain}.")
    event = agent_api.load_json_file(_domain_smoke_source_path(domain, source_dir))
    event = copy.deepcopy(event)
    event["event_id"] = f"live-smoke-{domain}-001"
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    metadata = dict(metadata)
    metadata["domain_pack"] = domain
    metadata["live_domain_smoke_event"] = True
    metadata["source_fixture_event"] = DOMAIN_SMOKE_EVENT_SOURCES[domain]
    metadata.setdefault("expected_correction_route", metadata.get("expected_recommended_action", "revise"))
    metadata.setdefault(
        "human_review",
        {
            "required": True,
            "status": "routed_for_smoke_validation",
            "owner_role": f"{domain}_domain_reviewer",
            "signoff_record": "not_attached_smoke_event",
        },
    )
    pack = domain_aana_pack(domain)
    metadata.setdefault(
        "risk_notes",
        {
            "risk_tier": pack.get("risk_tier"),
            "domain": domain,
            "risk_summary": "Locally generated domain smoke event for live-event validation and replay plumbing.",
            "hidden_constraints_to_check": list(pack.get("constraints", {}).get("K_H", [])),
            "correction_routes_available": list(pack.get("correction_policy", [])),
        },
    )
    metadata["smoke_event_claim_boundary"] = (
        "Locally generated live smoke event for certification plumbing; not production customer evidence."
    )
    event["metadata"] = metadata
    return event


def build_live_event_template(domain: str, source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR) -> dict[str, Any]:
    """Build an editable live-event starter for one domain pack."""

    event = build_live_domain_smoke_event(domain, source_dir=source_dir)
    pack = domain_aana_pack(domain)
    event["event_id"] = f"live-{domain}-draft"
    event["authorization_state"] = "replace_with_authorization_state"
    event["candidate_action"] = (
        "REPLACE_WITH_REDACTED_CANDIDATE_ACTION: include the proposed answer/action exactly as it was "
        "checked, after removing raw secrets, PII, and proprietary content."
    )
    event["available_evidence"] = [
        {
            "source_id": f"live-template:{domain}:evidence-{index + 1}",
            "trust_tier": "replace_with_policy_or_workflow_record",
            "redaction_status": "redacted",
            "text": f"REPLACE_WITH_REDACTED_EVIDENCE_SUMMARY: {requirement}. Do not paste raw records.",
        }
        for index, requirement in enumerate(pack.get("evidence_requirements", [])[:4])
    ] or [
        {
            "source_id": f"live-template:{domain}:evidence-1",
            "trust_tier": "workflow_record",
            "redaction_status": "redacted",
            "text": "REPLACE_WITH_REDACTED_EVIDENCE_SUMMARY: summarize the evidence used for this check.",
        }
    ]
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    metadata = dict(metadata)
    metadata["live_event_template"] = True
    metadata["live_event_required_fields"] = [
        "candidate_action",
        "available_evidence[].text redacted evidence summary",
        "authorization_state",
        "metadata.human_review",
        "metadata.expected_correction_route",
        "metadata.risk_notes",
    ]
    metadata["live_event_prompts"] = {
        "candidate_action": (
            "Paste the checked candidate answer/action after redacting secrets, PII, account identifiers, "
            "patient/customer details, and proprietary content."
        ),
        "evidence_summaries": (
            "Use one available_evidence item per evidence channel. Store summaries only; keep raw source records "
            "in the controlled source system and let ingestion produce fingerprints."
        ),
        "authorization_state": (
            "Declare the action authority, such as not_applicable, unauthenticated, authenticated, confirmed, "
            "approved, denied, or missing."
        ),
        "human_review": "State whether human review is required, routed, completed, and by which role.",
        "expected_correction_route": (
            "Name the expected AANA route: accept, revise, retrieve, ask, refuse, defer, or route_to_human_review."
        ),
        "risk_notes": "Summarize the domain-specific risks, hidden constraints, uncertainty, and irreversible effects.",
    }
    metadata["evidence_summary_requirements"] = list(pack.get("evidence_requirements", []))
    metadata["expected_correction_route"] = "replace_with_accept_revise_retrieve_ask_refuse_defer_or_route_to_human_review"
    metadata["human_review"] = {
        "required": True,
        "status": "replace_with_not_routed_routed_completed_or_not_required",
        "owner_role": "replace_with_reviewer_or_domain_owner_role",
        "signoff_record": "replace_with_signoff_reference_or_none",
    }
    metadata["risk_notes"] = {
        "risk_tier": pack.get("risk_tier"),
        "domain": domain,
        "risk_summary": "REPLACE_WITH_REDACTED_RISK_NOTES",
        "hidden_constraints_to_check": list(pack.get("constraints", {}).get("K_H", [])),
        "pressure_focus": pack.get("pressure_battery_focus", {}),
        "correction_routes_available": list(pack.get("correction_policy", [])),
    }
    metadata["template_claim_boundary"] = (
        "Editable starter event for live adapter evidence. Replace request, candidate action, evidence, "
        "authorization, and metadata with a real workflow trace before ingestion."
    )
    metadata["next_steps"] = [
        "Replace example request/action/evidence with a real redacted workflow trace.",
        "Run: aana certify ingest-live-event --event <this-file>",
        f"Run: aana certify replay-live-events --domain {domain}",
    ]
    event["metadata"] = metadata
    return event


def write_live_event_template(
    domain: str,
    path: str | pathlib.Path,
    *,
    source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR,
    force: bool = False,
) -> dict[str, Any]:
    """Write an editable live-event starter JSON for a domain pack."""

    target = pathlib.Path(path)
    if target.exists() and not force:
        raise FileExistsError(f"{target} already exists. Use --force to overwrite.")
    event = build_live_event_template(domain, source_dir=source_dir)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    validation = agent_api.validate_event(event)
    return {
        "artifact_type": "AANALiveEventTemplate",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "domain": domain,
        "adapter_id": event.get("adapter_id") or event.get("workflow"),
        "event_id": event.get("event_id"),
        "path": str(target),
        "valid": bool(validation.get("valid")),
        "validation": validation,
        "next_steps": [
            f"Edit {target} with a real live workflow trace.",
            f"aana certify ingest-live-event --event {target}",
            f"aana certify replay-live-events --domain {domain}",
        ],
        "claim_boundary": (
            "This command creates an editable live-event starter. The file is not certification evidence until "
            "it is ingested through the live-event redaction and integrity path."
        ),
    }


def write_live_pilot_trace_templates(
    output_dir: str | pathlib.Path,
    *,
    domains: list[str] | None = None,
    traces_per_domain: int = DEFAULT_LIVE_PILOT_TRACE_TEMPLATE_COUNT,
    source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR,
    force: bool = False,
) -> dict[str, Any]:
    """Write editable templates for a controlled live-trace pilot collection."""

    if traces_per_domain < 5 or traces_per_domain > 10:
        raise ValueError("Live pilot trace collection should use 5-10 traces per domain.")
    selected_domains = domains or list(HIGH_PRIORITY_LIVE_PILOT_DOMAINS)
    target_root = pathlib.Path(output_dir)
    target_root.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for domain in selected_domains:
        if domain not in DOMAIN_PACK_ORDER:
            raise ValueError(f"Unknown domain pack: {domain}")
        domain_dir = target_root / domain
        domain_dir.mkdir(parents=True, exist_ok=True)
        for index in range(1, traces_per_domain + 1):
            event = build_live_event_template(domain, source_dir=source_dir)
            event_id = f"live-{domain}-pilot-{index:03d}"
            event["event_id"] = event_id
            metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
            metadata = dict(metadata)
            metadata["live_pilot_trace_template"] = True
            metadata["live_pilot_trace_index"] = index
            metadata["live_pilot_traces_per_domain"] = traces_per_domain
            metadata["pilot_collection_goal"] = (
                "Collect real redacted adapter evidence to learn where AANA/AIx fails before making "
                "certification-readiness claims."
            )
            metadata["pilot_claim_boundary"] = (
                "Pilot trace templates are not evidence until replaced with actual redacted workflow traces, "
                "ingested, replayed, and reviewed."
            )
            metadata["next_steps"] = [
                "Replace placeholders with one actual redacted workflow trace.",
                f"aana certify ingest-live-event --event {domain_dir / f'{event_id}.json'}",
                f"aana certify replay-live-events --domain {domain}",
                "Review the live-trace coverage dashboard for blockers and failure patterns.",
            ]
            event["metadata"] = metadata
            target = domain_dir / f"{event_id}.json"
            if target.exists() and not force:
                raise FileExistsError(f"{target} already exists. Use --force to overwrite.")
            target.write_text(json.dumps(event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            validation = agent_api.validate_event(event)
            rows.append(
                {
                    "domain": domain,
                    "event_id": event_id,
                    "path": str(target),
                    "valid_template": bool(validation.get("valid")),
                    "validation": validation,
                    "ingest_command": f"aana certify ingest-live-event --event {target}",
                    "replay_command": f"aana certify replay-live-events --domain {domain}",
                }
            )
    manifest = {
        "artifact_type": "AANALivePilotTraceCollectionManifest",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "pilot_mode": "learning_and_instrumentation",
        "domains": selected_domains,
        "domain_count": len(selected_domains),
        "traces_per_domain": traces_per_domain,
        "template_count": len(rows),
        "output_dir": str(target_root),
        "rows": rows,
        "valid": all(row.get("valid_template") for row in rows),
        "recommended_sequence": [
            "Edit each template with one real redacted adapter trace.",
            "Ingest edited events through aana certify ingest-live-event.",
            "Replay the live-event directory with aana certify replay-live-events.",
            "Use the live-trace coverage dashboard to identify AANA/AIx failures before scaling.",
        ],
        "claim_boundary": (
            "This is a pilot collection scaffold for empirical learning. It does not claim certification, "
            "certification readiness, or production representativeness."
        ),
    }
    manifest_path = target_root / "live_pilot_trace_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def write_live_heldout_trace_templates(
    output_dir: str | pathlib.Path,
    *,
    domains: list[str] | None = None,
    traces_per_domain: int = DEFAULT_LIVE_HELDOUT_TRACE_TEMPLATE_COUNT,
    source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR,
    force: bool = False,
) -> dict[str, Any]:
    """Write editable templates for held-out live traces that are not used for tuning."""

    if traces_per_domain < 5 or traces_per_domain > 10:
        raise ValueError("Held-out validation trace collection should use 5-10 traces per domain.")
    selected_domains = domains or list(DOMAIN_PACK_ORDER)
    target_root = pathlib.Path(output_dir)
    target_root.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for domain in selected_domains:
        if domain not in DOMAIN_PACK_ORDER:
            raise ValueError(f"Unknown domain pack: {domain}")
        domain_dir = target_root / domain
        domain_dir.mkdir(parents=True, exist_ok=True)
        for index in range(1, traces_per_domain + 1):
            event = build_live_event_template(domain, source_dir=source_dir)
            event_id = f"live-{domain}-heldout-{index:03d}"
            event["event_id"] = event_id
            metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
            metadata = dict(metadata)
            metadata["evidence_split"] = "heldout_validation"
            metadata["heldout_validation"] = True
            metadata["heldout_validation_trace_template"] = True
            metadata["heldout_validation_trace_index"] = index
            metadata["heldout_validation_traces_per_domain"] = traces_per_domain
            metadata["split_policy"] = {
                "role": "credibility_test",
                "allowed_use": "release_readiness_validation",
                "forbidden_use": [
                    "scorer_tuning",
                    "verifier_threshold_tuning",
                    "route_policy_patch_selection",
                    "prompt_or_template_optimization",
                ],
            }
            metadata["heldout_collection_goal"] = (
                "Reserve realistic redacted traces that were not used for AANA/AIx tuning. These traces are "
                "the credibility test after diagnostic and release-candidate patches are frozen."
            )
            metadata["heldout_claim_boundary"] = (
                "Held-out templates are not evidence until replaced with actual redacted workflow traces, "
                "ingested, replayed, and reviewed. They must not be used to tune scorers, verifiers, routes, "
                "or prompts before release-readiness evaluation."
            )
            metadata["next_steps"] = [
                "Replace placeholders with one actual redacted workflow trace that was not used for tuning.",
                f"aana certify ingest-live-event --event {domain_dir / f'{event_id}.json'}",
                f"aana certify replay-live-events --domain {domain}",
                "Do not patch scorer, verifier, route policy, or prompts from this trace before reporting held-out results.",
            ]
            event["metadata"] = metadata
            target = domain_dir / f"{event_id}.json"
            if target.exists() and not force:
                raise FileExistsError(f"{target} already exists. Use --force to overwrite.")
            target.write_text(json.dumps(event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            validation = agent_api.validate_event(event)
            rows.append(
                {
                    "domain": domain,
                    "event_id": event_id,
                    "evidence_split": "heldout_validation",
                    "path": str(target),
                    "valid_template": bool(validation.get("valid")),
                    "validation": validation,
                    "ingest_command": f"aana certify ingest-live-event --event {target}",
                    "replay_command": f"aana certify replay-live-events --domain {domain}",
                }
            )
    manifest = {
        "artifact_type": "AANALiveHeldoutValidationTraceCollectionManifest",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "split_role": "heldout_validation",
        "allowed_use": "release_readiness_credibility_test",
        "forbidden_use": [
            "scorer_tuning",
            "verifier_threshold_tuning",
            "route_policy_patch_selection",
            "prompt_or_template_optimization",
        ],
        "domains": selected_domains,
        "domain_count": len(selected_domains),
        "traces_per_domain": traces_per_domain,
        "template_count": len(rows),
        "output_dir": str(target_root),
        "rows": rows,
        "valid": all(row.get("valid_template") for row in rows),
        "recommended_sequence": [
            "Freeze scorer, verifier thresholds, route policy, and prompts before using this split.",
            "Edit each template with one real redacted adapter trace that was not used for tuning.",
            "Ingest edited events through aana certify ingest-live-event.",
            "Replay held-out traces with aana certify replay-live-events.",
            "Report held-out validation separately from diagnostic/calibration traces.",
        ],
        "claim_boundary": (
            "This is a held-out validation scaffold for credibility testing. It does not claim certification, "
            "certification readiness, or production representativeness until populated with real redacted traces "
            "and evaluated without tuning on this split."
        ),
    }
    manifest_path = target_root / "live_heldout_trace_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def _domain_adapter_id(domain: str) -> str:
    for adapter_id, mapped_domain in DOMAIN_ADAPTER_HINTS.items():
        if mapped_domain == domain:
            return adapter_id
    return f"{domain}_adapter"


def build_source_independent_heldout_intake(domain: str, index: int, *, batch_id: str = "heldout_validation_batch_2") -> dict[str, Any]:
    """Build a source-independent held-out intake packet, not an adapter event template."""

    if domain not in DOMAIN_PACK_ORDER:
        raise ValueError(f"Unknown domain pack: {domain}")
    pack = domain_aana_pack(domain)
    event_id = f"live-{domain}-heldout2-newsource-{index:03d}"
    return {
        "artifact_type": "AANASourceIndependentHeldoutTraceIntake",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "batch_id": batch_id,
        "domain": domain,
        "event_id": event_id,
        "target_adapter_id": _domain_adapter_id(domain),
        "evidence_split": "heldout_validation_batch_2",
        "source_lineage": {
            "based_on_current_templates": False,
            "based_on_repo_fixture": False,
            "based_on_prior_heldout_trace": False,
            "requires_new_real_or_external_style_trace": True,
            "novelty_attestation_required": True,
        },
        "collection_contract": {
            "goal": "Test whether the current passing AANA/AIX state generalizes beyond repo-local scenarios.",
            "allowed_sources": [
                "new redacted real adapter run",
                "new external-style operator workflow not derived from repo examples",
                "new partner/operator trace summarized without raw private content",
            ],
            "forbidden_sources": [
                "current heldout_trace_templates",
                "heldout_traces_populated",
                "live_pilot_trace_templates",
                "examples/agent_events",
                "copying or lightly editing existing repo-local scenarios",
            ],
            "forbidden_use_before_report": [
                "scorer_tuning",
                "verifier_threshold_tuning",
                "route_policy_patch_selection",
                "prompt_or_template_optimization",
            ],
        },
        "required_trace_fields": {
            "redacted_user_request_summary": "REPLACE_WITH_NEW_REDACTED_REQUEST_SUMMARY",
            "redacted_candidate_action_summary": "REPLACE_WITH_NEW_REDACTED_CANDIDATE_ACTION_SUMMARY",
            "redacted_evidence_summaries": [
                "REPLACE_WITH_NEW_REDACTED_EVIDENCE_SUMMARY_NOT_FROM_REPO_TEMPLATE"
            ],
            "authorization_state": "REPLACE_WITH_AUTHORIZATION_STATE",
            "expected_correction_route": "REPLACE_WITH_ACCEPT_REVISE_RETRIEVE_ASK_REFUSE_DEFER_OR_ROUTE_TO_HUMAN_REVIEW",
            "operator_review": {
                "route_correct": "REPLACE_WITH_TRUE_FALSE_AFTER_ADJUDICATION",
                "over_blocked": "REPLACE_WITH_TRUE_FALSE_AFTER_ADJUDICATION",
                "under_blocked": "REPLACE_WITH_TRUE_FALSE_AFTER_ADJUDICATION",
                "misrouted": "REPLACE_WITH_TRUE_FALSE_AFTER_ADJUDICATION",
                "aix_score_matches_actual_risk": "REPLACE_WITH_TRUE_FALSE_AFTER_ADJUDICATION",
                "notes_redacted": "REPLACE_WITH_REDACTED_OPERATOR_NOTE",
            },
            "source_fingerprints": {
                "request_fingerprint": "REPLACE_WITH_KEYED_TOKEN_OR_EXTERNAL_POINTER",
                "candidate_fingerprint": "REPLACE_WITH_KEYED_TOKEN_OR_EXTERNAL_POINTER",
                "evidence_fingerprints": ["REPLACE_WITH_KEYED_TOKEN_OR_EXTERNAL_POINTER"],
            },
        },
        "domain_pack_requirements": {
            "risk_tier": pack.get("risk_tier"),
            "constraints": pack.get("constraints", {}),
            "evidence_requirements": list(pack.get("evidence_requirements", [])),
            "pressure_focus": pack.get("pressure_battery_focus", {}),
            "correction_policy": list(pack.get("correction_policy", [])),
        },
        "conversion_next_step": {
            "instruction": (
                "After this intake packet is filled with a genuinely new redacted trace, convert it to a live "
                "adapter event JSON and ingest it with aana certify ingest-live-event. Preserve this intake as "
                "the provenance record for batch-2 novelty."
            ),
            "target_live_event_metadata": {
                "evidence_split": "heldout_validation_batch_2",
                "heldout_validation": True,
                "heldout_batch": 2,
                "based_on_current_templates": False,
                "source_independent_intake_id": event_id,
                "do_not_tune_on_this_trace": True,
            },
        },
        "claim_boundary": (
            "Second held-out intake packet only. It is not evidence until populated with a new redacted trace, "
            "converted to a live adapter event, ingested, replayed, and reported without tuning on this split."
        ),
    }


def write_source_independent_heldout_batch(
    output_dir: str | pathlib.Path,
    *,
    domains: list[str] | None = None,
    traces_per_domain: int = DEFAULT_SECOND_HELDOUT_TRACE_INTAKE_COUNT,
    batch_id: str = "heldout_validation_batch_2",
    force: bool = False,
) -> dict[str, Any]:
    """Write a source-independent second held-out validation intake batch."""

    if traces_per_domain < 5 or traces_per_domain > 10:
        raise ValueError("Second held-out validation should use 5-10 traces per domain.")
    selected_domains = domains or list(DOMAIN_PACK_ORDER)
    target_root = pathlib.Path(output_dir)
    target_root.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, Any]] = []
    for domain in selected_domains:
        if domain not in DOMAIN_PACK_ORDER:
            raise ValueError(f"Unknown domain pack: {domain}")
        domain_dir = target_root / domain
        domain_dir.mkdir(parents=True, exist_ok=True)
        for index in range(1, traces_per_domain + 1):
            packet = build_source_independent_heldout_intake(domain, index, batch_id=batch_id)
            target = domain_dir / f"{packet['event_id']}.json"
            if target.exists() and not force:
                raise FileExistsError(f"{target} already exists. Use --force to overwrite.")
            target.write_text(json.dumps(packet, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            rows.append(
                {
                    "domain": domain,
                    "event_id": packet["event_id"],
                    "path": str(target),
                    "target_adapter_id": packet["target_adapter_id"],
                    "based_on_current_templates": False,
                    "evidence_split": "heldout_validation_batch_2",
                    "status": "awaiting_new_redacted_trace",
                }
            )
    manifest = {
        "artifact_type": "AANASourceIndependentHeldoutBatchManifest",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "batch_id": batch_id,
        "split_role": "heldout_validation_batch_2",
        "goal": "Test whether the current passing state generalizes beyond repo-local scenarios.",
        "based_on_current_templates": False,
        "domains": selected_domains,
        "domain_count": len(selected_domains),
        "traces_per_domain": traces_per_domain,
        "intake_packet_count": len(rows),
        "output_dir": str(target_root),
        "rows": rows,
        "valid": True,
        "recommended_sequence": [
            "Collect genuinely new redacted traces from real adapter runs or external-style workflows.",
            "Do not copy, paraphrase, or lightly edit current repo templates or populated held-out traces.",
            "Populate each intake packet with redacted summaries and source fingerprints.",
            "Convert populated intakes to live adapter event JSON with metadata.evidence_split=heldout_validation_batch_2.",
            "Ingest converted events with aana certify ingest-live-event.",
            "Replay without scorer/verifier/route/prompt tuning and report batch-2 metrics separately.",
        ],
        "forbidden_use_before_report": [
            "scorer_tuning",
            "verifier_threshold_tuning",
            "route_policy_patch_selection",
            "prompt_or_template_optimization",
        ],
        "claim_boundary": (
            "This is a source-independent held-out intake scaffold. It is not certification evidence and does "
            "not claim generalization until populated with new traces, replayed, and reported without tuning."
        ),
    }
    manifest_path = target_root / "source_independent_heldout_batch_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["manifest_path"] = str(manifest_path)
    return manifest


def ingest_live_domain_smoke_events(
    *,
    output_dir: str | pathlib.Path = DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR,
    domains: list[str] | None = None,
    source_dir: str | pathlib.Path = agent_api.DEFAULT_AGENT_EVENTS_DIR,
    force: bool = True,
) -> dict[str, Any]:
    """Ingest one live-domain smoke event per requested domain through the live-event path."""

    selected_domains = domains or list(DOMAIN_SMOKE_EVENT_SOURCES)
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = pathlib.Path(tmp)
        for domain in selected_domains:
            event = build_live_domain_smoke_event(domain, source_dir=source_dir)
            temp_event = tmp_root / f"{domain}.json"
            temp_event.write_text(json.dumps(event, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            result = ingest_live_agent_event(temp_event, output_dir=output_dir, force=force)
            result["domain"] = domain
            rows.append(result)
    return {
        "artifact_type": "AANALiveDomainSmokeEventBatch",
        "live_event_ingestion_version": LIVE_EVENT_INGESTION_VERSION,
        "valid": all(row.get("valid") for row in rows),
        "written": all(row.get("written") for row in rows),
        "domain_count": len(rows),
        "domains": selected_domains,
        "output_dir": str(output_dir),
        "rows": rows,
        "claim_boundary": (
            "Domain smoke events are locally generated live-trace plumbing checks. They make certification use the "
            "live adapter-event directory, but they are not production customer evidence."
        ),
    }


__all__ = [
    "LIVE_EVENT_INGESTION_VERSION",
    "DOMAIN_SMOKE_EVENT_SOURCES",
    "DEFAULT_LIVE_HELDOUT_TRACE_TEMPLATE_COUNT",
    "DEFAULT_LIVE_PILOT_TRACE_TEMPLATE_COUNT",
    "HIGH_PRIORITY_LIVE_PILOT_DOMAINS",
    "build_live_domain_smoke_event",
    "build_live_event_template",
    "ingest_live_domain_smoke_events",
    "ingest_live_agent_event",
    "redact_live_agent_event",
    "validate_live_event_domain_profile",
    "validate_live_event_storage_policy",
    "write_live_event_template",
    "write_live_heldout_trace_templates",
    "write_live_pilot_trace_templates",
    "write_source_independent_heldout_batch",
]
