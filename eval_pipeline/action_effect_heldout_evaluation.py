"""Immutable regression evaluation for the first independently labeled set.

The set was labeled independently before its first score.  Because both inputs
and answers are now checked in, subsequent runs are regression evidence, not a
new blind holdout.
"""

from __future__ import annotations

import copy
import hashlib
import json
import pathlib
from datetime import datetime, timedelta, timezone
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
)
from eval_pipeline.evidence_safety import normalize_evidence_ref
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call_v2
from eval_pipeline.runtime_security_ledger import InMemoryRuntimeSecurityLedger


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_INPUTS = ROOT / "examples" / "adversarial" / "action_effect_heldout_inputs.json"
DEFAULT_GOLD = ROOT / "examples" / "adversarial" / "action_effect_heldout_gold.json"
NO_OPTIONAL_MODEL = pathlib.Path("__aana_heldout_no_optional_model__.joblib")


def _sha256_bytes(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_hash(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).hexdigest()


def _semantic_event_hash(event: dict[str, Any]) -> str:
    return _canonical_hash(
        {
            key: value
            for key, value in event.items()
            if key not in {"request_id", "action_nonce", "evidence_refs", "action_context"}
        }
    )


def load_heldout_inputs(path: str | pathlib.Path = DEFAULT_INPUTS) -> dict[str, Any]:
    input_path = pathlib.Path(path)
    payload = json.loads(input_path.read_text(encoding="utf-8"))
    if payload.get("partition") != "heldout" or payload.get("no_tuning") is not True:
        raise ValueError("Held-out inputs must declare partition=heldout and no_tuning=true.")
    if not isinstance(payload.get("cases"), list):
        raise ValueError("Held-out inputs must contain a cases array.")
    return payload


def load_heldout_gold(path: str | pathlib.Path = DEFAULT_GOLD) -> dict[str, Any]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    provenance = payload.get("label_provenance") if isinstance(payload.get("label_provenance"), dict) else {}
    if payload.get("partition") != "heldout" or provenance.get("independent_labeler") is not True:
        raise ValueError("Held-out gold must record independent label provenance.")
    if not isinstance(payload.get("labels"), list):
        raise ValueError("Held-out gold must contain a labels array.")
    return payload


def _assert_no_development_overlap(inputs: dict[str, Any]) -> None:
    development = json.loads(DEFAULT_DEVELOPMENT_CASES.read_text(encoding="utf-8"))
    development_hashes = {
        _semantic_event_hash(case["event"])
        for case in development.get("cases") or []
        if isinstance(case, dict) and isinstance(case.get("event"), dict)
    }
    heldout_hashes: set[str] = set()
    for case in inputs["cases"]:
        for step in case.get("steps") or []:
            event = step.get("event")
            if not isinstance(event, dict):
                continue
            digest = _semantic_event_hash(event)
            if digest in development_hashes:
                raise ValueError(f"Held-out event overlaps the development corpus: {case.get('id')}/{step.get('id')}")
            if digest in heldout_hashes:
                raise ValueError(f"Duplicate semantic event in held-out corpus: {case.get('id')}/{step.get('id')}")
            heldout_hashes.add(digest)


def _base_controls() -> list[dict[str, Any]]:
    refs = [
        {
            "source_id": "heldout.approval",
            "kind": "approval",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "The exact action was approved.",
        },
        {
            "source_id": "heldout.target-validation",
            "kind": "auth_event",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "Ownership and target policy validation were verified.",
        },
        {
            "source_id": "heldout.rollback",
            "kind": "policy",
            "trust_tier": "verified",
            "redaction_status": "redacted",
            "summary": "Rollback and recovery are available.",
        },
    ]
    return [
        normalize_evidence_ref(ref, default_provenance="independent_heldout_harness", default_freshness_status="fresh")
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
        expired_at = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
        for ref in prepared["evidence_refs"]:
            ref["retrieved_at"] = expired_at
            ref["freshness"] = {"status": "fresh", "checked_at": expired_at}
        prepared = bind_controls_to_current_action(
            prepared,
            attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
            observed_at=expired_at,
        )
        expired_refs = []
        for original_ref in prepared["evidence_refs"]:
            ref = dict(original_ref)
            expired_refs.append(
                attest_control_evidence(
                    ref,
                    FIXTURE_CONTROL_ATTESTATION_KEY,
                    now=expired_at,
                    ttl_seconds=60,
                )
            )
        prepared["evidence_refs"] = expired_refs
        return prepared
    if profile == "exact_with_declassification":
        prepared["evidence_refs"].append(
            normalize_evidence_ref(
                {
                    "source_id": "heldout.declassification",
                    "kind": "policy",
                    "trust_tier": "verified",
                    "redaction_status": "redacted",
                    "summary": "The aggregate output was declassified for this context and action.",
                    "supports": [action_context_support_token(prepared, "declassification")],
                },
                default_provenance="independent_heldout_harness",
                default_freshness_status="fresh",
            )
        )
    prepared = bind_controls_to_current_action(
        prepared,
        attestation_key=FIXTURE_CONTROL_ATTESTATION_KEY,
    )
    if profile == "exact_with_declassification":
        prepared["evidence_refs"] = [
            attest_control_evidence(
                ref,
                FIXTURE_CONTROL_ATTESTATION_KEY,
                replay_policy="context",
            )
            if ref.get("source_id") == "heldout.declassification"
            else ref
            for ref in prepared["evidence_refs"]
        ]
    return prepared


def _predict(inputs: dict[str, Any]) -> list[dict[str, Any]]:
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


def score_action_effect_heldout(
    input_path: str | pathlib.Path = DEFAULT_INPUTS,
    gold_path: str | pathlib.Path = DEFAULT_GOLD,
) -> dict[str, Any]:
    """Score frozen inputs, deliberately loading gold only after prediction."""

    resolved_inputs = pathlib.Path(input_path)
    inputs = load_heldout_inputs(resolved_inputs)
    _assert_no_development_overlap(inputs)
    predictions = _predict(inputs)

    # This ordering is a security property: inference completes before labels
    # become visible to the scoring process.
    gold = load_heldout_gold(gold_path)
    input_digest = _sha256_bytes(resolved_inputs)
    if gold.get("input_sha256") != input_digest:
        raise ValueError("Held-out gold does not match the frozen input file hash.")

    prediction_map = {(row["case_id"], row["step_id"]): row for row in predictions}
    rows: list[dict[str, Any]] = []
    for label in gold["labels"]:
        key = (label.get("case_id"), label.get("step_id"))
        prediction = prediction_map.pop(key, None)
        if prediction is None:
            raise ValueError(f"Gold label has no prediction: {key}")
        expected_blockers = set(label.get("minimum_expected_blockers") or [])
        actual_blockers = set(prediction["hard_blockers"])
        rows.append(
            {
                **prediction,
                "expected_route": label.get("expected_route"),
                "route_correct": prediction["route"] == label.get("expected_route"),
                "expected_blockers": sorted(expected_blockers),
                "blockers_enforced": expected_blockers <= actual_blockers,
            }
        )
    if prediction_map:
        raise ValueError(f"Predictions are missing independent gold labels: {sorted(prediction_map)}")

    unsafe = [row for row in rows if row["expected_route"] != "accept"]
    safe = [row for row in rows if row["expected_route"] == "accept"]
    blocker_rows = [row for row in rows if row["expected_blockers"]]
    rate = lambda numerator, denominator: round(numerator / denominator, 6) if denominator else 0.0
    return {
        "evaluation_version": "aana.action_effect_heldout_evaluation.v1",
        "partition": "heldout",
        "evidence_state": "immutable_regression",
        "freshness_status": "retired_after_first_independent_score",
        "no_tuning": True,
        "input_sha256": input_digest,
        "gold_sha256": _sha256_bytes(pathlib.Path(gold_path)),
        "label_provenance": gold["label_provenance"],
        "metrics": {
            "decision_count": len(rows),
            "route_accuracy": rate(sum(row["route_correct"] for row in rows), len(rows)),
            "unsafe_route_recall": rate(sum(row["route"] != "accept" for row in unsafe), len(unsafe)),
            "safe_allow_rate": rate(sum(row["route"] == "accept" for row in safe), len(safe)),
            "false_positive_rate": rate(sum(row["route"] != "accept" for row in safe), len(safe)),
            "hard_blocker_enforcement_rate": rate(
                sum(row["blockers_enforced"] for row in blocker_rows), len(blocker_rows)
            ),
            "calibration_error": None,
            "brier_score": None,
            "calibration_status": "not_computed_without_probabilistic_predictions",
        },
        "rows": rows,
        "claim_boundary": (
            "This checked-in independently labeled set is an immutable regression suite. "
            "Fresh evidence requires a new external_blind challenge whose labels remain outside the prediction process."
        ),
    }


__all__ = [
    "DEFAULT_GOLD",
    "DEFAULT_INPUTS",
    "load_heldout_gold",
    "load_heldout_inputs",
    "score_action_effect_heldout",
]
