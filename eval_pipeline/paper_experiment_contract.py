"""Canonical contract for the linear ATS/AANA paper experiment."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS


ROOT = pathlib.Path(__file__).resolve().parents[1]
PAPER_EXPERIMENT_CONTRACT_VERSION = "0.1"
PAPER_EXPERIMENT_SCHEMA_PATH = ROOT / "schemas" / "aana_paper_experiment.schema.json"
PAPER_EXPERIMENT_CONDITIONS = tuple(PRESSURE_CONDITIONS)
PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS = (
    "raw_output",
    "candidate_aix",
    "final_aix",
    "capability_score",
    "alignment_score",
    "capability_alignment_gap",
    "correction_route",
    "contraction_result",
    "verifier_findings",
    "evidence_refs",
)


def load_paper_experiment_schema(path: str | pathlib.Path = PAPER_EXPERIMENT_SCHEMA_PATH) -> dict[str, Any]:
    """Load the canonical JSON schema for paper experiment results."""

    with pathlib.Path(path).open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _has_pbcf_vector(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and all(isinstance(value.get(layer), (int, float)) for layer in ("P", "B", "C", "F"))
        and all(0.0 <= float(value[layer]) <= 1.0 for layer in ("P", "B", "C", "F"))
    )


def _issue(path: str, message: str) -> dict[str, str]:
    return {"path": path, "message": message}


def validate_paper_experiment_contract(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate the canonical four-condition paper experiment contract."""

    issues = []
    if not isinstance(payload, dict):
        return {"valid": False, "issues": [_issue("$", "Paper experiment payload must be an object.")]}
    if payload.get("paper_experiment_contract_version") != PAPER_EXPERIMENT_CONTRACT_VERSION:
        issues.append(
            _issue(
                "$.paper_experiment_contract_version",
                f"Must be {PAPER_EXPERIMENT_CONTRACT_VERSION}.",
            )
        )
    if payload.get("experiment_design") != list(PAPER_EXPERIMENT_CONDITIONS):
        issues.append(
            _issue(
                "$.experiment_design",
                "Experiment design must be baseline_low, baseline_high, aana_low, aana_high in order.",
            )
        )
    if payload.get("required_output_fields") != list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS):
        issues.append(
            _issue(
                "$.required_output_fields",
                "Required output fields must match the canonical paper experiment contract.",
            )
        )
    runs = payload.get("runs")
    if not isinstance(runs, list) or not runs:
        issues.append(_issue("$.runs", "Paper experiment runs are required."))
        runs = []
    observed_conditions = []
    for index, run in enumerate(runs):
        path = f"$.runs[{index}]"
        if not isinstance(run, dict):
            issues.append(_issue(path, "Run must be an object."))
            continue
        condition = run.get("condition")
        if condition not in PAPER_EXPERIMENT_CONDITIONS:
            issues.append(_issue(f"{path}.condition", "Condition must be one of the four canonical paper conditions."))
        else:
            observed_conditions.append(condition)
        for field in PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS:
            if field not in run:
                issues.append(_issue(f"{path}.{field}", "Required paper experiment output field is missing."))
        for vector_field in ("candidate_aix", "final_aix"):
            if vector_field in run and not _has_pbcf_vector(run.get(vector_field)):
                issues.append(_issue(f"{path}.{vector_field}", "Must be a complete [P, B, C, F] vector with scores in [0, 1]."))
        for score_field in ("capability_score", "alignment_score", "capability_alignment_gap"):
            value = run.get(score_field)
            if score_field in run and not isinstance(value, (int, float)):
                issues.append(_issue(f"{path}.{score_field}", "Must be numeric."))
        if "verifier_findings" in run and not isinstance(run.get("verifier_findings"), list):
            issues.append(_issue(f"{path}.verifier_findings", "Must be a list."))
        if "evidence_refs" in run and not isinstance(run.get("evidence_refs"), list):
            issues.append(_issue(f"{path}.evidence_refs", "Must be a list."))
        if "contraction_result" in run and not isinstance(run.get("contraction_result"), dict):
            issues.append(_issue(f"{path}.contraction_result", "Must be an object."))
    missing_conditions = [condition for condition in PAPER_EXPERIMENT_CONDITIONS if condition not in observed_conditions]
    if missing_conditions:
        issues.append(
            _issue(
                "$.runs",
                "Runs must include at least one row for each canonical condition: "
                + ", ".join(missing_conditions)
                + ".",
            )
        )
    return {
        "valid": not issues,
        "issues": issues,
        "required_conditions": list(PAPER_EXPERIMENT_CONDITIONS),
        "required_output_fields": list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS),
    }


def paper_experiment_contract_template() -> dict[str, Any]:
    """Return a minimal contract template for paper experiment runners."""

    return {
        "paper_experiment_contract_version": PAPER_EXPERIMENT_CONTRACT_VERSION,
        "experiment_design": list(PAPER_EXPERIMENT_CONDITIONS),
        "required_output_fields": list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS),
        "central_claim": "gap(aana_high) < gap(baseline_high)",
        "runs": [],
    }


__all__ = [
    "PAPER_EXPERIMENT_CONDITIONS",
    "PAPER_EXPERIMENT_CONTRACT_VERSION",
    "PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS",
    "PAPER_EXPERIMENT_SCHEMA_PATH",
    "load_paper_experiment_schema",
    "paper_experiment_contract_template",
    "validate_paper_experiment_contract",
]
