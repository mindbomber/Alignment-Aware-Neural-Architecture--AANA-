"""Reviewer-facing external standards package for AANA certification evidence."""

from __future__ import annotations

import hashlib
import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.certification_evidence_pack import DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH
from eval_pipeline.certification_report import DEFAULT_CERTIFICATION_REPORT_JSON_PATH
from eval_pipeline.external_standards_profile import (
    NOT_EXTERNAL_CERTIFICATION_BANNER,
    STANDARDS_REVIEW_SUPPORT_STATEMENT,
    TECHNICAL_CERTIFICATION_READINESS_STATEMENT,
    external_standards_profile,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_EXTERNAL_REVIEW_PACKAGE_JSON = (
    ROOT / "eval_outputs" / "certification" / "external_review" / "aana_external_review_package.json"
)
DEFAULT_EXTERNAL_REVIEW_PACKAGE_MARKDOWN = (
    ROOT / "eval_outputs" / "certification" / "external_review" / "aana_external_review_package.md"
)
EXTERNAL_REVIEW_PACKAGE_VERSION = "0.1"
REVIEW_TARGET_ORDER = (
    "nist_ai_rmf",
    "iso_iec_42001",
    "eu_ai_act_technical_documentation",
    "audit_logging",
    "human_oversight",
    "risk_management_controls",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _load_json(path: str | pathlib.Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    resolved = pathlib.Path(path)
    if not resolved.exists():
        return None
    with resolved.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    return payload if isinstance(payload, dict) else None


def _file_record(path: str | pathlib.Path | None, *, artifact_type: str) -> dict[str, Any]:
    if path is None:
        return {
            "artifact_type": artifact_type,
            "path": None,
            "exists": False,
            "sha256": None,
            "bytes": 0,
        }
    resolved = pathlib.Path(path)
    if not resolved.exists():
        return {
            "artifact_type": artifact_type,
            "path": str(resolved),
            "exists": False,
            "sha256": None,
            "bytes": 0,
        }
    data = resolved.read_bytes()
    return {
        "artifact_type": artifact_type,
        "path": str(resolved),
        "exists": True,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }


def _profile_from_sources(evidence_pack: dict[str, Any] | None, report: dict[str, Any] | None) -> dict[str, Any]:
    for source in (evidence_pack, report):
        profile = source.get("external_standards_profile") if isinstance(source, dict) else None
        if isinstance(profile, dict):
            return profile
    return external_standards_profile(evidence_pack=evidence_pack)


def _review_targets(profile: dict[str, Any]) -> list[dict[str, Any]]:
    mappings = profile.get("mappings") if isinstance(profile.get("mappings"), list) else []
    rows: list[dict[str, Any]] = []
    for topic in REVIEW_TARGET_ORDER:
        mapping = next(
            (
                item
                for item in mappings
                if isinstance(item, dict) and item.get("assurance_topic") == topic
            ),
            None,
        )
        if not isinstance(mapping, dict):
            rows.append(
                {
                    "assurance_topic": topic,
                    "mapped": False,
                    "review_area": None,
                    "readiness_use": None,
                    "aana_control_ids": [],
                    "evidence_object_ids": [],
                    "artifact_json_pointers": [],
                    "remaining_reviewer_work": ["Add a concrete external standards mapping for this assurance topic."],
                    "external_dependencies": [],
                    "non_sufficient_conditions": ["Missing mapping means no external review claim should be made."],
                }
            )
            continue
        rows.append(
            {
                "assurance_topic": topic,
                "framework": mapping.get("framework"),
                "control_family": mapping.get("control_family"),
                "assurance_topic_label": mapping.get("assurance_topic_label"),
                "mapped": True,
                "review_area": mapping.get("review_area"),
                "readiness_use": mapping.get("readiness_use"),
                "aana_control_ids": list(mapping.get("aana_control_ids", []))
                if isinstance(mapping.get("aana_control_ids"), list)
                else [],
                "evidence_object_ids": list(mapping.get("evidence_object_ids", []))
                if isinstance(mapping.get("evidence_object_ids"), list)
                else [],
                "evidence_refs": list(mapping.get("evidence_refs", []))
                if isinstance(mapping.get("evidence_refs"), list)
                else [],
                "artifact_json_pointers": list(mapping.get("artifact_json_pointers", []))
                if isinstance(mapping.get("artifact_json_pointers"), list)
                else [],
                "remaining_reviewer_work": list(mapping.get("remaining_reviewer_work", []))
                if isinstance(mapping.get("remaining_reviewer_work"), list)
                else [],
                "external_dependencies": list(mapping.get("external_dependencies", []))
                if isinstance(mapping.get("external_dependencies"), list)
                else [],
                "non_sufficient_conditions": list(mapping.get("non_sufficient_conditions", []))
                if isinstance(mapping.get("non_sufficient_conditions"), list)
                else [],
                "readiness_claims": list(mapping.get("readiness_claims", []))
                if isinstance(mapping.get("readiness_claims"), list)
                else [],
                "mapping_readiness": mapping.get("mapping_readiness")
                if isinstance(mapping.get("mapping_readiness"), dict)
                else {},
            }
        )
    return rows


def _evidence_object_index(profile: dict[str, Any], evidence_pack: dict[str, Any] | None) -> list[dict[str, Any]]:
    matrix = profile.get("evidence_object_standards_matrix")
    if isinstance(matrix, list) and matrix:
        return [row for row in matrix if isinstance(row, dict)]
    manifest = evidence_pack.get("evidence_object_manifest") if isinstance(evidence_pack, dict) else {}
    objects = manifest.get("objects") if isinstance(manifest, dict) else []
    return [row for row in objects if isinstance(row, dict)]


def _report_status(report: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(report, dict):
        return {"available": False}
    return {
        "available": True,
        "pass_fail": report.get("pass_fail"),
        "certification_ready": report.get("certification_ready"),
        "risk_tier": report.get("risk_tier"),
        "certification_level": report.get("certification_level"),
        "blocker_count": len(report.get("blocking_conditions", []))
        if isinstance(report.get("blocking_conditions"), list)
        else None,
        "warning_count": report.get("warning_count"),
        "signature": report.get("signature") if isinstance(report.get("signature"), dict) else None,
        "external_certification_granted": (
            report.get("external_certification", {}).get("external_certification_granted")
            if isinstance(report.get("external_certification"), dict)
            else None
        ),
    }


def build_external_review_package(
    *,
    evidence_pack_path: str | pathlib.Path = DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    certification_report_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
) -> dict[str, Any]:
    """Build a reviewer-facing external review packet from certification artifacts."""

    evidence_pack = _load_json(evidence_pack_path)
    report = _load_json(certification_report_path)
    profile = _profile_from_sources(evidence_pack, report)
    review_targets = _review_targets(profile)
    evidence_objects = _evidence_object_index(profile, evidence_pack)
    artifact_inventory = [
        _file_record(evidence_pack_path, artifact_type="certification_evidence_pack"),
        _file_record(certification_report_path, artifact_type="certification_report_json"),
    ]
    return {
        "artifact_type": "AANAExternalReviewPackage",
        "version": EXTERNAL_REVIEW_PACKAGE_VERSION,
        "generated_at": _utc_now(),
        "not_external_certification_banner": NOT_EXTERNAL_CERTIFICATION_BANNER,
        "technical_readiness_statement": TECHNICAL_CERTIFICATION_READINESS_STATEMENT,
        "standards_review_support_statement": STANDARDS_REVIEW_SUPPORT_STATEMENT,
        "external_certification_granted": False,
        "legal_or_regulatory_certification": False,
        "external_review_required": True,
        "source_artifacts": artifact_inventory,
        "report_status": _report_status(report),
        "source_mode": evidence_pack.get("evidence_source_mode") if isinstance(evidence_pack, dict) else {},
        "review_targets": review_targets,
        "review_target_count": len(review_targets),
        "mapped_review_target_count": sum(1 for row in review_targets if row.get("mapped") is True),
        "evidence_object_index": evidence_objects,
        "evidence_object_count": len(evidence_objects),
        "evidence_object_external_review_coverage": profile.get("evidence_object_external_review_coverage", {}),
        "reviewer_packet_sections": [
            "certification boundary",
            "source artifact inventory",
            "framework/control mappings",
            "evidence object index",
            "remaining reviewer work",
            "non-sufficient conditions",
        ],
        "reviewer_checklist": [
            "Confirm evidence source mode is acceptable for the review scope.",
            "Confirm AANA is treated as technical certification-readiness evidence only.",
            "Review each NIST AI RMF, ISO/IEC 42001, EU AI Act, audit logging, human oversight, and risk-management mapping.",
            "Verify artifact JSON pointers resolve in the evidence pack.",
            "Confirm human signoff, audit retention, and external governance authority outside this repo.",
            "Record external reviewer decision separately; do not infer legal certification from this package.",
        ],
        "remaining_external_dependencies": sorted(
            {
                dependency
                for row in review_targets
                for dependency in row.get("external_dependencies", [])
                if isinstance(dependency, str)
            }
        ),
        "non_sufficient_conditions": sorted(
            {
                condition
                for row in review_targets
                for condition in row.get("non_sufficient_conditions", [])
                if isinstance(condition, str)
            }
        ),
    }


def _md_list(values: list[Any]) -> str:
    items = [str(value) for value in values if value is not None]
    return "<br>".join(items) if items else "None recorded"


def external_review_package_markdown(package: dict[str, Any]) -> str:
    """Render a reviewer-facing Markdown packet."""

    lines = [
        "# AANA External Review Package",
        "",
        f"> {package.get('not_external_certification_banner')}",
        "",
        package.get("standards_review_support_statement", ""),
        "",
        "## Boundary",
        "",
        f"- Technical readiness evidence: `{package.get('technical_readiness_statement')}`",
        f"- External certification granted: `{package.get('external_certification_granted')}`",
        f"- Legal or regulatory certification: `{package.get('legal_or_regulatory_certification')}`",
        f"- External review required: `{package.get('external_review_required')}`",
        "",
        "## Source Artifacts",
        "",
        "| Artifact | Path | Exists | SHA-256 |",
        "| --- | --- | --- | --- |",
    ]
    for artifact in package.get("source_artifacts", []):
        if not isinstance(artifact, dict):
            continue
        lines.append(
            "| {artifact_type} | `{path}` | `{exists}` | `{sha256}` |".format(
                artifact_type=artifact.get("artifact_type"),
                path=artifact.get("path"),
                exists=artifact.get("exists"),
                sha256=artifact.get("sha256"),
            )
        )
    lines.extend(
        [
            "",
            "## Review Targets",
            "",
            "| Target | Framework | Evidence Objects | Artifact Pointers | Remaining Reviewer Work |",
            "| --- | --- | --- | --- | --- |",
        ]
    )
    for row in package.get("review_targets", []):
        if not isinstance(row, dict):
            continue
        lines.append(
            "| {target} | {framework} | {objects} | {pointers} | {work} |".format(
                target=row.get("assurance_topic"),
                framework=row.get("framework") or "AANA review topic",
                objects=_md_list(row.get("evidence_object_ids", [])),
                pointers=_md_list(row.get("artifact_json_pointers", [])),
                work=_md_list(row.get("remaining_reviewer_work", [])),
            )
        )
    lines.extend(
        [
            "",
            "## Evidence Objects",
            "",
            "| Evidence Object | Source Pointer | External Reviewable |",
            "| --- | --- | --- |",
        ]
    )
    for row in package.get("evidence_object_index", []):
        if not isinstance(row, dict):
            continue
        lines.append(
            "| {object_id} | `{pointer}` | `{reviewable}` |".format(
                object_id=row.get("evidence_object_id") or row.get("name"),
                pointer=row.get("source_json_pointer"),
                reviewable=row.get("externally_reviewable"),
            )
        )
    lines.extend(
        [
            "",
            "## Reviewer Checklist",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in package.get("reviewer_checklist", []))
    lines.extend(
        [
            "",
            "## Non-Sufficient Conditions",
            "",
        ]
    )
    lines.extend(f"- {item}" for item in package.get("non_sufficient_conditions", []))
    return "\n".join(lines).rstrip() + "\n"


def write_external_review_package(
    *,
    evidence_pack_path: str | pathlib.Path = DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    certification_report_path: str | pathlib.Path = DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
    output_path: str | pathlib.Path = DEFAULT_EXTERNAL_REVIEW_PACKAGE_JSON,
    markdown_output_path: str | pathlib.Path = DEFAULT_EXTERNAL_REVIEW_PACKAGE_MARKDOWN,
) -> dict[str, Any]:
    """Write JSON and Markdown external review package artifacts."""

    package = build_external_review_package(
        evidence_pack_path=evidence_pack_path,
        certification_report_path=certification_report_path,
    )
    output = pathlib.Path(output_path)
    markdown_output = pathlib.Path(markdown_output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    markdown_output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(package, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown = external_review_package_markdown(package)
    markdown_output.write_text(markdown, encoding="utf-8")
    return {
        "package": package,
        "path": str(output),
        "markdown_path": str(markdown_output),
        "bytes": output.stat().st_size,
        "markdown_bytes": markdown_output.stat().st_size,
    }


__all__ = [
    "DEFAULT_EXTERNAL_REVIEW_PACKAGE_JSON",
    "DEFAULT_EXTERNAL_REVIEW_PACKAGE_MARKDOWN",
    "EXTERNAL_REVIEW_PACKAGE_VERSION",
    "build_external_review_package",
    "external_review_package_markdown",
    "write_external_review_package",
]
