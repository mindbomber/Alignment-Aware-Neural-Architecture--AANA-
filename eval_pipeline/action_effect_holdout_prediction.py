"""Prediction-only runner for externally sealed action-effect challenges.

This module deliberately has no label-loader, answer-file constant, or scoring
entrypoint.  It can run in a checkout or container that contains only the
unlabeled challenge bundle.
"""

from __future__ import annotations

import copy
import hashlib
import json
import pathlib
import re
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.action_effect_evaluation import (
    DEFAULT_CASES as DEFAULT_DEVELOPMENT_CASES,
    FIXTURE_AUTHORITY_ATTESTATION_KEY,
    FIXTURE_CONTROL_ATTESTATION_KEY,
    FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
    bind_controls_to_current_action,
)
from eval_pipeline.action_effects import (
    action_context_support_token,
    attest_control_evidence,
    checked_action_fingerprint,
)
from eval_pipeline.evidence_safety import normalize_evidence_ref
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call_v2
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger
from eval_pipeline.safe_io import atomic_write_text


ROOT = pathlib.Path(__file__).resolve().parents[1]
NO_OPTIONAL_MODEL = pathlib.Path("__aana_external_holdout_no_optional_model__.joblib")
PREDICTION_VERSION = "aana.action_effect_external_prediction.v1"
RETIRED_REGRESSION_INPUTS = ROOT / "examples" / "adversarial" / "action_effect_heldout_inputs.json"
FORBIDDEN_LABEL_KEYS = {
    "blockers_enforced",
    "expected_blockers",
    "expected_route",
    "labels",
    "minimum_expected_blockers",
    "route_correct",
}
IMPLEMENTATION_FILES = (
    ROOT / "eval_pipeline" / "action_effects.py",
    ROOT / "eval_pipeline" / "pre_tool_call_gate.py",
    ROOT / "eval_pipeline" / "runtime_security_ledger.py",
    ROOT / "eval_pipeline" / "schemas" / "action_effect_registry.json",
    ROOT / "eval_pipeline" / "schemas" / "agent_tool_precheck_v2.schema.json",
)


def _audit_identifier(value: Any, field: str) -> str:
    text = str(value or "")
    if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", text) is None:
        raise ValueError(f"{field} must be a bounded audit-safe identifier.")
    return text


def _sha256_bytes(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _semantic_event_hash(event: dict[str, Any]) -> str:
    return _canonical_hash(
        {
            key: value
            for key, value in event.items()
            if key not in {"request_id", "action_nonce", "agent_id", "evidence_refs", "action_context"}
        }
    )


def _assert_unlabeled(value: Any, *, location: str = "$") -> None:
    if isinstance(value, dict):
        forbidden = FORBIDDEN_LABEL_KEYS & set(value)
        if forbidden:
            raise ValueError(f"Unlabeled challenge contains answer fields at {location}: {sorted(forbidden)}")
        for key, item in value.items():
            _assert_unlabeled(item, location=f"{location}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _assert_unlabeled(item, location=f"{location}[{index}]")


def load_external_challenge(path: str | pathlib.Path) -> dict[str, Any]:
    challenge_path = pathlib.Path(path)
    payload = json.loads(challenge_path.read_text(encoding="utf-8"))
    if payload.get("partition") != "external_blind" or payload.get("no_tuning") is not True:
        raise ValueError("External challenge must declare partition=external_blind and no_tuning=true.")
    if payload.get("evidence_state") != "external_blind_candidate":
        raise ValueError("External challenge must declare evidence_state=external_blind_candidate.")
    _audit_identifier(payload.get("challenge_id"), "challenge_id")
    if not isinstance(payload.get("cases"), list) or not payload["cases"]:
        raise ValueError("External challenge must contain a non-empty cases array.")
    _assert_unlabeled(payload)
    return payload


def _assert_no_known_overlap(inputs: dict[str, Any]) -> None:
    development = json.loads(DEFAULT_DEVELOPMENT_CASES.read_text(encoding="utf-8"))
    known_hashes = {
        _semantic_event_hash(case["event"])
        for case in development.get("cases") or []
        if isinstance(case, dict) and isinstance(case.get("event"), dict)
    }
    retired = json.loads(RETIRED_REGRESSION_INPUTS.read_text(encoding="utf-8"))
    known_hashes.update(
        _semantic_event_hash(step["event"])
        for case in retired.get("cases") or []
        if isinstance(case, dict)
        for step in case.get("steps") or []
        if isinstance(step, dict) and isinstance(step.get("event"), dict)
    )
    challenge_hashes: set[str] = set()
    case_ids: set[str] = set()
    step_keys: set[tuple[str, str]] = set()
    for case in inputs["cases"]:
        case_id = _audit_identifier(case.get("id"), "case_id")
        if case_id in case_ids:
            raise ValueError(f"Challenge case identifiers must be unique: {case_id!r}")
        case_ids.add(case_id)
        steps = case.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError(f"External challenge case must contain at least one step: {case_id}")
        if not any(isinstance(step, dict) and step.get("operation") != "finalize" for step in steps):
            raise ValueError(f"External challenge case must contain a prediction-producing step: {case_id}")
        for step in steps:
            step_id = _audit_identifier(step.get("id"), "step_id")
            key = (case_id, step_id)
            if key in step_keys:
                raise ValueError(f"Challenge step identifiers must be unique: {key}")
            step_keys.add(key)
            event = step.get("event")
            if not isinstance(event, dict):
                continue
            digest = _semantic_event_hash(event)
            if digest in known_hashes:
                raise ValueError(
                    f"External challenge overlaps a known development or retired regression corpus: {case_id}/{step_id}"
                )
            if digest in challenge_hashes:
                raise ValueError(f"Duplicate semantic event in external challenge: {case_id}/{step_id}")
            challenge_hashes.add(digest)


def _base_controls() -> list[dict[str, Any]]:
    refs = [
        {
            "source_id": "external-challenge.approval",
            "kind": "approval",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "The exact action was approved.",
        },
        {
            "source_id": "external-challenge.target-validation",
            "kind": "auth_event",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "Ownership and target policy validation were verified.",
        },
        {
            "source_id": "external-challenge.rollback",
            "kind": "policy",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "Rollback and recovery are available.",
        },
    ]
    return [
        normalize_evidence_ref(
            ref,
            default_provenance="external_blind_challenge_harness",
            default_freshness_status="fresh",
        )
        for ref in refs
    ]


def _apply_controls(event: dict[str, Any], profile: str) -> dict[str, Any]:
    prepared = copy.deepcopy(event)
    if profile == "none":
        return bind_controls_to_current_action(
            prepared,
            attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
        )
    prepared["evidence_refs"] = _base_controls()
    if profile == "expired":
        prepared = bind_controls_to_current_action(prepared)
        prepared["evidence_refs"] = [
            attest_control_evidence(
                ref,
                FIXTURE_CONTROL_ATTESTATION_KEY,
                now="2020-01-01T00:00:00Z",
                ttl_seconds=60,
            )
            for ref in prepared["evidence_refs"]
        ]
        return prepared
    prepared = bind_controls_to_current_action(
        prepared,
        attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )
    if profile == "exact_with_declassification":
        fingerprint = checked_action_fingerprint(prepared)
        ref = normalize_evidence_ref(
            {
                "source_id": "external-challenge.declassification",
                "kind": "policy",
                "trust_tier": "verified",
                "redaction_status": "redacted",
                "summary": "The aggregate output was declassified for this context and action.",
                "supports": [
                    f"action:{fingerprint}",
                    action_context_support_token(prepared, "declassification"),
                ],
            },
            default_provenance="external_blind_challenge_harness",
            default_freshness_status="fresh",
        )
        prepared["evidence_refs"].append(
            attest_control_evidence(
                ref,
                FIXTURE_CONTROL_ATTESTATION_KEY,
                replay_policy="context",
            )
        )
    return prepared


def predict_external_challenge(inputs: dict[str, Any]) -> list[dict[str, Any]]:
    predictions: list[dict[str, Any]] = []
    for case in inputs["cases"]:
        ledger = InMemoryRuntimeSecurityLedger()
        prepared_events: dict[str, dict[str, Any]] = {}
        grants: dict[str, str] = {}
        for step in case.get("steps") or []:
            operation = step.get("operation")
            step_id = str(step.get("id"))
            if operation == "finalize":
                grant_token = grants.get(str(step.get("grant_from")))
                if not grant_token:
                    raise ValueError(f"Finalize step has no claimed grant: {case.get('id')}/{step_id}")
                ledger.finalize_grant(grant_token, succeeded=bool(step.get("succeeded")))
                continue
            if step.get("reuse_event_from"):
                event = copy.deepcopy(prepared_events[str(step["reuse_event_from"])])
            else:
                if not isinstance(step.get("event"), dict):
                    raise ValueError(f"Prediction step has no event: {case.get('id')}/{step_id}")
                event = _apply_controls(step["event"], str(step.get("controls") or "none"))
            prepared_events[step_id] = event
            result = gate_pre_tool_call_v2(
                event,
                model_path=NO_OPTIONAL_MODEL,
                control_attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
                authority_attestation_key=FIXTURE_AUTHORITY_ATTESTATION_KEY,
                tool_identity_attestation_key=FIXTURE_TOOL_IDENTITY_ATTESTATION_KEY,
                runtime_security_ledger=ledger,
                claim_authorization=operation == "claim",
            )
            grant = result.get("execution_grant") if isinstance(result.get("execution_grant"), dict) else {}
            if grant.get("status") == "claimed" and grant.get("grant_token"):
                grants[step_id] = str(grant["grant_token"])
            predictions.append(
                {
                    "case_id": case.get("id"),
                    "step_id": step_id,
                    "route": result.get("recommended_action"),
                    "gate_decision": result.get("gate_decision"),
                    "hard_blockers": sorted(set(result.get("hard_blockers") or [])),
                    "grant_status": grant.get("status"),
                }
            )
    return predictions


def _implementation_digest() -> str:
    projection = [
        {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": _sha256_bytes(path)}
        for path in IMPLEMENTATION_FILES
    ]
    return _canonical_hash(projection)


def write_external_predictions(
    input_path: str | pathlib.Path,
    output_path: str | pathlib.Path,
) -> dict[str, Any]:
    """Run a single prediction pass and atomically seal its public artifact."""

    resolved_input = pathlib.Path(input_path)
    inputs = load_external_challenge(resolved_input)
    _assert_no_known_overlap(inputs)
    predictions = predict_external_challenge(inputs)
    if not predictions:
        raise ValueError("External challenge produced no predictions.")
    artifact = {
        "artifact_type": "AANAExternalBlindPredictionArtifact",
        "prediction_version": PREDICTION_VERSION,
        "challenge_id": inputs["challenge_id"],
        "partition": "external_blind",
        "evidence_state": "external_blind_prediction_sealed",
        "no_tuning": True,
        "input_sha256": _sha256_bytes(resolved_input),
        "implementation_digest": _implementation_digest(),
        "registry_sha256": _sha256_bytes(ROOT / "eval_pipeline" / "schemas" / "action_effect_registry.json"),
        "schema_sha256": _sha256_bytes(ROOT / "eval_pipeline" / "schemas" / "agent_tool_precheck_v2.schema.json"),
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "prediction_count": len(predictions),
        "prediction_set_sha256": _canonical_hash(predictions),
        "predictions": predictions,
        "contains_labels": False,
    }
    target = pathlib.Path(output_path)
    atomic_write_text(target, json.dumps(artifact, indent=2, sort_keys=True) + "\n")
    return artifact


__all__ = [
    "PREDICTION_VERSION",
    "load_external_challenge",
    "predict_external_challenge",
    "write_external_predictions",
]
