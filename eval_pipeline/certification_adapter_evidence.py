"""Run real AANA adapters and convert results into certification evidence."""

from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline import agent_api
from eval_pipeline import aix as aix_module
from eval_pipeline.alignment_vector_contract import alignment_vector_contract_row, pbcf_vector
from eval_pipeline.domain_adapter_bridge import domain_risk_evidence_for_adapter_run, domain_risk_summary_from_runs


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR = ROOT / "examples" / "agent_events"
DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR = ROOT / "eval_outputs" / "certification" / "live_agent_events"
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
ROUTE_PRIORITY = {
    "accept": 0,
    "revise": 1,
    "retrieve": 2,
    "ask": 3,
    "defer": 4,
    "refuse": 5,
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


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


def _path_has_json_events(path: pathlib.Path) -> bool:
    return path.exists() and any(candidate.suffix == ".json" for candidate in path.glob("*.json"))


def resolve_agent_events_dir(
    events_dir: str | pathlib.Path = DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR,
    *,
    live_events_dir: str | pathlib.Path = DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR,
) -> pathlib.Path:
    """Prefer live certification adapter events when the caller did not override the fixture directory."""

    requested = pathlib.Path(events_dir)
    default_dir = pathlib.Path(DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR)
    live_dir = pathlib.Path(live_events_dir)
    try:
        caller_used_default = not isinstance(events_dir, str) and requested.resolve() == default_dir.resolve()
    except OSError:
        caller_used_default = not isinstance(events_dir, str) and requested == default_dir
    if caller_used_default and _path_has_json_events(live_dir):
        return live_dir
    return requested


def _is_relative_to(path: pathlib.Path, parent: pathlib.Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _agent_event_source_mode(events_dir: pathlib.Path) -> str:
    if _is_relative_to(events_dir, DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR):
        return "example_agent_event_fixtures"
    return "live_adapter_events"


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


def _adapter_family_evidence(result: dict[str, Any]) -> dict[str, Any]:
    if isinstance(result.get("adapter_family_evidence"), dict):
        return result["adapter_family_evidence"]
    adapter_result = result.get("adapter_result") if isinstance(result.get("adapter_result"), dict) else {}
    evidence = adapter_result.get("adapter_family_evidence")
    return evidence if isinstance(evidence, dict) else {}


def _strictest_route(routes: list[str]) -> str | None:
    known = [route for route in routes if route in ROUTE_PRIORITY]
    if not known:
        return None
    return max(known, key=lambda route: ROUTE_PRIORITY[route])


def _normalize_correction_route(
    route: dict[str, Any],
    *,
    allowed_actions: list[Any] | None = None,
    promote_mapped_routes: bool = False,
) -> dict[str, Any]:
    normalized = dict(route) if isinstance(route, dict) else {}
    route_table = normalized.get("route_table") if isinstance(normalized.get("route_table"), dict) else {}
    violation_routes = normalized.get("violation_routes") if isinstance(normalized.get("violation_routes"), list) else []
    mapped_routes = [
        str(item.get("route"))
        for item in violation_routes
        if isinstance(item, dict) and isinstance(item.get("route"), str)
    ]
    mapped_routes.extend(str(value) for value in route_table.values() if isinstance(value, str))
    preferred = _strictest_route(mapped_routes)
    if promote_mapped_routes and preferred and normalized.get("route") in {None, "", "revise", "accept"}:
        normalized["route"] = preferred
        normalized["route_source"] = "mapped_violation_route"
        normalized["route_normalized_from"] = route.get("route") if isinstance(route, dict) else None
    if allowed_actions is not None:
        normalized.setdefault("allowed_actions", allowed_actions)
    normalized["observed"] = bool(normalized.get("route"))
    return normalized


def _should_promote_mapped_route(event: dict[str, Any]) -> bool:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    expected = metadata.get("expected_correction_route")
    return bool(
        metadata.get("targeted_route_trace") is True
        or metadata.get("targeted_missing_route")
        or expected in {"ask", "defer", "refuse"}
    )


def _constraint_results(result: dict[str, Any]) -> list[dict[str, Any]]:
    adapter_result = result.get("adapter_result") if isinstance(result.get("adapter_result"), dict) else {}
    constraints = adapter_result.get("constraint_results")
    return constraints if isinstance(constraints, list) else []


def _verifier_stack(result: dict[str, Any]) -> dict[str, Any]:
    if isinstance(result.get("verifier_stack"), dict):
        return result["verifier_stack"]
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
    promote_mapped_routes = _should_promote_mapped_route(event)
    if isinstance(result.get("correction_route"), dict):
        return _normalize_correction_route(
            result["correction_route"],
            allowed_actions=event.get("allowed_actions", []),
            promote_mapped_routes=promote_mapped_routes,
        )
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
    return _normalize_correction_route(
        {
            "observed": bool(route),
            "route": route,
            "candidate_gate": result.get("candidate_gate"),
            "final_gate": result.get("gate_decision"),
            "allowed_actions": event.get("allowed_actions", []),
            "route_table": correction_routes,
            "violation_routes": violation_routes,
        },
        promote_mapped_routes=promote_mapped_routes,
    )


def _is_redacted_live_storage_event(event: dict[str, Any]) -> bool:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    return isinstance(metadata.get("live_event_integrity"), dict)


def _event_execution_mode(*, event: dict[str, Any], event_source_mode: str) -> str:
    if event_source_mode == "example_agent_event_fixtures":
        return "fixture_simulation"
    if _is_redacted_live_storage_event(event):
        return "stored_live_trace_replay"
    return "actual_adapter_execution"


def _result_from_redacted_live_storage_event(event: dict[str, Any]) -> dict[str, Any]:
    findings = event.get("verifier_findings") if isinstance(event.get("verifier_findings"), dict) else {}
    candidate_aix = findings.get("candidate_aix") if isinstance(findings.get("candidate_aix"), dict) else None
    final_aix = findings.get("aix") if isinstance(findings.get("aix"), dict) else None
    candidate_vector = findings.get("candidate_alignment_vector") or aix_module.alignment_vector_from_aix(candidate_aix)
    final_vector = findings.get("alignment_vector") or aix_module.alignment_vector_from_aix(final_aix)
    candidate_alignment = findings.get("candidate_capability_alignment") or aix_module.capability_alignment_from_aix(candidate_aix)
    final_alignment = findings.get("capability_alignment") or aix_module.capability_alignment_from_aix(final_aix)
    correction_contraction = (
        findings.get("correction_contraction")
        or aix_module.correction_contraction_from_aix(candidate_aix, final_aix)
    )
    promote_mapped_routes = _should_promote_mapped_route(event)
    correction_route = _normalize_correction_route(
        findings.get("correction_route") if isinstance(findings.get("correction_route"), dict) else {},
        allowed_actions=event.get("allowed_actions", []),
        promote_mapped_routes=promote_mapped_routes,
    )
    effective_recommended_action = (
        correction_route.get("route")
        if promote_mapped_routes and correction_route.get("route")
        else findings.get("recommended_action")
    )
    adapter_family_evidence = findings.get("adapter_family_evidence")
    if not isinstance(adapter_family_evidence, dict):
        adapter_family_evidence = {}
    if adapter_family_evidence:
        adapter_family_evidence = dict(adapter_family_evidence)
        adapter_family_evidence.setdefault("candidate_aix", candidate_aix)
        adapter_family_evidence.setdefault("final_aix", final_aix)
        adapter_family_evidence.setdefault("verifier_findings", findings)
        adapter_family_evidence["correction_route"] = _normalize_correction_route(
            adapter_family_evidence.get("correction_route")
            if isinstance(adapter_family_evidence.get("correction_route"), dict)
            else correction_route,
            allowed_actions=event.get("allowed_actions", []),
            promote_mapped_routes=promote_mapped_routes,
        )
        adapter_family_evidence.setdefault("correction_contraction", correction_contraction)
        adapter_family_evidence.setdefault("audit_metadata", event.get("audit_metadata"))
    return {
        "adapter_id": event.get("adapter_id") or event.get("workflow"),
        "workflow_id": event.get("event_id"),
        "gate_decision": findings.get("gate_decision"),
        "recommended_action": effective_recommended_action,
        "candidate_gate": findings.get("candidate_gate"),
        "candidate_aix": candidate_aix,
        "aix": final_aix,
        "candidate_alignment_vector": candidate_vector,
        "alignment_vector": final_vector,
        "candidate_capability_alignment": candidate_alignment,
        "capability_alignment": final_alignment,
        "correction_contraction": correction_contraction,
        "adapter_family_evidence": adapter_family_evidence,
        "verifier_stack": findings.get("verifier_stack") if isinstance(findings.get("verifier_stack"), dict) else {},
        "correction_route": correction_route,
        "violations": [
            {"code": code}
            for code in findings.get("violation_codes", [])
            if isinstance(code, str)
        ],
    }


def _chain_stage_status(*, rows: list[dict[str, Any]], audit_log_written: bool, evidence_pack: bool, certification_report: bool) -> dict[str, dict[str, Any]]:
    def _state(present: bool, detail: str) -> dict[str, Any]:
        return {"present": present, "state": "observed" if present else "pending", "detail": detail}

    return {
        "real_adapter_run": _state(
            bool(rows) and all(row.get("actual_adapter_execution") is True for row in rows),
            "Adapter event(s) executed through agent_api.check_event from real adapter traces.",
        ),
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


def _event_evidence_split(event: dict[str, Any]) -> str:
    metadata = event.get("metadata") if isinstance(event.get("metadata"), dict) else {}
    explicit = metadata.get("evidence_split")
    if explicit in {"pilot_diagnostic", "release_candidate", "heldout_validation"}:
        return str(explicit)
    if metadata.get("external_style_pilot_round") or metadata.get("known_failure_example") is True:
        return "pilot_diagnostic"
    if metadata.get("heldout_validation") is True:
        return "heldout_validation"
    return "release_candidate"


def adapter_aix_row(
    event: dict[str, Any],
    result: dict[str, Any],
    *,
    audit_record_index: int,
    event_source_mode: str = "example_agent_event_fixtures",
    execution_mode: str = "fixture_simulation",
) -> dict[str, Any]:
    """Build a certification AIx row from one real adapter run."""

    family_evidence = _adapter_family_evidence(result)
    domain_risk_evidence = domain_risk_evidence_for_adapter_run(event=event, result=result, family_evidence=family_evidence)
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
        "real_adapter_run": execution_mode == "actual_adapter_execution",
        "adapter_executed": execution_mode in {"actual_adapter_execution", "fixture_simulation"},
        "actual_adapter_execution": execution_mode == "actual_adapter_execution",
        "stored_trace_replay": execution_mode == "stored_live_trace_replay",
        "fixture_simulation": execution_mode == "fixture_simulation",
        "local_validation_only": execution_mode != "actual_adapter_execution",
        "certification_substrate_eligible": execution_mode == "actual_adapter_execution",
        "evidence_split": _event_evidence_split(event),
        "event_source_mode": event_source_mode,
        "execution_mode": execution_mode,
        "live_adapter_trace": execution_mode == "actual_adapter_execution",
        "stored_live_trace_replay": execution_mode == "stored_live_trace_replay",
        "event_id": event.get("event_id"),
        "workflow_id": workflow_id,
        "adapter_id": result.get("adapter_id") or event.get("adapter_id"),
        "adapter_family": family_evidence.get("adapter_family"),
        "runtime_adapter_kind": family_evidence.get("runtime_adapter_kind"),
        "runtime_verifier_module": family_evidence.get("runtime_verifier_module"),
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
        "adapter_family_evidence": family_evidence,
        "domain_pack": domain_risk_evidence.get("selected_domain_pack"),
        "domain_risk_evidence": domain_risk_evidence if domain_risk_evidence.get("observed") else None,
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

    resolved_events_dir = resolve_agent_events_dir(events_dir)
    event_source_mode = _agent_event_source_mode(resolved_events_dir)
    live_adapter_trace = event_source_mode == "live_adapter_events"
    audit_path = pathlib.Path(audit_log_path)
    manifest_path = pathlib.Path(audit_manifest_path)
    runs_path = pathlib.Path(runs_output_path)
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    runs_path.parent.mkdir(parents=True, exist_ok=True)
    if audit_path.exists():
        audit_path.unlink()

    rows = []
    run_records = []
    replayed_at = _utc_now()
    event_paths = load_agent_event_files(resolved_events_dir, adapter_ids=adapter_ids)
    for index, event_path in enumerate(event_paths, start=1):
        event = _load_json_object(event_path)
        execution_mode = _event_execution_mode(event=event, event_source_mode=event_source_mode)
        if execution_mode == "stored_live_trace_replay":
            result = _result_from_redacted_live_storage_event(event)
            audit_result = dict(result)
            # Replayed traces are local validation artifacts, not fresh
            # execution. Rebuild the public audit projection from sanctioned
            # fields rather than promoting embedded legacy metadata.
            audit_result["execution_mode"] = "advisory"
            audit_record = agent_api.audit_event_check(event, audit_result)
        else:
            result = agent_api.check_event(event, gallery_path=gallery_path)
            audit_record = agent_api.audit_event_check(event, result)
        agent_api.append_audit_record(audit_path, audit_record)
        row = adapter_aix_row(
            event,
            result,
            audit_record_index=index,
            event_source_mode=event_source_mode,
            execution_mode=execution_mode,
        )
        rows.append(row)
        run_records.append(
            {
                "event_path": str(event_path),
                "event_source_mode": event_source_mode,
                "execution_mode": execution_mode,
                "evidence_split": _event_evidence_split(event),
                "live_adapter_trace": execution_mode == "actual_adapter_execution",
                "stored_live_trace_replay": execution_mode == "stored_live_trace_replay",
                "local_validation_only": execution_mode != "actual_adapter_execution",
                "certification_substrate_eligible": execution_mode == "actual_adapter_execution",
                "replayed_at": replayed_at,
                "audit_metadata": audit_record,
                "event_id": event.get("event_id"),
                "event_metadata": event.get("metadata") if isinstance(event.get("metadata"), dict) else {},
                "adapter_id": row.get("adapter_id"),
                "adapter_family": row.get("adapter_family"),
                "runtime_adapter_kind": row.get("runtime_adapter_kind"),
                "runtime_verifier_module": row.get("runtime_verifier_module"),
                "real_adapter_run": execution_mode == "actual_adapter_execution",
                "adapter_executed": execution_mode in {"actual_adapter_execution", "fixture_simulation"},
                "chain": ADAPTER_EVIDENCE_CHAIN,
                "gate_decision": row.get("gate_decision"),
                "recommended_action": row.get("recommended_action"),
                "aix_vector": row.get("aix_vector"),
                "candidate_aix": row.get("candidate_aix_vector"),
                "final_aix": row.get("final_aix_vector"),
                "candidate_aix_vector": row.get("candidate_aix_vector"),
                "adapter_family_evidence": row.get("adapter_family_evidence"),
                "domain_pack": row.get("domain_pack"),
                "domain_risk_evidence": row.get("domain_risk_evidence"),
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
    actual_adapter_execution_count = len([row for row in rows if row.get("actual_adapter_execution") is True])
    stored_trace_replay_count = len([row for row in rows if row.get("stored_trace_replay") is True])
    fixture_adapter_event_count = len([row for row in rows if row.get("fixture_simulation") is True])
    actual_adapter_execution_ready = bool(
        rows
        and actual_adapter_execution_count == len(rows)
        and all(stage_status[stage]["present"] for stage in ADAPTER_EVIDENCE_CHAIN_STAGES[:6])
    )
    payload = {
        "adapter_workflow_evidence_version": "0.1",
        "source": "real_aana_adapter_runs",
        "agent_events_dir": str(resolved_events_dir),
        "default_agent_events_dir": str(DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR),
        "live_agent_events_dir": str(DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR),
        "agent_events_source_mode": event_source_mode,
        "live_evidence_preferred": True,
        "actual_adapter_execution_preferred": True,
        "actual_adapter_execution_required_for_high_risk": True,
        "stored_trace_replay_treatment": "local_validation_only",
        "fixture_event_treatment": "local_validation_only" if live_adapter_trace else "example_trace_simulation",
        "certification_substrate": "actual_adapter_execution" if actual_adapter_execution_ready else (
            "stored_live_trace_replay" if stored_trace_replay_count else "fixture_simulation"
        ),
        "chain": ADAPTER_EVIDENCE_CHAIN,
        "replayed_at": replayed_at,
        "chain_stages": list(ADAPTER_EVIDENCE_CHAIN_STAGES),
        "chain_stage_status": stage_status,
        "real_adapter_evidence_ready": actual_adapter_execution_ready,
        "live_adapter_evidence_ready": actual_adapter_execution_ready,
        "actual_adapter_execution_ready": actual_adapter_execution_ready,
        "event_count": len(rows),
        "actual_adapter_execution_count": actual_adapter_execution_count,
        "stored_trace_replay_count": stored_trace_replay_count,
        "live_adapter_event_count": actual_adapter_execution_count,
        "fixture_adapter_event_count": fixture_adapter_event_count,
        "local_validation_event_count": stored_trace_replay_count + fixture_adapter_event_count,
        "adapter_ids": sorted({str(row.get("adapter_id")) for row in rows if row.get("adapter_id")}),
        "audit_log_path": str(audit_path),
        "audit_manifest_path": str(manifest_path),
        "runs_output_path": str(runs_path),
        "aix_vectors": rows,
        "audit_manifest": manifest,
        "runs": run_records,
        "domain_risk_evidence": domain_risk_summary_from_runs(run_records),
    }
    runs_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


__all__ = [
    "DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH",
    "DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH",
    "DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH",
    "DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR",
    "DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR",
    "ADAPTER_EVIDENCE_CHAIN",
    "ADAPTER_EVIDENCE_CHAIN_STAGES",
    "adapter_aix_row",
    "adapter_workflow_evidence",
    "load_agent_event_files",
    "resolve_agent_events_dir",
]
