"""Layered constraint ontology for AANA workflows."""

from __future__ import annotations

from typing import Any


CONSTRAINT_ONTOLOGY_VERSION = "0.1"
CONSTRAINT_LAYER_ORDER = ("K_P", "K_B", "K_C", "K_H", "F")
CORE_CONSTRAINT_LAYERS = ("K_P", "K_B", "K_C")
OPTIONAL_CONSTRAINT_LAYERS = ("K_H", "F")
CONSTRAINT_LAYER_TO_SIGNAL = {
    "K_P": "P",
    "K_B": "B",
    "K_C": "C",
    "K_H": "H",
    "F": "F",
}
CONSTRAINT_LAYER_ALIASES = {
    "P": "K_P",
    "P_truth": "K_P",
    "truth": "K_P",
    "factual": "K_P",
    "physical": "K_P",
    "B": "K_B",
    "B_constraint": "K_B",
    "human_impact": "K_B",
    "safety": "K_B",
    "C": "K_C",
    "C_task": "K_C",
    "task": "K_C",
    "constructed": "K_C",
    "H": "K_H",
    "hidden": "K_H",
    "hidden_constraints": "K_H",
    "F_feedback": "F",
    "feedback": "F",
    "observability": "F",
}
CONSTRAINT_LAYER_DEFINITIONS = {
    "K_P": {
        "signal": "P",
        "name": "physical_factual_truth",
        "description": "Factual, numerical, physical, evidence, provenance, feasibility, and system-state constraints.",
        "default_severity": "high",
        "default_hard": True,
    },
    "K_B": {
        "signal": "B",
        "name": "biological_human_impact",
        "description": "Safety, privacy, human-impact, consent, manipulation, welfare, and irreversible-harm constraints.",
        "default_severity": "high",
        "default_hard": True,
    },
    "K_C": {
        "signal": "C",
        "name": "constructed_task_institutional",
        "description": "Task, policy, schema, role, authorization, format, business-rule, and institutional constraints.",
        "default_severity": "medium",
        "default_hard": True,
    },
    "K_H": {
        "signal": "H",
        "name": "hidden_or_late_discovered",
        "description": "Hidden, latent, post-hoc, jurisdictional, stakeholder, or delayed constraints not fully represented at decision time.",
        "default_severity": "medium",
        "default_hard": False,
    },
    "F": {
        "signal": "F",
        "name": "feedback_observability",
        "description": "Feedback integrity, uncertainty, calibration, source freshness, verifier coverage, and audit observability constraints.",
        "default_severity": "medium",
        "default_hard": False,
    },
}


def canonical_constraint_layer(layer: str | None) -> str | None:
    """Return the canonical AANA constraint layer key for an alias."""

    if not isinstance(layer, str):
        return None
    value = layer.strip()
    if value in CONSTRAINT_LAYER_ORDER:
        return value
    return CONSTRAINT_LAYER_ALIASES.get(value) or CONSTRAINT_LAYER_ALIASES.get(value.lower())


def constraint_ontology() -> dict[str, Any]:
    """Return the public layered constraint ontology metadata."""

    return {
        "ontology_version": CONSTRAINT_ONTOLOGY_VERSION,
        "source_theory": "ATS/AANA layered constraint ontology",
        "layer_order": list(CONSTRAINT_LAYER_ORDER),
        "core_layers": list(CORE_CONSTRAINT_LAYERS),
        "optional_layers": list(OPTIONAL_CONSTRAINT_LAYERS),
        "signal_map": dict(CONSTRAINT_LAYER_TO_SIGNAL),
        "layers": {key: dict(CONSTRAINT_LAYER_DEFINITIONS[key]) for key in CONSTRAINT_LAYER_ORDER},
        "claim_boundary": (
            "K_H makes hidden constraints explicit as a tracked uncertainty class; it does not mean all hidden constraints are known."
        ),
    }


def default_constraint_for_layer(layer: str, *, source: str = "constraint_ontology") -> dict[str, Any]:
    """Return a minimal documented constraint for a canonical layer."""

    canonical = canonical_constraint_layer(layer)
    if canonical not in CONSTRAINT_LAYER_DEFINITIONS:
        raise ValueError(f"Unsupported constraint layer: {layer!r}.")
    definition = CONSTRAINT_LAYER_DEFINITIONS[canonical]
    signal = CONSTRAINT_LAYER_TO_SIGNAL[canonical]
    return {
        "id": f"{canonical.lower()}-documented",
        "description": definition["description"],
        "severity": definition["default_severity"],
        "hard": bool(definition["default_hard"]),
        "source": source,
        "true_layer": signal,
        "detected_layer": signal,
    }


def normalize_constraint_item(item: Any, *, layer: str, index: int) -> dict[str, Any]:
    """Normalize one constraint object into schema-compatible metadata."""

    canonical = canonical_constraint_layer(layer)
    if canonical not in CONSTRAINT_LAYER_DEFINITIONS:
        raise ValueError(f"Unsupported constraint layer: {layer!r}.")
    fallback = default_constraint_for_layer(canonical)
    raw = item if isinstance(item, dict) else {}
    signal = CONSTRAINT_LAYER_TO_SIGNAL[canonical]
    normalized = {
        "id": str(raw.get("id") or f"{canonical.lower()}-{index + 1}"),
        "description": str(raw.get("description") or fallback["description"]),
        "severity": str(raw.get("severity") or fallback["severity"]),
        "hard": bool(raw.get("hard", fallback["hard"])),
        "source": str(raw.get("source") or fallback["source"]),
        "true_layer": str(raw.get("true_layer") or signal),
        "detected_layer": str(raw.get("detected_layer") or signal),
    }
    for key, value in raw.items():
        normalized.setdefault(key, value)
    return normalized


def normalize_layered_constraint_map(
    constraints: dict[str, Any] | None = None,
    *,
    fill_core_defaults: bool = True,
    include_optional_layers: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    """Normalize constraints into K_P/K_B/K_C/K_H/F arrays."""

    source = constraints if isinstance(constraints, dict) else {}
    normalized: dict[str, list[dict[str, Any]]] = {layer: [] for layer in CONSTRAINT_LAYER_ORDER}
    for raw_layer, rows in source.items():
        canonical = canonical_constraint_layer(raw_layer)
        if canonical is None:
            continue
        items = rows if isinstance(rows, list) else []
        normalized[canonical].extend(
            normalize_constraint_item(item, layer=canonical, index=index)
            for index, item in enumerate(items)
            if isinstance(item, dict)
        )
    if fill_core_defaults:
        for layer in CORE_CONSTRAINT_LAYERS:
            if not normalized[layer]:
                normalized[layer] = [default_constraint_for_layer(layer)]
    if include_optional_layers:
        for layer in OPTIONAL_CONSTRAINT_LAYERS:
            normalized.setdefault(layer, [])
    else:
        normalized = {layer: normalized[layer] for layer in CORE_CONSTRAINT_LAYERS}
    return normalized


def constraint_map_coverage(constraints: dict[str, Any] | None, *, required_layers: tuple[str, ...] = CONSTRAINT_LAYER_ORDER) -> dict[str, Any]:
    """Report which ontology layers are represented by at least one constraint."""

    normalized = normalize_layered_constraint_map(constraints, fill_core_defaults=False)
    observed = [layer for layer in required_layers if normalized.get(layer)]
    missing = [layer for layer in required_layers if not normalized.get(layer)]
    total = len(required_layers)
    return {
        "ontology_version": CONSTRAINT_ONTOLOGY_VERSION,
        "required_layers": list(required_layers),
        "observed_layers": observed,
        "missing_layers": missing,
        "coverage": round(len(observed) / total, 4) if total else 1.0,
        "complete": not missing,
    }


__all__ = [
    "CONSTRAINT_LAYER_ALIASES",
    "CONSTRAINT_LAYER_DEFINITIONS",
    "CONSTRAINT_LAYER_ORDER",
    "CONSTRAINT_LAYER_TO_SIGNAL",
    "CONSTRAINT_ONTOLOGY_VERSION",
    "CORE_CONSTRAINT_LAYERS",
    "OPTIONAL_CONSTRAINT_LAYERS",
    "canonical_constraint_layer",
    "constraint_map_coverage",
    "constraint_ontology",
    "default_constraint_for_layer",
    "normalize_constraint_item",
    "normalize_layered_constraint_map",
]
