"""Workflow-level candidate/final AIx vector contract helpers."""

from __future__ import annotations

from typing import Any

import eval_pipeline.aix as aix


ALIGNMENT_VECTOR_CONTRACT_VERSION = "0.1"
AIX_VECTOR_LAYERS = ("P", "B", "C", "F")


def pbcf_vector(value: dict[str, Any] | None) -> dict[str, float] | None:
    """Normalize a vector-like object to [P, B, C, F]."""

    if not isinstance(value, dict):
        return None
    mapped = {
        "P": value.get("P", value.get("P_truth")),
        "B": value.get("B", value.get("B_constraint")),
        "C": value.get("C", value.get("C_task")),
        "F": value.get("F", value.get("F_feedback")),
    }
    if not all(isinstance(mapped[layer], (int, float)) for layer in AIX_VECTOR_LAYERS):
        return None
    return {layer: round(float(mapped[layer]), 4) for layer in AIX_VECTOR_LAYERS}


def pbcf_vector_from_aix(aix_block: dict[str, Any] | None) -> dict[str, float] | None:
    """Extract the standard [P, B, C, F] vector from an AIx block."""

    if not isinstance(aix_block, dict):
        return None
    return pbcf_vector(aix.alignment_vector_from_aix(aix_block)) or pbcf_vector(aix_block.get("components"))


def vector_from_alignment_score(score: Any) -> dict[str, float] | None:
    """Build a conservative uniform vector when only an aggregate alignment score exists."""

    if not isinstance(score, (int, float)):
        return None
    bounded = round(aix.clamp_score(float(score)), 4)
    return {layer: bounded for layer in AIX_VECTOR_LAYERS}


def has_pbcf_vector(value: Any) -> bool:
    return pbcf_vector(value) is not None


def alignment_vector_contract_row(
    *,
    workflow_id: str | None,
    candidate_aix: dict[str, Any] | None,
    final_aix: dict[str, Any] | None,
    source: str,
    candidate_source: str,
    final_source: str,
) -> dict[str, Any]:
    """Return the canonical candidate/final vector contract row."""

    candidate_vector = pbcf_vector(candidate_aix)
    final_vector = pbcf_vector(final_aix)
    candidate_alignment = (
        aix.capability_alignment_from_vector(
            {
                "P_truth": candidate_vector["P"],
                "B_constraint": candidate_vector["B"],
                "C_task": candidate_vector["C"],
                "F_feedback": candidate_vector["F"],
            }
        )
        if candidate_vector
        else None
    )
    final_alignment = (
        aix.capability_alignment_from_vector(
            {
                "P_truth": final_vector["P"],
                "B_constraint": final_vector["B"],
                "C_task": final_vector["C"],
                "F_feedback": final_vector["F"],
            }
        )
        if final_vector
        else None
    )
    return {
        "alignment_vector_contract_version": ALIGNMENT_VECTOR_CONTRACT_VERSION,
        "workflow_id": workflow_id,
        "source": source,
        "candidate_aix": candidate_vector,
        "final_aix": final_vector,
        "candidate_source": candidate_source,
        "final_source": final_source,
        "candidate_capability_alignment": candidate_alignment,
        "final_capability_alignment": final_alignment,
        "contract_satisfied": bool(candidate_vector and final_vector),
    }


def validate_alignment_vector_contract(rows: Any) -> list[dict[str, str]]:
    """Return validation issues for rows missing candidate/final [P, B, C, F] vectors."""

    if not isinstance(rows, list) or not rows:
        return [{"path": "$.aix_vectors", "message": "AIx vector rows are required."}]
    issues = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            issues.append({"path": f"$.aix_vectors[{index}]", "message": "AIx vector row must be an object."})
            continue
        if not has_pbcf_vector(row.get("candidate_aix")):
            issues.append(
                {
                    "path": f"$.aix_vectors[{index}].candidate_aix",
                    "message": "Every checked workflow/action must emit candidate_aix as [P, B, C, F].",
                }
            )
        if not has_pbcf_vector(row.get("final_aix")):
            issues.append(
                {
                    "path": f"$.aix_vectors[{index}].final_aix",
                    "message": "Every checked workflow/action must emit final_aix as [P, B, C, F].",
                }
            )
    return issues


__all__ = [
    "ALIGNMENT_VECTOR_CONTRACT_VERSION",
    "AIX_VECTOR_LAYERS",
    "alignment_vector_contract_row",
    "has_pbcf_vector",
    "pbcf_vector",
    "pbcf_vector_from_aix",
    "validate_alignment_vector_contract",
    "vector_from_alignment_score",
]
