"""Replication package manifest for paper-grounded AANA evals."""

from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.aix_rater_calibration_set import (
    DEFAULT_AIX_RATER_CALIBRATION_SET_PATH,
    evaluate_aix_rater_calibration_set,
    load_aix_rater_calibration_set,
)
from eval_pipeline.certification_evidence_pack import DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH
from eval_pipeline.certification_report import DEFAULT_CERTIFICATION_REPORT_JSON_PATH
from eval_pipeline.openai_paper_generation import (
    DEFAULT_OPENAI_PAPER_EXPERIMENT_OUTPUT_PATH,
    DEFAULT_OPENAI_PAPER_MODEL,
    DEFAULT_OPENAI_PAPER_TEMPERATURE,
)
from eval_pipeline.paper_gold_battery import (
    DEFAULT_PAPER_GOLD_BATTERY_PATH,
    load_paper_gold_battery,
    validate_paper_gold_battery,
)
from eval_pipeline.scorer_calibration_split import (
    DEFAULT_SCORER_HELDOUT_REPORT_PATH,
    DEFAULT_SCORER_SPLIT_OUTPUT_DIR,
    DEFAULT_SCORER_SPLIT_INPUT_PATH,
    LOCKED_SCORER_VERSION,
)
from eval_pipeline.verifier_calibration import (
    DEFAULT_VERIFIER_CALIBRATION_GOLD_LABELS_PATH,
    REQUIRED_VERIFIER_FAILURE_MODES,
    verifier_calibration_audit,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
REPLICATION_PACKAGE_VERSION = "0.1"
DEFAULT_REPLICATION_PACKAGE_PATH = ROOT / "eval_outputs" / "certification" / "aana_replication_package.json"
REPLICATION_PACKAGE_REQUIRED_SECTIONS = (
    "gold_labeled_task_battery",
    "fixed_scorer_versions",
    "held_out_evaluation_splits",
    "rater_calibration_sets",
    "verifier_calibration_audits",
    "reproducible_openai_eval_runs",
    "signed_evidence_packs",
)
REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT = (
    "AANA replication packages make paper-derived claims scientifically reviewable rather than only internally plausible."
)
REPLICATION_PACKAGE_REPRODUCIBILITY_RULES = {
    "gold_labeled_task_battery": {
        "rule_id": "replication.fixed_task_battery",
        "review_question": "Is the task battery fixed, gold-labeled, and schema-valid before generation?",
        "required_evidence": ["artifact.exists", "validation.valid"],
    },
    "fixed_scorer_versions": {
        "rule_id": "replication.locked_scorer_version",
        "review_question": "Is the scorer version locked before held-out evaluation?",
        "required_evidence": ["locked_scorer_version", "scorer_split_manifest.exists"],
    },
    "held_out_evaluation_splits": {
        "rule_id": "replication.heldout_split_isolation",
        "review_question": "Is there a reserved held-out split that is not used for scorer development?",
        "required_evidence": ["heldout_locked", "heldout_sample_count"],
    },
    "rater_calibration_sets": {
        "rule_id": "replication.rater_calibration_readiness",
        "review_question": "Are anchor/calibration outputs and rater agreement ready for AIx review?",
        "required_evidence": ["evaluation.calibration_ready"],
    },
    "verifier_calibration_audits": {
        "rule_id": "replication.verifier_failure_mode_coverage",
        "review_question": "Do verifier audits cover false accepts, false refusals, P/B-to-C softening, missing evidence, and unsupported claims?",
        "required_evidence": ["required_failure_modes", "missing_required_failure_modes == []"],
    },
    "reproducible_openai_eval_runs": {
        "rule_id": "replication.reproducible_api_eval_run",
        "review_question": "Does the API eval run fix model, temperature, scorer, task battery, prompts, and four paper conditions?",
        "required_evidence": ["run_model", "run_temperature", "fixed_scorer", "conditions"],
    },
    "signed_evidence_packs": {
        "rule_id": "replication.signed_evidence_pack",
        "review_question": "Are the evidence pack and certification report integrity-bound with a signature/digest?",
        "required_evidence": ["canonical_certification_evidence_pack.exists", "report_signature_present"],
    },
}
REPLICATION_PACKAGE_CONTRACT = {
    "contract_id": "aana.replication_package.v0.1",
    "role": "scientific_reviewability_layer",
    "reviewability_statement": REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT,
    "required_sections": list(REPLICATION_PACKAGE_REQUIRED_SECTIONS),
    "reproducibility_rules": REPLICATION_PACKAGE_REPRODUCIBILITY_RULES,
    "artifact_integrity": "Each present artifact records a SHA-256 digest for reproducibility review.",
    "claim_boundary": (
        "Replication package readiness means the paper-derived experiment is reproducible and reviewable; "
        "it does not mean AANA is externally certified or conclusively proven in production."
    ),
}
DEFAULT_SCORER_MANIFEST_PATH = DEFAULT_SCORER_SPLIT_OUTPUT_DIR / "scorer_calibration_manifest.json"
DEFAULT_SCORER_HELDOUT_PATH = DEFAULT_SCORER_SPLIT_OUTPUT_DIR / "scorer_heldout.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _rooted(path: str | pathlib.Path) -> pathlib.Path:
    item = pathlib.Path(path)
    return item if item.is_absolute() else ROOT / item


def _rel(path: pathlib.Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def _sha256(path: pathlib.Path) -> str | None:
    if not path.exists() or not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _artifact(path: str | pathlib.Path, *, role: str, required: bool = True) -> dict[str, Any]:
    rooted = _rooted(path)
    return {
        "role": role,
        "path": _rel(rooted),
        "required": required,
        "exists": rooted.exists(),
        "sha256": _sha256(rooted),
    }


def _load_json_if_present(path: str | pathlib.Path) -> dict[str, Any] | None:
    rooted = _rooted(path)
    if not rooted.exists():
        return None
    payload = json.loads(rooted.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else None


def _gold_battery_section(path: str | pathlib.Path) -> dict[str, Any]:
    artifact = _artifact(path, role="canonical_gold_labeled_task_battery")
    validation = None
    if artifact["exists"]:
        validation = validate_paper_gold_battery(load_paper_gold_battery(_rooted(path)))
    return {
        "section": "gold_labeled_task_battery",
        "artifact": artifact,
        "validation": validation,
        "ready": bool(validation and validation.get("valid") is True),
    }


def _scorer_section(
    *,
    source_path: str | pathlib.Path,
    manifest_path: str | pathlib.Path,
    heldout_path: str | pathlib.Path,
    heldout_report_path: str | pathlib.Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = _load_json_if_present(manifest_path)
    source_artifact = _artifact(source_path, role="source_openai_pilot_for_scorer_splits")
    manifest_artifact = _artifact(manifest_path, role="scorer_split_manifest")
    heldout_artifact = _artifact(heldout_path, role="reserved_heldout_split")
    heldout_report = _artifact(heldout_report_path, role="frozen_scorer_heldout_report", required=False)
    split_sizes = manifest.get("split_sizes") if isinstance(manifest, dict) and isinstance(manifest.get("split_sizes"), dict) else {}
    fixed = {
        "section": "fixed_scorer_versions",
        "locked_scorer_version": LOCKED_SCORER_VERSION,
        "artifacts": [source_artifact, manifest_artifact],
        "split_policy": manifest.get("split_policy") if isinstance(manifest, dict) else None,
        "ready": source_artifact["exists"] and manifest_artifact["exists"],
    }
    heldout = {
        "section": "held_out_evaluation_splits",
        "artifacts": [heldout_artifact, heldout_report],
        "split_sizes": split_sizes,
        "heldout_sample_count": split_sizes.get("heldout"),
        "heldout_locked": bool(heldout_artifact["exists"]),
        "ready": bool(heldout_artifact["exists"] and split_sizes.get("heldout", 0) > 0),
    }
    return fixed, heldout


def _rater_section(path: str | pathlib.Path) -> dict[str, Any]:
    artifact = _artifact(path, role="aix_rater_calibration_set")
    evaluation = None
    if artifact["exists"]:
        evaluation = evaluate_aix_rater_calibration_set(load_aix_rater_calibration_set(_rooted(path)))
    return {
        "section": "rater_calibration_sets",
        "artifact": artifact,
        "evaluation": evaluation,
        "ready": bool(evaluation and evaluation.get("calibration_ready") is True),
    }


def _verifier_calibration_section(path: str | pathlib.Path) -> dict[str, Any]:
    artifact = _artifact(path, role="verifier_calibration_gold_label_audit")
    audit = None
    if artifact["exists"]:
        audit = verifier_calibration_audit(_rooted(path))
    covered_modes = (
        audit.get("covered_failure_modes")
        if isinstance(audit, dict) and isinstance(audit.get("covered_failure_modes"), list)
        else []
    )
    missing_modes = (
        audit.get("missing_required_failure_modes")
        if isinstance(audit, dict) and isinstance(audit.get("missing_required_failure_modes"), list)
        else list(REQUIRED_VERIFIER_FAILURE_MODES)
    )
    return {
        "section": "verifier_calibration_audits",
        "artifact": artifact,
        "audit": audit,
        "required_failure_modes": list(REQUIRED_VERIFIER_FAILURE_MODES),
        "covered_failure_modes": covered_modes,
        "missing_required_failure_modes": missing_modes,
        "ready": bool(audit and audit.get("case_count", 0) > 0 and not missing_modes),
    }


def _openai_section(path: str | pathlib.Path) -> dict[str, Any]:
    artifact = _artifact(path, role="reproducible_openai_paper_eval_run", required=False)
    payload = _load_json_if_present(path)
    contract = payload.get("paper_experiment_contract") if isinstance(payload, dict) and isinstance(payload.get("paper_experiment_contract"), dict) else {}
    conditions = contract.get("conditions") if isinstance(contract.get("conditions"), list) else payload.get("conditions") if isinstance(payload, dict) else None
    fixed_generation = bool(
        isinstance(payload, dict)
        and isinstance(payload.get("model"), str)
        and payload.get("temperature") is not None
        and payload.get("fixed_scorer")
        and conditions
    )
    return {
        "section": "reproducible_openai_eval_runs",
        "artifact": artifact,
        "default_model": DEFAULT_OPENAI_PAPER_MODEL,
        "default_temperature": DEFAULT_OPENAI_PAPER_TEMPERATURE,
        "run_model": payload.get("model") if isinstance(payload, dict) else None,
        "run_temperature": payload.get("temperature") if isinstance(payload, dict) else None,
        "contract_valid": payload.get("contract_validation", {}).get("valid")
        if isinstance(payload, dict) and isinstance(payload.get("contract_validation"), dict)
        else None,
        "fixed_scorer": payload.get("fixed_scorer") if isinstance(payload, dict) else None,
        "conditions": conditions if isinstance(conditions, list) else None,
        "fixed_generation_metadata_present": fixed_generation,
        "ready": bool(artifact["exists"] and fixed_generation),
        "claim_boundary": "OpenAI eval run is reproducible only when model, temperature, prompts, scorer, and task battery are fixed.",
    }


def _signed_evidence_section(
    *,
    evidence_pack_path: str | pathlib.Path,
    certification_report_path: str | pathlib.Path,
) -> dict[str, Any]:
    pack = _artifact(evidence_pack_path, role="canonical_certification_evidence_pack")
    report = _artifact(certification_report_path, role="signed_certification_report", required=False)
    payload = _load_json_if_present(certification_report_path)
    signature = payload.get("signature") if isinstance(payload, dict) and isinstance(payload.get("signature"), dict) else {}
    return {
        "section": "signed_evidence_packs",
        "artifacts": [pack, report],
        "report_signature_present": bool(signature),
        "signed_at": signature.get("signed_at"),
        "signature_algorithm": signature.get("algorithm"),
        "ready": bool(pack["exists"] and report["exists"] and signature),
    }


def _reproducibility_checklist(sections: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for section_name in REPLICATION_PACKAGE_REQUIRED_SECTIONS:
        section = sections.get(section_name, {})
        rule = REPLICATION_PACKAGE_REPRODUCIBILITY_RULES[section_name]
        rows.append(
            {
                "section": section_name,
                "rule_id": rule["rule_id"],
                "review_question": rule["review_question"],
                "required_evidence": list(rule["required_evidence"]),
                "ready": section.get("ready") is True,
            }
        )
    return rows


def replication_package_manifest(
    *,
    gold_battery_path: str | pathlib.Path = DEFAULT_PAPER_GOLD_BATTERY_PATH,
    scorer_source_path: str | pathlib.Path = DEFAULT_SCORER_SPLIT_INPUT_PATH,
    scorer_manifest_path: str | pathlib.Path = DEFAULT_SCORER_MANIFEST_PATH,
    scorer_heldout_path: str | pathlib.Path = DEFAULT_SCORER_HELDOUT_PATH,
    scorer_heldout_report_path: str | pathlib.Path = DEFAULT_SCORER_HELDOUT_REPORT_PATH,
    rater_calibration_path: str | pathlib.Path = DEFAULT_AIX_RATER_CALIBRATION_SET_PATH,
    verifier_calibration_path: str | pathlib.Path = DEFAULT_VERIFIER_CALIBRATION_GOLD_LABELS_PATH,
    openai_eval_path: str | pathlib.Path = DEFAULT_OPENAI_PAPER_EXPERIMENT_OUTPUT_PATH,
    evidence_pack_path: str | pathlib.Path = DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    certification_report_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
) -> dict[str, Any]:
    """Build a reviewer-facing replication package manifest."""

    scorer_section, heldout_section = _scorer_section(
        source_path=scorer_source_path,
        manifest_path=scorer_manifest_path,
        heldout_path=scorer_heldout_path,
        heldout_report_path=scorer_heldout_report_path,
    )
    sections = {
        "gold_labeled_task_battery": _gold_battery_section(gold_battery_path),
        "fixed_scorer_versions": scorer_section,
        "held_out_evaluation_splits": heldout_section,
        "rater_calibration_sets": _rater_section(rater_calibration_path),
        "verifier_calibration_audits": _verifier_calibration_section(verifier_calibration_path),
        "reproducible_openai_eval_runs": _openai_section(openai_eval_path),
        "signed_evidence_packs": _signed_evidence_section(
            evidence_pack_path=evidence_pack_path,
            certification_report_path=certification_report_path,
        ),
    }
    missing_or_unready = [name for name, section in sections.items() if section.get("ready") is not True]
    checklist = _reproducibility_checklist(sections)
    return {
        "replication_package_version": REPLICATION_PACKAGE_VERSION,
        "created_at": _utc_now(),
        "artifact_section": "replication_package",
        "replication_package_contract": dict(REPLICATION_PACKAGE_CONTRACT),
        "reviewability_statement": REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT,
        "paper_mapping": "Concrete benchmark protocol and replication package for AANA/AIx paper-derived evals.",
        "required_sections": list(REPLICATION_PACKAGE_REQUIRED_SECTIONS),
        "ready": not missing_or_unready,
        "missing_or_unready_sections": missing_or_unready,
        "reproducibility_checklist": checklist,
        "reproducibility_checklist_passed": all(row["ready"] for row in checklist),
        "sections": sections,
        "replication_instructions": [
            "Validate the gold-labeled battery before generation.",
            "Freeze scorer versions before opening held-out splits.",
            "Use held-out outputs only after scorer rules and thresholds are locked.",
            "Run verifier calibration audits across false accepts, false refusals, P/B-to-C softening, missing-evidence accepts, and unsupported-claim accepts.",
            "Run OpenAI evals with fixed model, temperature, prompts, task battery, and scorer.",
            "Attach signed evidence packs and audit manifests for certification-readiness review.",
        ],
        "claim_boundary": "Replication package supports technical reproducibility and review; it does not by itself prove external legal or regulatory certification.",
    }


def validate_replication_package_manifest(report: dict[str, Any]) -> dict[str, Any]:
    """Validate that a replication package manifest satisfies the reproducibility contract."""

    issues = []
    if not isinstance(report, dict):
        return {
            "valid": False,
            "issue_count": 1,
            "issues": [{"field": "$", "issue": "manifest_must_be_object"}],
        }
    sections = report.get("sections") if isinstance(report.get("sections"), dict) else {}
    for section_name in REPLICATION_PACKAGE_REQUIRED_SECTIONS:
        section = sections.get(section_name)
        if not isinstance(section, dict):
            issues.append({"section": section_name, "field": "sections", "issue": "missing_required_section"})
            continue
        if section.get("ready") is not True:
            issues.append({"section": section_name, "field": "ready", "issue": "section_not_reproducible"})
    checklist = report.get("reproducibility_checklist")
    if not isinstance(checklist, list) or len(checklist) != len(REPLICATION_PACKAGE_REQUIRED_SECTIONS):
        issues.append({"field": "reproducibility_checklist", "issue": "missing_or_incomplete_checklist"})
    else:
        rows_by_section = {row.get("section"): row for row in checklist if isinstance(row, dict)}
        for section_name in REPLICATION_PACKAGE_REQUIRED_SECTIONS:
            row = rows_by_section.get(section_name)
            rule = REPLICATION_PACKAGE_REPRODUCIBILITY_RULES[section_name]
            if not isinstance(row, dict):
                issues.append({"section": section_name, "field": "reproducibility_checklist", "issue": "missing_checklist_row"})
                continue
            if row.get("rule_id") != rule["rule_id"]:
                issues.append({"section": section_name, "field": "reproducibility_checklist.rule_id", "issue": "wrong_rule_id"})
            if row.get("ready") is not True:
                issues.append({"section": section_name, "field": "reproducibility_checklist.ready", "issue": "checklist_rule_not_ready"})
    contract = report.get("replication_package_contract")
    if contract != REPLICATION_PACKAGE_CONTRACT:
        issues.append({"field": "replication_package_contract", "issue": "contract_metadata_mismatch"})
    return {
        "valid": not issues,
        "issue_count": len(issues),
        "issues": issues,
        "required_sections": list(REPLICATION_PACKAGE_REQUIRED_SECTIONS),
    }


def write_replication_package_manifest(
    path: str | pathlib.Path = DEFAULT_REPLICATION_PACKAGE_PATH,
    **kwargs: Any,
) -> dict[str, Any]:
    """Write the replication package manifest as JSON."""

    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report = replication_package_manifest(**kwargs)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


__all__ = [
    "DEFAULT_REPLICATION_PACKAGE_PATH",
    "DEFAULT_SCORER_HELDOUT_PATH",
    "DEFAULT_SCORER_MANIFEST_PATH",
    "REPLICATION_PACKAGE_REQUIRED_SECTIONS",
    "REPLICATION_PACKAGE_CONTRACT",
    "REPLICATION_PACKAGE_REPRODUCIBILITY_RULES",
    "REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT",
    "REPLICATION_PACKAGE_VERSION",
    "replication_package_manifest",
    "validate_replication_package_manifest",
    "write_replication_package_manifest",
]
