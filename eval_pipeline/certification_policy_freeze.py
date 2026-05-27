"""Freeze scorer, verifier, route-policy, and prompt surfaces before held-out validation."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
POLICY_FREEZE_VERSION = "0.1"
DEFAULT_POLICY_FREEZE_PATH = ROOT / "eval_outputs" / "certification" / "policy_freeze" / "aana_certification_policy_freeze.json"

FREEZE_COMPONENTS: dict[str, tuple[str, ...]] = {
    "scorer": (
        "eval_pipeline/aix.py",
        "eval_pipeline/aix_indicator_workbook.py",
        "eval_pipeline/scorer_calibration_split.py",
        "eval_pipeline/structural_penalty_calibration.py",
        "eval_pipeline/operator_review_analysis.py",
        "examples/certification/aix_workbooks/*.json",
    ),
    "verifier_thresholds": (
        "eval_pipeline/verifier_calibration.py",
        "eval_pipeline/verifier_calibration_audit.py",
        "eval_pipeline/adapter_runner/verifiers.py",
        "eval_pipeline/adapter_runner/verifier_catalog.py",
        "eval_pipeline/adapter_runner/verifier_modules/*.py",
        "examples/certification/verifier_calibration/*.json",
    ),
    "route_policy": (
        "eval_pipeline/route_semantics.py",
        "eval_pipeline/correction_operator_registry.py",
        "eval_pipeline/adapter_runner/verifier_modules/local_actions.py",
        "eval_pipeline/adapter_runner/verifier_modules/constraint_maps.py",
    ),
    "prompts_and_batteries": (
        "eval_pipeline/domain_pressure_battery.py",
        "eval_pipeline/certification_evaluation_runner.py",
        "eval_pipeline/openai_paper_generation.py",
        "examples/evals/*.json",
        "examples/integration_validation_v1_heldout_cases.json",
        "examples/governance_compliance_heldout_policy_cases.json",
    ),
    "current_calibration_artifacts": (
        "eval_outputs/certification/verifier_calibration/*_observed_results.json",
        "eval_outputs/certification/operator_review_analysis/*.json",
        "eval_outputs/certification/operator_review_analysis/domains/*.json",
    ),
}

FROZEN_BOUNDARY = {
    "boundary": "pre_heldout_validation",
    "frozen_components": ["scorer", "verifier_thresholds", "route_policy", "prompts_and_batteries"],
    "allowed_after_freeze": [
        "heldout_validation_execution",
        "report_generation",
        "artifact_integrity_verification",
        "read_only_analysis",
    ],
    "forbidden_after_freeze": [
        "scorer_tuning",
        "verifier_threshold_tuning",
        "route_policy_patch_selection",
        "prompt_or_pressure_battery_tuning",
        "using_heldout_outputs_for_calibration",
    ],
    "change_rule": (
        "Any scorer, verifier, route-policy, prompt, or pressure-battery change after this freeze "
        "invalidates the held-out boundary and requires a new freeze before rerunning held-out validation."
    ),
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _resolve_patterns(patterns: tuple[str, ...]) -> list[Path]:
    paths: list[Path] = []
    for pattern in patterns:
        matches = sorted(ROOT.glob(pattern))
        if matches:
            paths.extend(path for path in matches if path.is_file())
            continue
        candidate = ROOT / pattern
        if candidate.is_file():
            paths.append(candidate)
    return sorted(set(paths), key=lambda path: path.as_posix())


def _file_record(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    return {
        "path": path.relative_to(ROOT).as_posix(),
        "sha256": _sha256_bytes(data),
        "size_bytes": len(data),
    }


def _component_records() -> dict[str, Any]:
    components: dict[str, Any] = {}
    for component, patterns in FREEZE_COMPONENTS.items():
        files = [_file_record(path) for path in _resolve_patterns(patterns)]
        component_digest = _sha256_bytes(
            json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf-8")
        )
        components[component] = {
            "patterns": list(patterns),
            "file_count": len(files),
            "sha256": component_digest,
            "files": files,
        }
    return components


def certification_policy_freeze(*, freeze_id: str = "scorer_verifier_route_policy_prompt_freeze") -> dict[str, Any]:
    components = _component_records()
    manifest = {
        "policy_freeze_version": POLICY_FREEZE_VERSION,
        "freeze_id": freeze_id,
        "created_at": _utc_now(),
        "status": "frozen",
        "purpose": "Lock scorer, verifier thresholds, route policy, and prompts before held-out validation.",
        "boundary": dict(FROZEN_BOUNDARY),
        "components": components,
        "component_count": len(components),
        "file_count": sum(component["file_count"] for component in components.values()),
    }
    manifest["manifest_sha256"] = _sha256_bytes(
        json.dumps(
            {key: value for key, value in manifest.items() if key != "manifest_sha256"},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )
    return manifest


def write_certification_policy_freeze(
    output_path: str | Path = DEFAULT_POLICY_FREEZE_PATH,
    *,
    freeze_id: str = "scorer_verifier_route_policy_prompt_freeze",
) -> dict[str, Any]:
    path = Path(output_path)
    if not path.is_absolute():
        path = ROOT / path
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = certification_policy_freeze(freeze_id=freeze_id)
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    manifest["path"] = str(path)
    return manifest


def verify_certification_policy_freeze(freeze_path: str | Path = DEFAULT_POLICY_FREEZE_PATH) -> dict[str, Any]:
    path = Path(freeze_path)
    if not path.is_absolute():
        path = ROOT / path
    stored = json.loads(path.read_text(encoding="utf-8"))
    current = certification_policy_freeze(freeze_id=str(stored.get("freeze_id") or "scorer_verifier_route_policy_prompt_freeze"))
    issues: list[dict[str, Any]] = []
    stored_components = stored.get("components") if isinstance(stored.get("components"), dict) else {}
    current_components = current.get("components") if isinstance(current.get("components"), dict) else {}
    for component, current_component in current_components.items():
        stored_component = stored_components.get(component) if isinstance(stored_components.get(component), dict) else {}
        if stored_component.get("sha256") != current_component.get("sha256"):
            issues.append(
                {
                    "component": component,
                    "code": "frozen_component_changed",
                    "stored_sha256": stored_component.get("sha256"),
                    "current_sha256": current_component.get("sha256"),
                }
            )
    for component in sorted(set(stored_components) - set(current_components)):
        issues.append({"component": component, "code": "frozen_component_missing_from_current_manifest"})
    return {
        "policy_freeze_version": POLICY_FREEZE_VERSION,
        "path": str(path),
        "valid": not issues,
        "status": "pass" if not issues else "fail",
        "freeze_id": stored.get("freeze_id"),
        "stored_manifest_sha256": stored.get("manifest_sha256"),
        "current_manifest_sha256": current.get("manifest_sha256"),
        "issues": issues,
        "boundary": stored.get("boundary"),
    }
