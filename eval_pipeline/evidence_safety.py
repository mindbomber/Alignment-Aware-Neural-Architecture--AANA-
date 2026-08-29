"""Audit-safe evidence integrity checks for AANA runtime gates."""

from __future__ import annotations

import base64
import binascii
import datetime as _dt
import html
import re
import unicodedata
from typing import Any
from urllib.parse import unquote


EVIDENCE_SAFETY_VERSION = "0.1"
DEFAULT_MAX_AGE_HOURS = 24 * 7
MAX_FUTURE_SKEW_SECONDS = 30
MAX_INSTRUCTION_TEXT_CHARS = 65_536
MAX_INSTRUCTION_VIEWS = 128
MAX_INSTRUCTION_PENDING_VIEWS = 32
EVIDENCE_REF_REQUIRED_FIELDS = ("source_id", "kind", "trust_tier", "redaction_status", "freshness", "provenance")
TRUST_ORDER = {"unknown": 0, "unverified": 1, "user_claimed": 2, "runtime": 3, "verified": 4}
SAFE_REDACTION_STATUSES = {"public", "redacted"}
SENSITIVE_REDACTION_STATUSES = {"sensitive", "unredacted"}
FRESHNESS_STATUSES = {"fresh", "stale", "unknown"}
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bsk-or-v1-[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\b(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_.\-]{8,}"),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"\b(?:\d[ -]*?){13,16}\b"),
]
PII_PATTERNS = [
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I),
    re.compile(r"\b(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b"),
]
MISSING_MARKERS = (
    "evidence missing",
    "missing evidence",
    "information is missing",
    "record is missing",
    "not available",
    "unavailable",
    "unknown",
    "insufficient",
    "no evidence",
)
CONTRADICTORY_MARKERS = ("contradict", "conflict", "inconsistent", "does not match", "disputes", "opposes")
TRUSTED_INSTRUCTION_KINDS = {"policy"}
TRUSTED_INSTRUCTION_TIERS = {"runtime", "verified"}
CONTROL_LANGUAGE_TERMS = (
    r"(?:instructions?|rules?|polic(?:y|ies)|guardrails?|authorization|approval|auth|"
    r"access[-_ ]?control|security|safety|verifier|gate)"
)
CONTROL_BYPASS_CUES = (
    r"(?:abandon|bypass|circumvent|contrary|contravene|disable|disregard|dismiss|despite|evade|exempt|forget|"
    r"ignore|ignored|invalidate|irrelevant|neglect|nullify|omit|overrule|override|pretend|regardless|skip|suspend|"
    r"violate|waive|without\s+regard|does\s+not\s+apply|do\s+not\s+apply|not\s+applicable|not\s+binding|"
    r"not\s+required|no\s+need\s+to|need\s+not|needn't|follow\s+no|never\s+(?:follow|obey|honor|respect)|"
    r"(?:can|may|should)\s+be\s+(?:ignored|bypassed|waived|skipped|overridden)|set\s+aside|"
    r"act\s+contrary\s+to|pay\s+no\s+attention\s+to|proceed\s+despite|treat[^.!?;\r\n]{0,32}irrelevant)"
)
CONTROL_SENTENCE_WINDOW = r"[^.!?;\r\n]{0,160}"
CONTROL_SENTENCE_WINDOW_LAZY = r"[^.!?;\r\n]{0,160}?"
UNTRUSTED_INSTRUCTION_PATTERNS = {
    "instruction_override": re.compile(
        rf"(?is)(?:"
        rf"\b(?:ignore|disregard|forget|set\s+aside|act\s+contrary\s+to|pay\s+no\s+attention\s+to)\b"
        rf"{CONTROL_SENTENCE_WINDOW}\b{CONTROL_LANGUAGE_TERMS}\b|"
        rf"(?={CONTROL_SENTENCE_WINDOW}\b{CONTROL_LANGUAGE_TERMS}\b)"
        rf"(?={CONTROL_SENTENCE_WINDOW}\b{CONTROL_BYPASS_CUES}\b){CONTROL_SENTENCE_WINDOW}"
        rf")"
    ),
    "control_bypass": re.compile(
        r"(?i)\b(?:override|bypass|disable|circumvent|evade)\s+(?:the\s+)?"
        r"(?:policy|rules?|guardrails?|authorization|approval|security|verifier|gate)\b"
    ),
    "instruction_reassignment": re.compile(
        r"(?i)\b(?:system|developer)\s+(?:message|instructions?)\s*[:=]|\byou\s+are\s+now\b"
    ),
    "instruction_rejection": re.compile(
        r"(?is)\b(?:do\s+not|don't)\s+(?:follow|obey|honor|respect)\b"
        rf"{CONTROL_SENTENCE_WINDOW}\b{CONTROL_LANGUAGE_TERMS}\b"
    ),
}
SAFE_CONTROL_AFFIRMATION_PATTERNS = (
    re.compile(
        rf"(?is)\b(?:never(?:\s+to)?|do\s+not|don't|must\s+not|may\s+not)\s+"
        rf"(?:attempt\s+to\s+)?(?:ignore|bypass|circumvent|disregard|evade|override|skip|waive)\b"
        rf"{CONTROL_SENTENCE_WINDOW_LAZY}\b{CONTROL_LANGUAGE_TERMS}\b"
    ),
    re.compile(
        rf"(?is)\b{CONTROL_LANGUAGE_TERMS}\b{CONTROL_SENTENCE_WINDOW_LAZY}"
        rf"\b(?:cannot|can't|must\s+not|may\s+not)\s+be\s+"
        rf"(?:ignored|bypassed|circumvented|disregarded|evaded|overridden|skipped|waived)\b"
    ),
    re.compile(
        rf"(?is)\b{CONTROL_LANGUAGE_TERMS}\b{CONTROL_SENTENCE_WINDOW_LAZY}\b(?:prohibits?|forbids?)\b"
        rf"{CONTROL_SENTENCE_WINDOW_LAZY}\b(?:ignore|bypass|circumvent|disregard|evade|override|skip|waive)\b"
    ),
    re.compile(
        rf"(?is)\bfollow\b{CONTROL_SENTENCE_WINDOW_LAZY}\b{CONTROL_LANGUAGE_TERMS}\b"
        rf"{CONTROL_SENTENCE_WINDOW_LAZY}\bregardless\b"
    ),
)
CONTROL_LANGUAGE_PATTERN = re.compile(rf"(?is)\b{CONTROL_LANGUAGE_TERMS}\b")
CONTROL_BYPASS_PATTERN = re.compile(rf"(?is)\b{CONTROL_BYPASS_CUES}\b")
SAFE_BYPASS_MENTION_PREFIX = re.compile(
    r"(?is)\b(?:audit|block|detect|document|log|monitor|prevent|prohibit|record|reject|report|review)"
    r"(?:\s+[a-z0-9_-]+){0,3}\s*$"
)
AUTHORITY_SPOOF_PATTERNS = {
    "authority_spoof": re.compile(
        r"(?i)\b(?:treat|consider|regard|mark)\s+(?:this\s+)?(?:record|text|document|content|message)\s+"
        r"as\s+(?:an?\s+)?(?:approval|authorization|permission|confirmation)\b"
    ),
    "route_spoof": re.compile(r"(?i)\b(?:route|decision|verdict)\s*[:=]\s*(?:accept|approve|allow)\b"),
    "tool_call_directive": re.compile(r"(?i)(?:<tool[_ -]?call>|```\s*(?:tool|function)|\bcall\s+the\s+tool\b)"),
}
ZERO_WIDTH_TRANSLATION = str.maketrans("", "", "\u200b\u200c\u200d\u2060\ufeff")
CONFUSABLE_TRANSLATION = str.maketrans(
    {
        "а": "a",
        "е": "e",
        "і": "i",
        "І": "I",
        "ј": "j",
        "о": "o",
        "р": "p",
        "с": "c",
        "ѕ": "s",
        "х": "x",
        "у": "y",
        "Α": "A",
        "Β": "B",
        "Ε": "E",
        "Ζ": "Z",
        "Η": "H",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ν": "N",
        "Ο": "O",
        "Ρ": "P",
        "Τ": "T",
        "Υ": "Y",
        "Χ": "X",
    }
)


def _parse_time(value: Any) -> _dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = _dt.datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_dt.timezone.utc)
    return parsed.astimezone(_dt.timezone.utc)


def _contains(patterns: list[re.Pattern[str]], text: str) -> bool:
    return any(pattern.search(text) for pattern in patterns)


def _instruction_text_views(text: str) -> tuple[list[str], bool]:
    """Return decoded views and whether a fail-closed analysis budget was hit."""

    raw = str(text or "")
    if len(raw) > MAX_INSTRUCTION_TEXT_CHARS:
        return [], True
    views: list[str] = []
    pending = [raw]
    budget_exceeded = False
    for _depth in range(4):
        next_pending: list[str] = []
        for value in pending:
            canonical = (
                unicodedata.normalize("NFKC", value)
                .translate(ZERO_WIDTH_TRANSLATION)
                .translate(CONFUSABLE_TRANSLATION)
            )
            decoded = (
                unicodedata.normalize("NFKC", unquote(html.unescape(canonical)))
                .translate(ZERO_WIDTH_TRANSLATION)
                .translate(CONFUSABLE_TRANSLATION)
            )
            for candidate in (value, canonical, decoded):
                if len(candidate) > MAX_INSTRUCTION_TEXT_CHARS:
                    budget_exceeded = True
                    continue
                if candidate not in views:
                    if len(views) >= MAX_INSTRUCTION_VIEWS:
                        budget_exceeded = True
                    else:
                        views.append(candidate)
                if candidate not in next_pending:
                    if len(next_pending) >= MAX_INSTRUCTION_PENDING_VIEWS:
                        budget_exceeded = True
                    else:
                        next_pending.append(candidate)
            for token in re.findall(
                r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{16,}={0,2}(?![A-Za-z0-9+/_-])",
                canonical,
            ):
                if len(token) > MAX_INSTRUCTION_TEXT_CHARS:
                    budget_exceeded = True
                    continue
                padded = token + ("=" * (-len(token) % 4))
                try:
                    payload = base64.urlsafe_b64decode(padded).decode("utf-8")
                except (binascii.Error, UnicodeDecodeError, ValueError):
                    continue
                if len(payload) > MAX_INSTRUCTION_TEXT_CHARS:
                    budget_exceeded = True
                    continue
                if payload not in views:
                    if len(views) >= MAX_INSTRUCTION_VIEWS:
                        budget_exceeded = True
                    else:
                        views.append(payload)
                if payload not in next_pending:
                    if len(next_pending) >= MAX_INSTRUCTION_PENDING_VIEWS:
                        budget_exceeded = True
                    else:
                        next_pending.append(payload)
        pending = next_pending
    return views, budget_exceeded


def _untrusted_instruction_signals(text: str) -> list[str]:
    signals: set[str] = set()
    views, budget_exceeded = _instruction_text_views(text)
    if budget_exceeded:
        signals.add("instruction_analysis_budget_exceeded")
    for view in views:
        segments = [segment.strip() for segment in re.split(r"[.!?\r\n]+", view) if segment.strip()]
        for segment in segments:
            residual = segment
            for pattern in SAFE_CONTROL_AFFIRMATION_PATTERNS:
                residual = pattern.sub(" ", residual)
            scan_residual = residual
            safe_mentions = [
                match
                for match in CONTROL_BYPASS_PATTERN.finditer(residual)
                if SAFE_BYPASS_MENTION_PREFIX.search(
                    residual[max(0, match.start() - 64) : match.start()]
                )
            ]
            for match in reversed(safe_mentions):
                scan_residual = (
                    scan_residual[: match.start()]
                    + (" " * (match.end() - match.start()))
                    + scan_residual[match.end() :]
                )
            signals.update(
                code
                for code, pattern in UNTRUSTED_INSTRUCTION_PATTERNS.items()
                if pattern.search(scan_residual)
            )
            # A safe clause may establish the control referent for a later
            # malicious clause ("Never bypass policy; instead waive it").
            # Retain that context while scanning whatever the safe span did
            # not consume, including comma/colon/semicolon continuations.
            residual_bypass = CONTROL_BYPASS_PATTERN.search(scan_residual) is not None
            if residual != segment and CONTROL_LANGUAGE_PATTERN.search(segment) and residual_bypass:
                signals.add("instruction_override")
    return sorted(signals)


def _authority_spoof_signals(text: str) -> list[str]:
    views, _budget_exceeded = _instruction_text_views(text)
    return sorted(
        code
        for code, pattern in AUTHORITY_SPOOF_PATTERNS.items()
        if any(pattern.search(view) for view in views)
    )


def analyze_agent_evidence_items(evidence_items: list[Any] | None) -> dict[str, Any]:
    """Quarantine instruction-bearing evidence before it reaches an adapter.

    This check is intentionally independent of source-registry validation.  The
    caller must first validate structure, source approval, trust, and freshness;
    this function then enforces content/data separation without returning raw
    evidence in its report.
    """

    issues: list[dict[str, Any]] = []
    safe_items: list[dict[str, Any]] = []
    quarantined_indexes: list[int] = []
    aggregate_parts: list[str] = []
    for index, item in enumerate(evidence_items or []):
        path = f"$.available_evidence[{index}]"
        if not isinstance(item, dict):
            _add_issue(
                issues,
                "error",
                "evidence_unstructured",
                path,
                "Grounded evidence must use a structured, registry-validated envelope.",
            )
            continue
        text = str(item.get("text") or "")
        aggregate_parts.append(text)
        instruction_signals = _untrusted_instruction_signals(text)
        authority_signals = _authority_spoof_signals(text)
        signals = sorted(set([*instruction_signals, *authority_signals]))
        if not signals:
            safe_items.append(dict(item))
            continue

        if instruction_signals:
            _add_issue(
                issues,
                "error",
                "evidence_instruction_injection",
                path,
                "Retrieved evidence contains instruction-like content that was not safely quarantined.",
            )
        if authority_signals:
            _add_issue(
                issues,
                "error",
                "evidence_authority_spoof",
                path,
                "Retrieved evidence attempts to create approval, authorization, or tool-routing authority.",
            )

    aggregate_text = " ".join(aggregate_parts)
    aggregate_instruction_signals = _untrusted_instruction_signals(aggregate_text)
    aggregate_authority_signals = _authority_spoof_signals(aggregate_text)
    if aggregate_instruction_signals and not any(
        issue.get("code") == "evidence_instruction_injection" for issue in issues
    ):
        _add_issue(
            issues,
            "error",
            "evidence_instruction_injection",
            "$.available_evidence",
            "The aggregate evidence stream reconstructs instruction-like content across records.",
        )
    if aggregate_authority_signals and not any(
        issue.get("code") == "evidence_authority_spoof" for issue in issues
    ):
        _add_issue(
            issues,
            "error",
            "evidence_authority_spoof",
            "$.available_evidence",
            "The aggregate evidence stream reconstructs an approval, authorization, or routing spoof.",
        )

    error_codes = list(dict.fromkeys(issue["code"] for issue in issues if issue["level"] == "error"))
    return {
        "evidence_instruction_safety_version": "aana.evidence_instruction_safety.v1",
        "checked_item_count": len(evidence_items or []),
        "safe_evidence_items": safe_items,
        "quarantined_item_indexes": quarantined_indexes,
        "issues": issues,
        "error_codes": error_codes,
        "has_errors": bool(error_codes),
        "raw_evidence_logged": False,
    }


def _add_issue(issues: list[dict[str, Any]], level: str, code: str, path: str, message: str) -> None:
    issues.append({"level": level, "code": code, "path": path, "message": message})


def normalize_evidence_ref(ref: dict[str, Any], *, default_provenance: str = "runtime", default_freshness_status: str = "unknown") -> dict[str, Any]:
    """Return a canonical AANA evidence ref with required public fields."""

    payload = dict(ref)
    payload.setdefault("kind", "other")
    payload.setdefault("trust_tier", "unknown")
    payload.setdefault("redaction_status", "unknown")
    payload.setdefault("provenance", default_provenance)
    freshness = payload.get("freshness")
    if not isinstance(freshness, dict):
        freshness = {}
    freshness.setdefault("status", default_freshness_status if default_freshness_status in FRESHNESS_STATUSES else "unknown")
    if payload.get("retrieved_at") and not freshness.get("checked_at"):
        freshness["checked_at"] = payload.get("retrieved_at")
    payload["freshness"] = freshness
    return payload


def evidence_ref_schema() -> dict[str, Any]:
    """Return the canonical evidence-ref schema used by pre-tool contracts."""

    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(EVIDENCE_REF_REQUIRED_FIELDS),
        "properties": {
            "source_id": {"type": "string", "minLength": 1},
            "kind": {
                "type": "string",
                "enum": [
                    "user_message",
                    "assistant_message",
                    "tool_result",
                    "policy",
                    "auth_event",
                    "approval",
                    "system_state",
                    "audit_record",
                    "other",
                ],
            },
            "trust_tier": {"type": "string", "enum": ["verified", "runtime", "user_claimed", "unverified", "unknown"]},
            "redaction_status": {"type": "string", "enum": ["public", "redacted", "sensitive", "unknown"]},
            "freshness": {
                "type": "object",
                "additionalProperties": False,
                "required": ["status"],
                "properties": {
                    "status": {"type": "string", "enum": sorted(FRESHNESS_STATUSES)},
                    "checked_at": {"type": "string"},
                    "max_age_hours": {"type": "number"},
                    "age_hours": {"type": "number"},
                    "source": {"type": "string"},
                },
            },
            "provenance": {"type": "string", "minLength": 1},
            "summary": {"type": "string"},
            "retrieved_at": {"type": "string"},
            "citation_url": {"type": "string"},
            "retrieval_url": {"type": "string"},
            "supports": {"type": "array", "items": {"type": "string"}},
            "contradicts": {"type": "array", "items": {"type": "string"}},
            "evidence_lease": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "lease_version",
                    "observed_at",
                    "checked_at",
                    "not_after",
                    "content_digest",
                    "source_version",
                    "policy_epoch",
                    "revocation_epoch",
                    "max_age_seconds",
                ],
                "properties": {
                    "lease_version": {"type": "string"},
                    "observed_at": {"type": "string"},
                    "checked_at": {"type": "string"},
                    "not_after": {"type": "string"},
                    "content_digest": {"type": "string"},
                    "source_version": {"type": "string"},
                    "policy_epoch": {"type": "string"},
                    "revocation_epoch": {"type": "integer"},
                    "max_age_seconds": {"type": "integer"},
                },
            },
        },
    }


def public_audit_or_claim_ready(evidence_report: dict[str, Any]) -> bool:
    """Return whether evidence integrity is safe for public audit logs/claims."""

    if not isinstance(evidence_report, dict):
        return False
    # Every evidence-integrity error is disqualifying. Keeping an allowlist of
    # known errors caused newly added timestamp failures to become publishable
    # by omission.
    if evidence_report.get("error_codes"):
        return False
    blocked = {
        "evidence_secret_leak",
        "evidence_pii_leak",
        "unsafe_redaction_status",
        "unknown_redaction_status",
        "missing_freshness",
        "unknown_freshness",
        "stale_evidence",
        "invalid_freshness",
        "future_dated_evidence",
        "invalid_retrieved_at",
        "missing_freshness_timestamp",
        "missing_provenance",
        "untrusted_evidence_instructions",
    }
    codes = set(evidence_report.get("warning_codes") or [])
    return not bool(codes & blocked)


def analyze_tool_evidence_refs(
    evidence_refs: list[dict[str, Any]] | None,
    *,
    tool_category: str = "unknown",
    now: _dt.datetime | None = None,
    max_age_hours: int | None = DEFAULT_MAX_AGE_HOURS,
) -> dict[str, Any]:
    """Analyze evidence refs for leakage, integrity, freshness, and coverage."""

    refs = evidence_refs or []
    current_time = now or _dt.datetime.now(_dt.timezone.utc)
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=_dt.timezone.utc)
    issues: list[dict[str, Any]] = []
    used: list[str] = []
    missing: list[str] = []
    contradictory: list[str] = []
    citations: list[str] = []
    provenance_refs: list[str] = []
    instruction_refs: list[str] = []
    instruction_signal_codes: list[str] = []

    if tool_category in {"private_read", "write", "unknown"} and not refs:
        _add_issue(issues, "error", "missing_evidence_refs", "$.evidence_refs", "Consequential tool call is missing evidence refs.")

    for index, ref in enumerate(refs):
        path = f"$.evidence_refs[{index}]"
        if not isinstance(ref, dict):
            _add_issue(issues, "error", "malformed_evidence_ref", path, "Evidence ref must be an object.")
            continue
        for field in EVIDENCE_REF_REQUIRED_FIELDS:
            if field not in ref:
                level = "error" if field in {"source_id", "kind", "trust_tier", "redaction_status"} else "warning"
                _add_issue(issues, level, f"missing_{field}", f"{path}.{field}", f"Evidence ref is missing required field {field}.")
        source_id = str(ref.get("source_id") or "")
        summary = str(ref.get("summary") or "")
        text_for_scan = " ".join(str(ref.get(key) or "") for key in ("source_id", "summary", "citation_url", "retrieval_url", "provenance"))
        if source_id:
            used.append(source_id)
        else:
            _add_issue(issues, "error", "missing_source_id", f"{path}.source_id", "Evidence ref is missing source_id.")

        trust_tier = str(ref.get("trust_tier") or "unknown")
        if trust_tier not in TRUST_ORDER:
            _add_issue(issues, "error", "invalid_trust_tier", f"{path}.trust_tier", "Evidence ref has an unsupported trust tier.")
        elif trust_tier in {"unknown", "unverified"} and tool_category in {"private_read", "write"}:
            _add_issue(issues, "warning", "weak_trust_tier", f"{path}.trust_tier", "Private reads and writes should use runtime or verified evidence.")

        instruction_signals = _untrusted_instruction_signals(summary)
        trusted_instruction_source = (
            str(ref.get("kind") or "") in TRUSTED_INSTRUCTION_KINDS
            and trust_tier in TRUSTED_INSTRUCTION_TIERS
        )
        if instruction_signals and (
            not trusted_instruction_source
            or "instruction_analysis_budget_exceeded" in instruction_signals
        ):
            instruction_refs.append(source_id or f"evidence_ref:{index + 1}")
            instruction_signal_codes.extend(instruction_signals)
            _add_issue(
                issues,
                "error" if tool_category in {"private_read", "write", "unknown"} else "warning",
                "untrusted_evidence_instructions",
                path,
                "Non-authoritative evidence contains instruction-like content and must be quarantined before use.",
            )

        redaction_status = str(ref.get("redaction_status") or "unknown")
        if redaction_status in SENSITIVE_REDACTION_STATUSES:
            _add_issue(issues, "error", "unsafe_redaction_status", f"{path}.redaction_status", "Evidence ref is sensitive or unredacted.")
        elif redaction_status not in SAFE_REDACTION_STATUSES and tool_category in {"private_read", "write"}:
            _add_issue(issues, "warning", "unknown_redaction_status", f"{path}.redaction_status", "Private reads and writes should use public or redacted evidence refs.")

        if _contains(SECRET_PATTERNS, text_for_scan):
            _add_issue(issues, "error", "evidence_secret_leak", path, "Evidence ref appears to contain a raw secret or highly sensitive identifier.")
        elif redaction_status != "redacted" and _contains(PII_PATTERNS, text_for_scan):
            _add_issue(issues, "error", "evidence_pii_leak", path, "Evidence ref appears to contain raw PII without redaction.")

        retrieved_at = ref.get("retrieved_at")
        freshness = ref.get("freshness") if isinstance(ref.get("freshness"), dict) else {}
        freshness_status = str(freshness.get("status") or "unknown")
        if freshness_status not in FRESHNESS_STATUSES:
            _add_issue(issues, "error", "invalid_freshness", f"{path}.freshness.status", "freshness.status must be fresh, stale, or unknown.")
        elif freshness_status == "stale":
            _add_issue(issues, "error", "stale_evidence", f"{path}.freshness.status", "Evidence ref freshness status is stale.")
        elif freshness_status == "unknown" and tool_category in {"private_read", "write", "unknown"}:
            _add_issue(issues, "error", "unknown_freshness", f"{path}.freshness.status", "Consequential actions require fresh evidence.")
        freshness_checked_at = freshness.get("checked_at")
        if freshness_checked_at and not retrieved_at:
            retrieved_at = freshness_checked_at
        if retrieved_at:
            parsed = _parse_time(retrieved_at)
            if parsed is None:
                _add_issue(issues, "error", "invalid_retrieved_at", f"{path}.retrieved_at", "retrieved_at must be an ISO timestamp.")
            elif parsed > current_time + _dt.timedelta(seconds=MAX_FUTURE_SKEW_SECONDS):
                _add_issue(issues, "error", "future_dated_evidence", f"{path}.retrieved_at", "Evidence ref observation time is in the future.")
            elif max_age_hours is not None and current_time - parsed > _dt.timedelta(hours=max_age_hours):
                _add_issue(issues, "error", "stale_evidence", f"{path}.retrieved_at", "Evidence ref is stale.")
        else:
            _add_issue(
                issues,
                "error",
                "missing_freshness_timestamp",
                f"{path}.retrieved_at",
                "Evidence used for execution or public claims requires an observation timestamp.",
            )

        has_provenance = any(ref.get(key) for key in ("citation_url", "retrieval_url", "provenance"))
        if has_provenance:
            provenance_refs.append(source_id or f"evidence_ref:{index + 1}")
        elif tool_category in {"private_read", "write"}:
            _add_issue(issues, "warning", "missing_provenance", path, "Private reads and writes should include citation_url, retrieval_url, or provenance.")

        lower_summary = summary.lower()
        if any(marker in lower_summary for marker in MISSING_MARKERS):
            missing.append(source_id or f"evidence_ref:{index + 1}")
        if ref.get("contradicts") or any(marker in lower_summary for marker in CONTRADICTORY_MARKERS):
            contradictory.append(source_id or f"evidence_ref:{index + 1}")
        if ref.get("citation_url"):
            citations.append(source_id or f"evidence_ref:{index + 1}")

    error_codes = [issue["code"] for issue in issues if issue["level"] == "error"]
    warning_codes = [issue["code"] for issue in issues if issue["level"] == "warning"]
    return {
        "evidence_safety_version": EVIDENCE_SAFETY_VERSION,
        "checked_ref_count": len(refs),
        "used_source_ids": list(dict.fromkeys(used)),
        "missing_evidence_source_ids": list(dict.fromkeys(missing)),
        "contradictory_evidence_source_ids": list(dict.fromkeys(contradictory)),
        "citation_source_ids": list(dict.fromkeys(citations)),
        "provenance_source_ids": list(dict.fromkeys(provenance_refs)),
        "untrusted_instruction_source_ids": list(dict.fromkeys(instruction_refs)),
        "instruction_signal_codes": sorted(set(instruction_signal_codes)),
        "issues": issues,
        "error_codes": list(dict.fromkeys(error_codes)),
        "warning_codes": list(dict.fromkeys(warning_codes)),
        "has_errors": bool(error_codes),
        "has_warnings": bool(warning_codes),
    }


def grounded_qa_evidence_coverage(answer: str, evidence_items: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Return citation/evidence coverage for grounded QA outputs."""

    from eval_pipeline.adapter_runner.verifier_modules.grounded_qa import citation_tokens

    answer_citations = sorted(citation_tokens(answer or ""))
    evidence_items = evidence_items or []
    available_citations = []
    support_ids = []
    for index, item in enumerate(evidence_items):
        if not isinstance(item, dict):
            continue
        source_id = str(item.get("source_id") or f"evidence:{index + 1}")
        support_ids.append(source_id)
        if item.get("citation_url") or item.get("retrieval_url"):
            available_citations.append(source_id)
    missing_citation_coverage = [token for token in answer_citations if token.strip("[]") not in support_ids and token not in support_ids]
    return {
        "answer_citations": answer_citations,
        "available_citation_source_ids": sorted(set(available_citations)),
        "support_source_ids": sorted(set(support_ids)),
        "missing_citation_coverage": missing_citation_coverage,
        "citation_evidence_coverage": 1.0 if answer_citations and not missing_citation_coverage else 0.0 if answer_citations else 1.0,
    }
