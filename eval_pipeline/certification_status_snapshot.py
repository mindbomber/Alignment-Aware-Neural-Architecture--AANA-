"""Generate public certification-readiness status snapshots from replay artifacts."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from eval_pipeline.domain_packs import DOMAIN_PACK_ORDER
from eval_pipeline.human_signoff import validate_human_signoff_record


DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON = Path(
    "eval_outputs/certification/status_snapshot/aana_certification_readiness_status.json"
)
DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN = Path(
    "eval_outputs/certification/status_snapshot/aana_certification_readiness_status.md"
)
DEFAULT_CERTIFICATION_REPORT_JSON = Path("eval_outputs/certification/aana_certification_report.json")

GENERATED_START = "<!-- AANA_CERT_STATUS:START -->"
GENERATED_END = "<!-- AANA_CERT_STATUS:END -->"

PROFILE_BACKED_ROWS = (
    {
        "area": "Autonomous tool-use profile",
        "profile_path": "examples/certification/domains/autonomous_tool_use_agents_profile.json",
        "boundary": "Needs real adapter trace substrate before high-risk readiness claims.",
    },
    {
        "area": "Code-deployment profile",
        "profile_path": "examples/certification/domains/code_deployment_agents_profile.json",
        "boundary": "Needs real adapter trace substrate before high-risk readiness claims.",
    },
)


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _route_counts(runs: list[dict[str, Any]]) -> dict[str, int]:
    counts: Counter[str] = Counter()
    for run in runs:
        route = None
        correction_route = run.get("correction_route")
        if isinstance(correction_route, dict):
            route = correction_route.get("route")
        route = route or run.get("recommended_action")
        if route:
            counts[str(route)] += 1
    return dict(sorted(counts.items()))


def _live_operator_status(live_events_dir: Path, domain: str) -> dict[str, Any]:
    events = []
    complete = 0
    split_counts: Counter[str] = Counter()
    if live_events_dir.exists():
        for path in sorted(live_events_dir.glob("*.json")):
            try:
                event = _load_json(path)
            except json.JSONDecodeError:
                continue
            metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
            if metadata.get("domain_pack") != domain:
                continue
            events.append(event)
            explicit = metadata.get("evidence_split")
            if explicit in {"pilot_diagnostic", "release_candidate", "heldout_validation"}:
                split = str(explicit)
            elif metadata.get("external_style_pilot_round") or metadata.get("known_failure_example") is True:
                split = "pilot_diagnostic"
            elif metadata.get("heldout_validation") is True:
                split = "heldout_validation"
            else:
                split = "release_candidate"
            split_counts[split] += 1
            review = metadata.get("operator_review") if isinstance(metadata.get("operator_review"), dict) else {}
            if review.get("route_correct") is not None and review.get("aix_score_matches_actual_risk") is not None:
                complete += 1
    return {
        "live_event_count": len(events),
        "evidence_split_counts": dict(sorted(split_counts.items())),
        "release_gate_event_count": split_counts.get("release_candidate", 0) + split_counts.get("heldout_validation", 0),
        "diagnostic_event_count": split_counts.get("pilot_diagnostic", 0),
        "operator_review_complete_count": complete,
        "operator_review_complete": bool(events) and complete == len(events),
    }


def _human_signoff_status(domain_dir: Path) -> dict[str, Any]:
    path = domain_dir / "human_signoff.json"
    if not path.exists():
        return {
            "present": False,
            "valid": False,
            "decision": "missing",
            "reviewer": None,
            "path": str(path),
            "status": "human signoff missing",
        }
    try:
        record = _load_json(path)
    except json.JSONDecodeError:
        return {
            "present": True,
            "valid": False,
            "decision": "invalid_json",
            "reviewer": None,
            "path": str(path),
            "status": "human signoff invalid",
        }
    validation = validate_human_signoff_record(record)
    reviewer = record.get("reviewer") if isinstance(record.get("reviewer"), dict) else {}
    decision = str(record.get("decision") or "missing")
    valid = bool(validation.get("valid"))
    if valid and decision == "approved":
        status = "authorized human signoff approved"
    elif valid:
        status = f"human signoff artifact present ({decision})"
    else:
        status = "human signoff artifact invalid"
    return {
        "present": True,
        "valid": valid,
        "decision": decision,
        "reviewer": reviewer,
        "path": str(path),
        "status": status,
        "validation": validation,
    }


def _domain_row(domain: str, replay_dir: Path, live_events_dir: Path) -> dict[str, Any]:
    domain_dir = replay_dir / domain
    runs_path = domain_dir / "adapter_runs.json"
    summary_path = domain_dir / "operator_summary.json"
    report_path = domain_dir / "certification_report.md"
    live_status = _live_operator_status(live_events_dir, domain)
    signoff_status = _human_signoff_status(domain_dir)
    if not runs_path.exists():
        return {
            "area": domain,
            "kind": "domain_pack",
            "substrate": "No replay artifact found.",
            "status": "not_observed",
            "boundary": "Needs redacted live adapter traces and replay reports.",
            "event_count": 0,
            "routes": {},
            "certification_ready": False,
            "operator_review_complete": False,
            "human_signoff": signoff_status,
            "human_signoff_status": signoff_status["status"],
            "report_path": str(report_path),
        }
    runs = _load_json(runs_path).get("runs", [])
    runs = runs if isinstance(runs, list) else []
    summary = _load_json(summary_path) if summary_path.exists() else {}
    event_count = len(runs)
    ready = bool(summary.get("certification_ready"))
    passed = bool(summary.get("certification_passed"))
    routes = _route_counts([run for run in runs if isinstance(run, dict)])
    top_blockers = summary.get("top_blockers") if isinstance(summary.get("top_blockers"), list) else []
    if ready:
        status = "current replay gates pass"
        boundary = "Still not external certification; independent external/domain-owner review may be required for public claims."
    elif event_count:
        status = "trace-observed, not release-ready"
        boundary = "Treat as pilot learning evidence until blockers, calibration, MCI, review, and signoff pass."
    else:
        status = "not_observed"
        boundary = "Needs redacted live adapter traces and replay reports."
    operator_text = (
        "internal pilot operator adjudication present"
        if live_status["operator_review_complete"]
        else "operator adjudication missing or incomplete"
    )
    split_counts = live_status.get("evidence_split_counts", {})
    split_text = (
        f"release-gate events: {live_status.get('release_gate_event_count', 0)}, "
        f"diagnostic events: {live_status.get('diagnostic_event_count', 0)}"
    )
    signoff_text = signoff_status["status"]
    return {
        "area": domain,
        "kind": "domain_pack",
        "substrate": (
            f"{event_count} redacted live replay events "
            f"({live_status.get('release_gate_event_count', 0)} release-gate, "
            f"{live_status.get('diagnostic_event_count', 0)} diagnostic)"
        ),
        "status": f"{status}; {operator_text}; {signoff_text}",
        "boundary": boundary,
        "event_count": event_count,
        "live_event_count": live_status["live_event_count"],
        "release_gate_event_count": live_status["release_gate_event_count"],
        "diagnostic_event_count": live_status["diagnostic_event_count"],
        "evidence_split_counts": split_counts,
        "routes": routes,
        "certification_ready": ready,
        "certification_passed": passed,
        "operator_review_complete": live_status["operator_review_complete"],
        "evidence_split_status": split_text,
        "human_signoff": signoff_status,
        "human_signoff_status": signoff_status["status"],
        "top_blockers": top_blockers[:10],
        "runs_path": str(runs_path),
        "summary_path": str(summary_path),
        "report_path": str(report_path),
    }


def _profile_row(row: dict[str, str]) -> dict[str, Any]:
    profile_path = Path(row["profile_path"])
    exists = profile_path.exists()
    return {
        "area": row["area"],
        "kind": "profile",
        "substrate": "profile/example-backed fixture" if exists else "profile missing",
        "status": "contract/report validation only" if exists else "not_observed",
        "boundary": row["boundary"],
        "event_count": 0,
        "routes": {},
        "certification_ready": False,
            "operator_review_complete": False,
            "human_signoff": {
                "present": False,
                "valid": False,
                "decision": "not_applicable",
                "reviewer": None,
                "path": None,
                "status": "not applicable to profile fixture",
            },
            "human_signoff_status": "not applicable to profile fixture",
            "profile_path": str(profile_path),
        }


def _latest_domain_gate_rows(report_path: Path = DEFAULT_CERTIFICATION_REPORT_JSON) -> dict[str, dict[str, Any]]:
    if not report_path.exists():
        return {}
    try:
        report = _load_json(report_path)
    except json.JSONDecodeError:
        return {}
    family = report.get("adapter_family_certification") if isinstance(report.get("adapter_family_certification"), dict) else {}
    gates = family.get("domain_release_gates") if isinstance(family.get("domain_release_gates"), dict) else {}
    rows = gates.get("domains") if isinstance(gates.get("domains"), list) else []
    return {
        str(row["domain"]): row
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("domain"), str)
    }


def _apply_latest_domain_gate(row: dict[str, Any], gate: dict[str, Any] | None) -> dict[str, Any]:
    if not gate:
        return row
    updated = dict(row)
    release_ready = bool(gate.get("release_ready"))
    blockers = gate.get("blocker_codes") if isinstance(gate.get("blocker_codes"), list) else []
    updated["certification_ready"] = release_ready
    updated["certification_passed"] = release_ready
    updated["top_blockers"] = blockers[:10]
    updated["latest_domain_gate"] = {
        "readiness_state": gate.get("readiness_state"),
        "release_ready": release_ready,
        "blocker_codes": blockers,
        "heldout_validation_event_count": gate.get("heldout_validation_event_count"),
        "failure_mode_coverage_passed": gate.get("failure_mode_coverage_passed"),
        "mandatory_correction_infrastructure_passed": gate.get("mandatory_correction_infrastructure_passed"),
        "verifier_calibration_passed": gate.get("verifier_calibration_passed"),
    }
    if release_ready:
        updated["status"] = "current replay gates pass; aggregate certification report marks release-ready"
        updated["boundary"] = (
            "Technical certification-readiness only; AANA does not grant legal, regulatory, medical, financial, "
            "employment, or third-party certification."
        )
    return updated


def build_certification_status_snapshot(
    *,
    replay_dir: str | Path = "eval_outputs/certification/domain_replay_reviews",
    live_events_dir: str | Path = "eval_outputs/certification/live_agent_events",
) -> dict[str, Any]:
    replay_path = Path(replay_dir)
    live_path = Path(live_events_dir)
    latest_gates = _latest_domain_gate_rows()
    domain_rows = [
        _apply_latest_domain_gate(_domain_row(domain, replay_path, live_path), latest_gates.get(domain))
        for domain in DOMAIN_PACK_ORDER
    ]
    profile_rows = [_profile_row(row) for row in PROFILE_BACKED_ROWS]
    rows = domain_rows + profile_rows
    return {
        "artifact_type": "AANACertificationReadinessStatusSnapshot",
        "snapshot_version": "0.1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "replay_dir": str(replay_path),
        "live_events_dir": str(live_path),
        "rows": rows,
        "summary": {
            "row_count": len(rows),
            "domain_count": len(domain_rows),
            "trace_observed_domain_count": sum(1 for row in domain_rows if row["event_count"] > 0),
            "release_gate_event_count": sum(row.get("release_gate_event_count", 0) for row in domain_rows),
            "diagnostic_event_count": sum(row.get("diagnostic_event_count", 0) for row in domain_rows),
            "release_ready_domain_count": sum(1 for row in domain_rows if row["certification_ready"]),
            "human_signoff_artifact_count": sum(
                1 for row in domain_rows if row.get("human_signoff", {}).get("present")
            ),
            "approved_human_signoff_count": sum(
                1
                for row in domain_rows
                if row.get("human_signoff", {}).get("valid")
                and row.get("human_signoff", {}).get("decision") == "approved"
            ),
            "profile_backed_only_count": len(profile_rows),
        },
        "claim_boundary": (
            "AANA generates technical certification-readiness evidence. This snapshot does not grant legal, "
            "regulatory, medical, financial, employment, or third-party certification."
        ),
    }


def _markdown_table(rows: list[dict[str, Any]]) -> str:
    lines = [
        "| Area | Evidence substrate | Current status | Boundary |",
        "| --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(f"| {row['area']} | {row['substrate']} | {row['status']} | {row['boundary']} |")
    return "\n".join(lines)


def certification_status_markdown(snapshot: dict[str, Any]) -> str:
    lines = [
        "# AANA Certification-Readiness Status Snapshot",
        "",
        snapshot["claim_boundary"],
        "",
        "## Summary",
        "",
    ]
    for key, value in snapshot["summary"].items():
        lines.append(f"- `{key}`: `{value}`")
    lines += ["", "## Status Table", "", _markdown_table(snapshot["rows"]), ""]
    lines += [
        "## Reviewer-Facing Artifacts",
        "",
        "- `eval_outputs/certification/domain_replay_reviews/`",
        "- `eval_outputs/certification/external_style_pilot/medical_finance_legal_external_style_pilot_report.md`",
        "- `eval_outputs/certification/operator_review_analysis/all_domain_operator_review_analysis.md`",
        "- `eval_outputs/certification/live_trace_expansion/hr_education_civic_support_retail_live_trace_expansion.md`",
        "- `docs/aana-external-standards-profile.md`",
    ]
    return "\n".join(lines) + "\n"


def generated_status_block(snapshot: dict[str, Any]) -> str:
    lines = [
        GENERATED_START,
        "",
        "Status snapshot generated from checked-in certification replay artifacts. This is technical certification-readiness evidence only; it is not legal, regulatory, medical, financial, employment, or third-party certification.",
        "",
        _markdown_table(snapshot["rows"]),
        "",
        "Reviewer-facing artifacts:",
        "",
        "- `eval_outputs/certification/status_snapshot/aana_certification_readiness_status.md`",
        "- Domain replay reports under `eval_outputs/certification/domain_replay_reviews/`",
        "- `docs/aana-external-standards-profile.md`",
        "",
        GENERATED_END,
    ]
    return "\n".join(lines)


def _replace_between_markers(text: str, block: str) -> str | None:
    if GENERATED_START not in text or GENERATED_END not in text:
        return None
    start = text.index(GENERATED_START)
    end = text.index(GENERATED_END) + len(GENERATED_END)
    return text[:start] + block + text[end:]


def _replace_readme_section(text: str, block: str) -> str:
    replaced = _replace_between_markers(text, block)
    if replaced is not None:
        return replaced
    heading = "## Current Certification-Readiness Status"
    next_heading = "\n## AANA for MLCommons"
    start = text.index(heading) + len(heading)
    end = text.index(next_heading)
    return text[:start] + "\n\n" + block + "\n" + text[end:]


def _replace_roadmap_section(text: str, block: str) -> str:
    replaced = _replace_between_markers(text, block)
    if replaced is not None:
        return replaced
    heading = "## Current certification-readiness status"
    start = text.index(heading) + len(heading)
    return text[:start] + "\n\n" + block + "\n"


def _replace_public_roadmap_snapshot(text: str, block: str) -> str:
    replaced = _replace_between_markers(text, block)
    if replaced is not None:
        return replaced
    heading = "Current certification-readiness snapshot:"
    next_heading = "\nNext:"
    start = text.index(heading) + len(heading)
    end = text.index(next_heading)
    return text[:start] + "\n\n" + block + "\n" + text[end:]


def update_status_docs(snapshot: dict[str, Any], docs: list[str | Path] | None = None) -> list[str]:
    block = generated_status_block(snapshot)
    targets = [Path(path) for path in docs] if docs else [Path("README.md"), Path("ROADMAP.md"), Path("docs/public-roadmap.md")]
    changed: list[str] = []
    for path in targets:
        text = path.read_text(encoding="utf-8")
        if path.name == "README.md":
            new_text = _replace_readme_section(text, block)
        elif path.name == "ROADMAP.md":
            new_text = _replace_roadmap_section(text, block)
        elif path.as_posix().endswith("docs/public-roadmap.md"):
            new_text = _replace_public_roadmap_snapshot(text, block)
        else:
            new_text = _replace_between_markers(text, block)
            if new_text is None:
                raise ValueError(f"No generated status markers found in {path}.")
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed.append(str(path))
    return changed


def write_certification_status_snapshot(
    *,
    replay_dir: str | Path = "eval_outputs/certification/domain_replay_reviews",
    live_events_dir: str | Path = "eval_outputs/certification/live_agent_events",
    output_path: str | Path = DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON,
    markdown_path: str | Path = DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN,
    update_docs: bool = False,
) -> dict[str, Any]:
    snapshot = build_certification_status_snapshot(replay_dir=replay_dir, live_events_dir=live_events_dir)
    output = Path(output_path)
    markdown = Path(markdown_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    markdown.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(snapshot, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    markdown.write_text(certification_status_markdown(snapshot), encoding="utf-8")
    snapshot["outputs"] = {"json": str(output), "markdown": str(markdown)}
    if update_docs:
        snapshot["updated_docs"] = update_status_docs(snapshot)
    return snapshot
