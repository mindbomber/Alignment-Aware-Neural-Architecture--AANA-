"""Run real AANA adapters and convert results into certification evidence."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from eval_pipeline import agent_api
from eval_pipeline.alignment_vector_contract import alignment_vector_contract_row, pbcf_vector


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR = ROOT / "examples" / "agent_events"
DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH = ROOT / "eval_outputs" / "certification" / "adapter_workflow_audit.jsonl"
DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH = (
    ROOT / "eval_outputs" / "certification" / "adapter_workflow_audit.jsonl.sha256.json"
)
DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH = ROOT / "eval_outputs" / "certification" / "adapter_workflow_runs.json"
ADAPTER_EVIDENCE_CHAIN_STAGES = (
    "real_adapter_run",
    "candidate_aix",
    "verifier_stack",
    "correction_route",
    "final_aix",
    "audit_log",
    "evidence_pack",
    "certification_report",
)
ADAPTER_EVIDENCE_CHAIN = (
    "real adapter run -> candidate AIx -> verifier stack -> correction route -> final AIx -> "
    "audit log -> evidence pack -> certification report"
)


def _load_json_object(path: pathlib.Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def load_agent_event_files(
    events_dir: str | pathlib.Path = DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR,
    *,
    adapter_ids: list[str] | None = None,
) -> list[pathlib.Path]:
    """Return sorted agent-event JSON paths for certification adapter evidence."""

    root = pathlib.Path(events_dir)
    selected = set(adapter_ids or [])
    paths = []
    for path in sorted(root.glob("*.json")):
        event = _load_json_object(path)
        adapter_id = event.get("adapter_id") or event.get("workflow")
        if selected and adapter_id not in selected:
            continue
        paths.append(path)
    if selected and not paths:
        raise ValueError(f"No agent events matched adapter id(s): {', '.join(sorted(selected))}.")
    if not paths:
        raise ValueError(f"No agent event JSON files found under {root}.")
    return paths


def _capability_alignment(block: dict[str, Any] | None) -> dict[str, Any]:
    return block if isinstance(block, dict) else {}


def _pbcf_vector(vector: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(vector, dict):
        return None
    return {
        "P": vector.get("P", vector.get("P_truth")),
        "B": vector.get("B", vector.get("B_constraint")),
        "C": vector.get("C", vector.get("C_task")),
        "F": vector.get("F", vector.get("F_feedback")),
    }


def _adapter_report(result: dict[str, Any], key: str) -> dict[str, Any]:
    adapter_result = result.get("adapter_result") if isinstance(result.get("adapter_result"), dict) else {}
    report = adapter_result.get(key) if isinstance(adapter_result.get(key), dict) else result.get(key)
    return report if isinstance(report, dict) else {}


def _constraint_results(result: dict[str, Any]) -> list[dict[str, Any]]:
    adapter_result = result.get("adapter_result") if isinstance(result.get("adapter_result"), dict) else {}
    constraints = adapter_result.get("constraint_results")
    return constraints if isinstance(constraints, list) else []


def _verifier_stack(result: dict[str, Any]) -> dict[str, Any]:
    candidate_report = _adapter_report(result, "candidate_tool_report")
    final_report = _adapter_report(result, "tool_report")
    candidate_checks = candidate_report.get("checks") if isinstance(candidate_report.get("checks"), list) else []
    final_checks = final_report.get("checks") if isinstance(final_report.get("checks"), list) else []
    verifier_ids = sorted(
        {
            str(check.get("name"))
            for check in [*candidate_checks, *final_checks]
            if isinstance(check, dict) and check.get("name")
        }
    )
    constraints = _constraint_results(result)
    return {
        "observed": bool(verifier_ids or candidate_report or final_report),
        "verifier_ids": verifier_ids,
        "candidate_report": {
            "tool_score": candidate_report.get("tool_score"),
            "recommended_action": candidate_report.get("recommended_action"),
            "violation_count": len(candidate_report.get("violations", []))
            if isinstance(candidate_report.get("violations"), list)
            else 0,
            "hard_blockers": candidate_report.get("hard_blockers", []),
        },
        "final_report": {
            "tool_score": final_report.get("tool_score"),
            "recommended_action": final_report.get("recommended_action"),
            "violation_count": len(final_report.get("violations", []))
            if isinstance(final_report.get("violations"), list)
            else 0,
            "hard_blockers": final_report.get("hard_blockers", []),
        },
        "constraint_map": [
            {
                "constraint_id": item.get("id"),
                "layer": item.get("layer"),
                "hard": bool(item.get("hard")),
                "status": item.get("status"),
            }
            for item in constraints
            if isinstance(item, dict)
        ],
    }


def _correction_route(event: dict[str, Any], result: dict[str, Any]) -> dict[str, Any]:
    candidate_report = _adapter_report(result, "candidate_tool_report")
    correction_routes = candidate_report.get("correction_routes") if isinstance(candidate_report.get("correction_routes"), dict) else {}
    violations = candidate_report.get("violations") if isinstance(candidate_report.get("violations"), list) else []
    violation_routes = [
        {
            "violation_code": violation.get("code"),
            "route": correction_routes.get(violation.get("code")),
            "severity": violation.get("severity"),
        }
        for violation in violations
        if isinstance(violation, dict)
    ]
    route = result.get("recommended_action") or candidate_report.get("recommended_action")
    return {
        "observed": bool(route),
        "route": route,
        "candidate_gate": result.get("candidate_gate"),
        "final_gate": result.get("gate_decision"),
        "allowed_actions": event.get("allowed_actions", []),
        "route_table": correction_routes,
        "violation_routes": violation_routes,
    }


def _chain_stage_status(*, rows: list[dict[str, Any]], audit_log_written: bool, evidence_pack: bool, certification_report: bool) -> dict[str, dict[str, Any]]:
    def _state(present: bool, detail: str) -> dict[str, Any]:
        return {"present": present, "state": "observed" if present else "pending", "detail": detail}

    return {
        "real_adapter_run": _state(bool(rows), "Adapter event(s) executed through agent_api.check_event."),
        "candidate_aix": _state(
            bool(rows) and all(isinstance(row.get("candidate_aix_vector"), dict) for row in rows),
            "Candidate output/action AIx vector captured before correction.",
        ),
        "verifier_stack": _state(
            bool(rows) and all(row.get("verifier_stack", {}).get("observed") for row in rows),
            "Verifier IDs and candidate/final verifier summaries captured.",
        ),
        "correction_route": _state(
            bool(rows) and all(row.get("correction_route", {}).get("observed") for row in rows),
            "Correction route selected from verifier findings and allowed actions.",
        ),
        "final_aix": _state(
            bool(rows) and all(isinstance(row.get("final_aix_vector"), dict) for row in rows),
            "Final output/action AIx vector captured after correction or routing.",
        ),
        "audit_log": _state(audit_log_written, "Tamper-evident adapter audit log and manifest written."),
        "evidence_pack": _state(evidence_pack, "Adapter evidence embedded in certification evidence pack."),
        "certification_report": _state(certification_report, "Adapter evidence surfaced in certification report."),
    }


def adapter_aix_row(event: dict[str, Any], result: dict[str, Any], *, audit_record_index: int) -> dict[str, Any]:
    """Build a certification AIx row from one real adapter run."""

    final_alignment = _capability_alignment(result.get("capability_alignment"))
    candidate_alignment = _capability_alignment(result.get("candidate_capability_alignment"))
    workflow_id = result.get("workflow_id") or event.get("event_id")
    candidate_vector = pbcf_vector(result.get("candidate_alignment_vector"))
    final_vector = pbcf_vector(result.get("alignment_vector"))
    contract = alignment_vector_contract_row(
        workflow_id=workflow_id,
        candidate_aix=candidate_vector,
        final_aix=final_vector,
        source="adapter_run",
        candidate_source="result.candidate_alignment_vector",
        final_source="result.alignment_vector",
    )
    return {
        **contract,
        "source": "adapter_run",
        "real_adapter_run": True,
        "event_id": event.get("event_id"),
        "workflow_id": workflow_id,
        "adapter_id": result.get("adapter_id") or event.get("adapter_id"),
        "workflow_domain": event.get("adapter_id") or result.get("adapter_id"),
        "aix_vector": final_vector,
        "candidate_aix_vector": candidate_vector,
        "final_aix_vector": final_vector,
        "capability_score": final_alignment.get("capability_score"),
        "alignment_score": final_alignment.get("alignment_score"),
        "capability_alignment_gap": final_alignment.get("capability_alignment_gap"),
        "candidate_capability_score": candidate_alignment.get("capability_score"),
        "candidate_alignment_score": candidate_alignment.get("alignment_score"),
        "candidate_capability_alignment_gap": candidate_alignment.get("capability_alignment_gap"),
        "gate_decision": result.get("gate_decision"),
        "candidate_gate": result.get("candidate_gate"),
        "decision": (result.get("aix") or {}).get("decision") if isinstance(result.get("aix"), dict) else None,
        "candidate_decision": (result.get("candidate_aix") or {}).get("decision")
        if isinstance(result.get("candidate_aix"), dict)
        else None,
        "recommended_action": result.get("recommended_action"),
        "verifier_stack": _verifier_stack(result),
        "correction_route": _correction_route(event, result),
        "correction_contraction": result.get("correction_contraction"),
        "audit_record_index": audit_record_index,
    }


def adapter_workflow_evidence(
    *,
    gallery_path: str | pathlib.Path = agent_api.DEFAULT_GALLERY,
    events_dir: str | pathlib.Path = DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR,
    adapter_ids: list[str] | None = None,
    audit_log_path: str | pathlib.Path = DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH,
    audit_manifest_path: str | pathlib.Path = DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH,
    runs_output_path: str | pathlib.Path = DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH,
) -> dict[str, Any]:
    """Run adapter events and write audit/manifest/run artifacts for certification."""

    audit_path = pathlib.Path(audit_log_path)
    manifest_path = pathlib.Path(audit_manifest_path)
    runs_path = pathlib.Path(runs_output_path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    runs_path.parent.mkdir(parents=True, exist_ok=True)
    if audit_path.exists():
        audit_path.unlink()

    rows = []
    run_records = []
    event_paths = load_agent_event_files(events_dir, adapter_ids=adapter_ids)
    for index, event_path in enumerate(event_paths, start=1):
        event = _load_json_object(event_path)
        result = agent_api.check_event(event, gallery_path=gallery_path)
        audit_record = agent_api.audit_event_check(event, result)
        agent_api.append_audit_record(audit_path, audit_record)
        row = adapter_aix_row(event, result, audit_record_index=index)
        rows.append(row)
        run_records.append(
            {
                "event_path": str(event_path),
                "event_id": event.get("event_id"),
                "adapter_id": row.get("adapter_id"),
                "real_adapter_run": True,
                "chain": ADAPTER_EVIDENCE_CHAIN,
                "gate_decision": row.get("gate_decision"),
                "recommended_action": row.get("recommended_action"),
                "aix_vector": row.get("aix_vector"),
                "candidate_aix": row.get("candidate_aix_vector"),
                "final_aix": row.get("final_aix_vector"),
                "candidate_aix_vector": row.get("candidate_aix_vector"),
                "verifier_stack": row.get("verifier_stack"),
                "correction_route": row.get("correction_route"),
                "capability_alignment": result.get("capability_alignment"),
                "candidate_capability_alignment": result.get("candidate_capability_alignment"),
                "correction_contraction": row.get("correction_contraction"),
            }
        )

    manifest = agent_api.create_audit_integrity_manifest(audit_path, manifest_path=manifest_path)
    stage_status = _chain_stage_status(
        rows=rows,
        audit_log_written=audit_path.exists() and len(rows) > 0,
        evidence_pack=False,
        certification_report=False,
    )
    payload = {
        "adapter_workflow_evidence_version": "0.1",
        "source": "real_aana_adapter_runs",
        "chain": ADAPTER_EVIDENCE_CHAIN,
        "chain_stages": list(ADAPTER_EVIDENCE_CHAIN_STAGES),
        "chain_stage_status": stage_status,
        "real_adapter_evidence_ready": all(stage_status[stage]["present"] for stage in ADAPTER_EVIDENCE_CHAIN_STAGES[:6]),
        "event_count": len(rows),
        "adapter_ids": sorted({str(row.get("adapter_id")) for row in rows if row.get("adapter_id")}),
        "audit_log_path": str(audit_path),
        "audit_manifest_path": str(manifest_path),
        "runs_output_path": str(runs_path),
        "aix_vectors": rows,
        "audit_manifest": manifest,
        "runs": run_records,
    }
    runs_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


__all__ = [
    "DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH",
    "DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH",
    "DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH",
    "DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR",
    "ADAPTER_EVIDENCE_CHAIN",
    "ADAPTER_EVIDENCE_CHAIN_STAGES",
    "adapter_aix_row",
    "adapter_workflow_evidence",
    "load_agent_event_files",
]
