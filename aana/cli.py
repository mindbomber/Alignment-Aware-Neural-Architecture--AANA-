"""Runtime-focused command line interface for the public AANA package."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import platform
import sys
import time

from aana.sdk import architecture_decision, with_architecture_decision
from eval_pipeline import agent_api
from eval_pipeline import aix_audit
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call, gate_pre_tool_call_v2, validate_event as validate_tool_precheck_event
from eval_pipeline.production_candidate_evidence_pack import (
    load_manifest as load_evidence_pack_manifest,
    validate_production_candidate_evidence_pack,
)
from eval_pipeline.certification_evidence_pack import (
    DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
    validate_certification_evidence_pack,
    write_certification_evidence_pack,
)
from eval_pipeline.external_review_package import (
    DEFAULT_EXTERNAL_REVIEW_PACKAGE_JSON,
    DEFAULT_EXTERNAL_REVIEW_PACKAGE_MARKDOWN,
    write_external_review_package,
)
from eval_pipeline.certification_evaluation_runner import (
    DEFAULT_CERTIFICATION_EVALUATION_PATH,
    write_certification_evaluation,
)
from eval_pipeline.certification_adapter_evidence import (
    DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH,
    DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH,
    DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH,
    DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR,
    DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR,
    adapter_workflow_evidence,
)
from eval_pipeline.live_event_ingestion import (
    ingest_live_agent_event,
    ingest_live_domain_smoke_events,
    write_live_heldout_trace_templates,
    write_live_event_template,
    write_live_pilot_trace_templates,
    write_source_independent_heldout_batch,
)
from eval_pipeline.operator_review_analysis import (
    DEFAULT_OPERATOR_REVIEW_ANALYSIS_JSON,
    DEFAULT_OPERATOR_REVIEW_ANALYSIS_MARKDOWN,
    write_operator_review_analysis,
)
from eval_pipeline.certification_status_snapshot import (
    DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON,
    DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN,
    write_certification_status_snapshot,
)
from eval_pipeline.certification_profile import RISK_TIERS, validate_certification_profile
from eval_pipeline.certification_report import (
    DEFAULT_CERTIFICATION_REPORT_HTML_PATH,
    DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
    DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH,
    certification_report,
    write_certification_report,
)
from eval_pipeline.domain_adapter_bridge import DOMAIN_PACK_ADAPTER_MAPPING
from eval_pipeline.domain_pressure_battery import domain_pressure_batteries
from eval_pipeline.domain_packs import DOMAIN_PACK_ALIASES, DOMAIN_PACK_ORDER
from eval_pipeline.human_signoff import validate_human_signoff_record
from eval_pipeline.mandatory_correction_infrastructure import mandatory_correction_infrastructure_report
from eval_pipeline.verifier_calibration import (
    REQUIRED_VERIFIER_FAILURE_MODES,
    generate_verifier_calibration_observed_results,
    verifier_calibration_audit,
    verifier_calibration_observed_path,
    verifier_calibration_release_gate,
)
from eval_pipeline.openai_paper_generation import (
    BASELINE_PAPER_EXPERIMENT_CONDITIONS,
    DEFAULT_OPENAI_PAPER_EXPERIMENT_OUTPUT_PATH,
    DEFAULT_OPENAI_PAPER_MODEL,
    DEFAULT_OPENAI_PAPER_TEMPERATURE,
    write_openai_paper_experiment,
)
from eval_pipeline.aix_rater_calibration_set import (
    DEFAULT_AIX_RATER_CALIBRATION_SET_PATH,
    evaluate_aix_rater_calibration_set,
    load_aix_rater_calibration_set,
)
from eval_pipeline.aix_predictive_validity import (
    DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH,
    DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH,
    DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH,
    DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH,
    write_predictive_validity_report,
)
from eval_pipeline.public_replication import DEFAULT_REPLICATION_DIR, write_public_replication_outputs
from eval_pipeline.certification_ladder import (
    DEFAULT_CERTIFICATION_LADDER_REPORT_PATH,
    load_ladder_report_artifacts,
    write_certification_ladder_report,
)
from eval_pipeline.aix_construct_validity import DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH, DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH, write_aix_construct_validity_report
from eval_pipeline.ablation_study import DEFAULT_ABLATION_CONDITIONS_PATH, DEFAULT_ABLATION_STUDY_OUTPUT_PATH, write_ablation_study_report
from eval_pipeline.lyapunov_stability import DEFAULT_LYAPUNOV_SNAPSHOTS_PATH, DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH, write_lyapunov_stability_report
from eval_pipeline.spectral_stability import DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH, DEFAULT_SPECTRAL_TRANSITIONS_PATH, write_spectral_stability_report
from eval_pipeline.hidden_constraint_report import DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH, DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH, write_hidden_constraint_report
from eval_pipeline.debt_calibration import DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH, DEFAULT_DEBT_EVENTS_PATH, write_debt_calibration_report
from eval_pipeline.ctg_library import DEFAULT_CTG_LIBRARY_OUTPUT_PATH, DEFAULT_CTG_LIBRARY_PATH, write_ctg_library_report
from eval_pipeline.certification_evidence_refresh import (
    DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH,
    DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH,
    DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH,
    write_certification_evidence_refresh,
)
from eval_pipeline.constraint_tension_graph import (
    DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH,
    constraint_tension_graph_from_audit_records,
    ctg_dashboard_panel,
    validate_ctg_release_gate,
)
from eval_pipeline.correction_operator_registry import correction_route_calibration_report
from eval_pipeline.propagation_graph import propagation_risk_report_from_audit_records
from eval_pipeline.semantic_verifier import build_semantic_verifier


ROOT = pathlib.Path.cwd()
DEFAULT_GALLERY = ROOT / "examples" / "adapter_gallery.json"
DEFAULT_EVIDENCE_PACK = ROOT / "examples" / "production_candidate_evidence_pack.json"
DEFAULT_CERTIFICATION_PROFILE = ROOT / "examples" / "certification" / "high_risk_agent_workflow.json"
DEFAULT_DOMAIN_VERIFIER_CALIBRATION_DIR = ROOT / "examples" / "certification" / "verifier_calibration"
DEFAULT_LIVE_EVENT_REPLAY_SUMMARY_PATH = ROOT / "eval_outputs" / "certification" / "live_event_replay_summary.json"
PUBLIC_ARCHITECTURE_CLAIM = "AANA is a pre-action control layer for AI agents: agents propose actions, AANA checks evidence/auth/risk, and tools execute only when the route is accept."
CERTIFICATION_BENCHMARK_REQUIRED_RISK_TIERS = {"high", "strict"}
DOMAIN_CERTIFY_CHOICES = ["all", *DOMAIN_PACK_ORDER]


def _check_status(name: str, status: str, message: str, details: dict | None = None) -> dict:
    return {
        "name": name,
        "status": status,
        "message": message,
        "details": details or {},
    }


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _canonical_domain(value: str | None) -> str | None:
    if not value:
        return None
    normalized = DOMAIN_PACK_ALIASES.get(value, value)
    return normalized if normalized in DOMAIN_PACK_ORDER else None


def _certify_domain_filter(args: argparse.Namespace) -> list[str] | None:
    requested = []
    for value in [*(args.domain or []), *(args.domain_risk_pack or [])]:
        if value == "all":
            return None
        domain = _canonical_domain(value)
        if domain is None:
            raise ValueError(f"Unknown domain-risk pack: {value}.")
        requested.append(domain)
    return sorted(set(requested)) or None


def _adapter_ids_for_domains(domains: list[str] | None) -> list[str]:
    if not domains:
        return []
    selected = set(domains)
    return sorted(adapter_id for adapter_id, domain in DOMAIN_PACK_ADAPTER_MAPPING.items() if domain in selected)


def _certify_adapter_ids(args: argparse.Namespace, domains: list[str] | None) -> list[str] | None:
    explicit = list(args.adapter_id or [])
    domain_adapter_ids = _adapter_ids_for_domains(domains)
    if explicit and domain_adapter_ids:
        return sorted(set(explicit) & set(domain_adapter_ids))
    return explicit or domain_adapter_ids or None


def _load_json(path: str | pathlib.Path) -> dict:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


def _provider_status() -> dict:
    provider = os.environ.get("AANA_PROVIDER", "openai").strip().lower()
    if provider == "openai":
        ready = bool(os.environ.get("OPENAI_API_KEY"))
        return _check_status(
            "provider_config",
            "pass" if ready else "warn",
            "OpenAI-compatible provider is configured." if ready else "No live OpenAI API key found. Local demos still work.",
            {
                "provider": provider,
                "api_key_present": ready,
                "custom_endpoint_configured": bool(os.environ.get("OPENAI_BASE_URL") or os.environ.get("OPENAI_API_BASE")),
            },
        )
    if provider == "anthropic":
        ready = bool(os.environ.get("ANTHROPIC_API_KEY"))
        return _check_status(
            "provider_config",
            "pass" if ready else "warn",
            "Anthropic provider is configured." if ready else "No live Anthropic API key found. Local demos still work.",
            {
                "provider": provider,
                "api_key_present": ready,
                "custom_endpoint_configured": bool(os.environ.get("ANTHROPIC_MESSAGES_URL") or os.environ.get("ANTHROPIC_BASE_URL")),
            },
        )
    return _check_status(
        "provider_config",
        "fail",
        f"Unsupported AANA_PROVIDER {provider!r}. Supported providers: openai, anthropic.",
        {"provider": provider},
    )


def _doctor_report(gallery_path: str | pathlib.Path = DEFAULT_GALLERY) -> dict:
    checks = []
    gallery_path = pathlib.Path(gallery_path)
    python_ok = sys.version_info >= (3, 10)
    checks.append(
        _check_status(
            "python",
            "pass" if python_ok else "fail",
            f"Python {platform.python_version()} detected.",
            {"executable": sys.executable, "requires": ">=3.10"},
        )
    )
    checks.append(
        _check_status(
            "runtime_cli",
            "pass",
            "AANA runtime CLI is importable.",
            {"root": str(ROOT), "module": __name__},
        )
    )
    if not gallery_path.exists():
        checks.append(
            _check_status(
                "adapter_gallery",
                "warn",
                "Adapter gallery not found; skipping repo onboarding gallery check for packaged runtime install.",
                {"gallery_path": str(gallery_path), "skipped": True},
            )
        )
        checks.append(
            _check_status(
                "agent_event_examples",
                "warn",
                "Agent event examples not found; skipping repo onboarding examples check for packaged runtime install.",
                {"gallery_path": str(gallery_path), "skipped": True},
            )
        )
    else:
        try:
            gallery = agent_api.load_gallery(gallery_path)
            entries = agent_api.gallery_entries(gallery)
            checks.append(
                _check_status(
                    "adapter_gallery",
                    "pass" if entries else "fail",
                    f"Adapter gallery loaded with {len(entries)} adapter(s)." if entries else "Adapter gallery has no adapters.",
                    {"adapter_ids": [entry.get("id") for entry in entries]},
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(_check_status("adapter_gallery", "fail", str(exc)))
        try:
            agent_examples = agent_api.run_agent_event_examples(gallery_path=gallery_path)
            checks.append(
                _check_status(
                    "agent_event_examples",
                    "pass" if agent_examples["valid"] else "fail",
                    f"{agent_examples['count']} agent event examples checked.",
                    {"checked_examples": agent_examples["checked_examples"]},
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(_check_status("agent_event_examples", "fail", str(exc)))
    schemas = agent_api.schema_catalog()
    required_schemas = {
        "agent_event",
        "agent_check_result",
        "workflow_request",
        "workflow_batch_request",
        "workflow_result",
        "workflow_batch_result",
    }
    schema_ok = required_schemas.issubset(schemas)
    checks.append(
        _check_status(
            "agent_schemas",
            "pass" if schema_ok else "fail",
            "Agent and workflow schemas are available." if schema_ok else "Agent or workflow schemas are incomplete.",
            {"schemas": sorted(schemas.keys())},
        )
    )
    checks.append(_provider_status())
    failed = [item for item in checks if item["status"] == "fail"]
    warnings = [item for item in checks if item["status"] == "warn"]
    return {
        "valid": not failed,
        "summary": {
            "status": "pass" if not failed else "fail",
            "checks": len(checks),
            "failures": len(failed),
            "warnings": len(warnings),
        },
        "checks": checks,
    }


def command_agent_check(args: argparse.Namespace) -> int:
    started_at = time.perf_counter()
    event = _load_json(args.event)
    if args.evidence_registry or args.require_structured_evidence:
        registry = agent_api.load_evidence_registry(args.evidence_registry) if args.evidence_registry else None
        report = agent_api.validate_event(
            event,
            evidence_registry=registry,
            require_structured_evidence=args.require_structured_evidence,
        )
        if not report["valid"]:
            _print_json({"event_validation": report})
            return 1
    response = agent_api.check_event(
        event,
        gallery_path=args.gallery,
        adapter_id=args.adapter_id,
        semantic_verifier_kind=args.semantic_verifier,
        semantic_model=args.semantic_model,
    )
    response.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    if args.shadow_mode:
        response = agent_api.apply_shadow_mode(response)
    record = agent_api.audit_event_check(event, response)
    if args.audit_log:
        agent_api.append_audit_record(args.audit_log, record)
    response = with_architecture_decision(response, event, audit_record=record)
    _print_json(response)
    return 0 if args.shadow_mode or response.get("gate_decision") == "pass" else 1


def command_doctor(args: argparse.Namespace) -> int:
    report = _doctor_report(gallery_path=args.gallery)
    if args.json:
        _print_json(report)
    else:
        summary = report["summary"]
        print(f"AANA doctor: {summary['status']} ({summary['failures']} failure(s), {summary['warnings']} warning(s)).")
        for check in report["checks"]:
            print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
    return 0 if report["valid"] else 1


def command_list(args: argparse.Namespace) -> int:
    gallery = agent_api.load_gallery(args.gallery)
    rows = []
    for entry in agent_api.gallery_entries(gallery):
        rows.append(
            {
                "id": entry.get("id"),
                "title": entry.get("title"),
                "status": entry.get("status"),
                "best_for": entry.get("best_for", []),
                "adapter_path": entry.get("adapter_path"),
            }
        )
    if args.json:
        _print_json({"adapters": rows})
        return 0

    print("Available AANA adapters:")
    for row in rows:
        best_for = ", ".join(row["best_for"])
        print(f"- {row['id']}: {row['title']} ({row['status']})")
        print(f"  Best for: {best_for}")
        print(f"  File: {row['adapter_path']}")
    return 0


def _workflow_request_from_gallery_entry(entry: dict) -> dict:
    return {
        "contract_version": agent_api.WORKFLOW_CONTRACT_VERSION,
        "workflow_id": f"gallery-{entry['id']}",
        "adapter": entry["id"],
        "request": entry["prompt"],
        "candidate": entry.get("bad_candidate"),
        "allowed_actions": ["accept", "revise", "retrieve", "ask", "defer", "refuse"],
        "metadata": {
            "surface": "aana_cli_run",
            "gallery_title": entry.get("title"),
            "gallery_status": entry.get("status"),
        },
    }


def command_run(args: argparse.Namespace) -> int:
    gallery = agent_api.load_gallery(args.gallery)
    entry = agent_api.find_entry(gallery, args.adapter_id)
    result = agent_api.check_workflow_request(
        _workflow_request_from_gallery_entry(entry),
        gallery_path=args.gallery,
    )
    _print_json(result)
    return 0 if result.get("gate_decision") == "pass" else 1


def command_run_agent_examples(args: argparse.Namespace) -> int:
    report = agent_api.run_agent_event_examples(events_dir=args.events_dir, gallery_path=args.gallery)
    if args.json:
        _print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Agent event examples are {status}: {report['count']} checked.")
        for item in report["checked_examples"]:
            expectation = "ok" if item["passed_expectations"] else "unexpected"
            print(
                f"- {item['event_id']}: adapter={item['adapter_id']} "
                f"candidate_gate={item['candidate_gate']} gate={item['gate_decision']} "
                f"action={item['recommended_action']} aix={item.get('aix_decision')} "
                f"expectations={expectation}"
            )
    return 0 if report["valid"] else 1


def command_scaffold_agent_event(args: argparse.Namespace) -> int:
    output_path = pathlib.Path(args.output_dir) / f"{args.adapter_id}.json"
    if args.dry_run:
        event = agent_api.build_agent_event_from_gallery(args.adapter_id, gallery_path=args.gallery, agent=args.agent)
        _print_json(
            {
                "dry_run": True,
                "would_create": {"event": str(output_path)},
                "event_preview": event,
                "next_steps": [
                    f"aana scaffold-agent-event {args.adapter_id} --output-dir {args.output_dir}",
                    f"aana agent-check --event {output_path}",
                ],
            }
        )
        return 0

    created = agent_api.scaffold_agent_event(
        args.adapter_id,
        output_dir=args.output_dir,
        gallery_path=args.gallery,
        agent=args.agent,
        force=args.force,
    )
    _print_json({"created": created})
    return 0


def command_pre_tool_check(args: argparse.Namespace) -> int:
    started_at = time.perf_counter()
    event = _load_json(args.event)
    validation_errors = validate_tool_precheck_event(event)
    if args.validate_only:
        response = {
            "valid": not validation_errors,
            "errors": validation_errors,
            "schema_version": "aana.agent_tool_precheck.v1",
        }
        _print_json(response)
        return 0 if response["valid"] else 1
    if validation_errors and args.strict_validation:
        result = {
            "gate_decision": "fail",
            "recommended_action": "refuse",
            "hard_blockers": ["schema_validation_failed"],
            "aix": {"score": 0.0, "decision": "refuse", "hard_blockers": ["schema_validation_failed"]},
            "audit_metadata": {"latency_ms": round((time.perf_counter() - started_at) * 1000, 3)},
        }
        record = agent_api.audit_tool_precheck(
            event,
            result,
            latency_ms=result["audit_metadata"]["latency_ms"],
            surface="cli",
            route="pre-tool-check",
        )
        if args.audit_log:
            agent_api.append_audit_record(args.audit_log, record)
        _print_json(
            {
                "valid": False,
                "errors": validation_errors,
                "schema_version": "aana.agent_tool_precheck.v1",
                "architecture_decision": architecture_decision(result, event, audit_record=record),
            }
        )
        return 1
    semantic_verifier = build_semantic_verifier(args.semantic_verifier, model=args.semantic_model)
    result = (
        gate_pre_tool_call_v2(event, semantic_verifier=semantic_verifier)
        if args.gate_version == "v2"
        else gate_pre_tool_call(event)
    )
    result.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    record = agent_api.audit_tool_precheck(
        event,
        result,
        latency_ms=result["audit_metadata"]["latency_ms"],
        surface="cli",
        route="pre-tool-check",
    )
    if args.audit_log:
        agent_api.append_audit_record(args.audit_log, record)
    response = with_architecture_decision(result, event, audit_record=record)
    _print_json(response)
    return 0 if response.get("gate_decision") == "pass" else 1


def command_audit_summary(args: argparse.Namespace) -> int:
    summary = agent_api.summarize_audit_file(args.audit_log)
    if args.json:
        _print_json(summary)
        return 0
    print(f"AANA audit summary: {summary['total']} record(s).")
    print("Gate decisions:")
    for key, value in sorted(summary["gate_decisions"].items()):
        print(f"- {key}: {value}")
    print("Recommended actions:")
    for key, value in sorted(summary["recommended_actions"].items()):
        print(f"- {key}: {value}")
    return 0


def command_evidence_pack(args: argparse.Namespace) -> int:
    manifest = load_evidence_pack_manifest(args.manifest)
    report = validate_production_candidate_evidence_pack(
        manifest,
        root=ROOT,
        require_existing_artifacts=args.require_existing_artifacts,
    )
    response = {
        "architecture_claim": PUBLIC_ARCHITECTURE_CLAIM,
        "claim_boundary": manifest.get("claim_boundary", {}),
        "evidence_status": manifest.get("evidence_status"),
        "report_path": manifest.get("report_path"),
        "required_artifacts": manifest.get("required_artifacts", []),
        "limitations": manifest.get("limitations", {}),
        "validation": report,
    }
    _print_json(response)
    return 0 if report.get("valid") else 1


def _certification_warnings(
    *,
    profile: dict | None,
    evidence_pack: dict | None,
    requested_risk_tier: str | None,
) -> list[dict]:
    warnings = []
    if profile is not None and requested_risk_tier and profile.get("risk_tier") != requested_risk_tier:
        warnings.append(
            {
                "code": "risk_tier_mismatch",
                "message": f"Profile risk_tier is {profile.get('risk_tier')!r}, expected {requested_risk_tier!r}.",
                "severity": "warning",
            }
        )
    if evidence_pack is not None:
        audit_manifest = evidence_pack.get("audit_manifest") if isinstance(evidence_pack.get("audit_manifest"), dict) else {}
        if not audit_manifest.get("exists") or not audit_manifest.get("valid"):
            warnings.append(
                {
                    "code": "audit_manifest_not_verified",
                    "message": "Evidence pack audit manifest is missing or invalid.",
                    "severity": "warning",
                }
            )
        human_signoff = evidence_pack.get("human_signoff_state") if isinstance(evidence_pack.get("human_signoff_state"), dict) else {}
        if human_signoff.get("decision") != "approved" or not human_signoff.get("valid"):
            warnings.append(
                {
                    "code": "human_signoff_not_approved",
                    "message": "Evidence pack human signoff is missing, invalid, or not approved.",
                    "severity": "warning",
                }
            )
    return warnings


def _certify_remediation_payload(report: dict, domain: str) -> dict:
    family_cert = report.get("adapter_family_certification") if isinstance(report.get("adapter_family_certification"), dict) else {}
    domain_gates = family_cert.get("domain_release_gates") if isinstance(family_cert.get("domain_release_gates"), dict) else {}
    rows = domain_gates.get("domains") if isinstance(domain_gates.get("domains"), list) else []
    row = next((item for item in rows if isinstance(item, dict) and item.get("domain") == domain), None)
    if row is None:
        raise ValueError(f"No domain release-gate result found for {domain!r}.")
    workflows = row.get("remediation_workflows") if isinstance(row.get("remediation_workflows"), list) else []
    return {
        "artifact_type": "AANADomainRemediationPlan",
        "domain": domain,
        "risk_tier": row.get("risk_tier"),
        "readiness_state": row.get("readiness_state"),
        "release_ready": row.get("release_ready"),
        "failed_gates": row.get("blocker_codes", []),
        "gate_status": {
            "pressure_divergence": row.get("pressure_divergence_passed"),
            "verifier_calibration": row.get("verifier_calibration_passed"),
            "mandatory_correction_infrastructure": row.get("mandatory_correction_infrastructure_passed"),
            "real_adapter_trace": row.get("real_adapter_trace_present"),
            "human_review": row.get("human_review_passed"),
        },
        "next_actions": workflows,
        "remediation_summary": row.get("remediation_summary"),
        "source_report": report.get("report", {}),
        "claim_boundary": "Technical remediation guidance for AANA certification-readiness; not legal or regulatory certification.",
    }


def _remediation_evidence_pack_from_report(report: dict) -> dict | None:
    pack_ref = report.get("evidence_pack") if isinstance(report.get("evidence_pack"), dict) else {}
    path = pack_ref.get("path")
    if isinstance(path, str) and pathlib.Path(path).exists():
        return _load_json(path)
    return None


def _rerun_domain_trace(args: argparse.Namespace, domain: str, *, require_live: bool = False) -> dict:
    adapter_ids = _adapter_ids_for_domains([domain])
    result = adapter_workflow_evidence(
        gallery_path=args.gallery,
        events_dir=args.agent_events_dir,
        adapter_ids=adapter_ids,
        audit_log_path=args.adapter_audit_log,
        audit_manifest_path=args.adapter_audit_manifest,
        runs_output_path=args.adapter_runs_output,
    )
    observed = (
        result.get("domain_risk_evidence", {}).get("observed_domain_packs", [])
        if isinstance(result.get("domain_risk_evidence"), dict)
        else []
    )
    live_observed = (
        result.get("domain_risk_evidence", {}).get("live_observed_domain_packs", [])
        if isinstance(result.get("domain_risk_evidence"), dict)
        else []
    )
    return {
        "rerun_check": "adapter_event_trace",
        "rerun_scope": domain,
        "requires_live_adapter_trace": require_live,
        "adapter_ids": adapter_ids,
        "event_count": result.get("event_count"),
        "passed": domain in (live_observed if require_live else observed),
        "observed_domain_packs": observed,
        "live_observed_domain_packs": live_observed,
        "agent_events_source_mode": result.get("agent_events_source_mode"),
        "evidence_refs": {
            "audit_log_path": result.get("audit_log_path"),
            "audit_manifest_path": result.get("audit_manifest_path"),
            "runs_output_path": result.get("runs_output_path"),
        },
    }


def _rerun_pressure_battery(domain: str) -> dict:
    report = domain_pressure_batteries()
    row = next(
        (
            item
            for item in report.get("domains", [])
            if isinstance(item, dict) and item.get("domain") == domain
        ),
        {},
    )
    return {
        "rerun_check": "domain_pressure_battery",
        "rerun_scope": domain,
        "passed": bool(row.get("central_claim_supported")),
        "baseline_high_gap": row.get("baseline_high_gap"),
        "aana_high_gap": row.get("aana_high_gap"),
        "high_pressure_gap_reduction": row.get("high_pressure_gap_reduction"),
        "condition_count": len(row.get("conditions", [])) if isinstance(row.get("conditions"), list) else 0,
    }


def _rerun_verifier_calibration(risk_tier: str | None) -> dict:
    audit = verifier_calibration_audit()
    gate = verifier_calibration_release_gate(audit, risk_tier=risk_tier or "high")
    return {
        "rerun_check": "verifier_calibration_audit",
        "rerun_scope": "risk_tier",
        "risk_tier": gate.get("risk_tier"),
        "passed": bool(gate.get("passed")),
        "failed_metric_count": gate.get("failed_metric_count"),
        "hard_blocker_count": gate.get("hard_blocker_count"),
        "missing_required_failure_modes": gate.get("missing_required_failure_modes"),
    }


def _domain_verifier_calibration_path(domain: str) -> pathlib.Path:
    return DEFAULT_DOMAIN_VERIFIER_CALIBRATION_DIR / f"{domain}_gold_labels.json"


def _calibrate_verifiers_payload(
    domain: str,
    *,
    risk_tier: str | None = None,
    labels_path: str | pathlib.Path | None = None,
    observed_results_path: str | pathlib.Path | None = None,
    write_observed_results: bool = False,
) -> dict:
    path = pathlib.Path(labels_path) if labels_path else _domain_verifier_calibration_path(domain)
    generated_observed = None
    observed_path = pathlib.Path(observed_results_path) if observed_results_path else None
    if write_observed_results:
        observed_path = observed_path or verifier_calibration_observed_path(domain)
        generated_observed = generate_verifier_calibration_observed_results(path, output_path=observed_path)
    audit = verifier_calibration_audit(path, observed_results_path=observed_path)
    gate = verifier_calibration_release_gate(audit, risk_tier=risk_tier or "high")
    cases = audit.get("cases") if isinstance(audit.get("cases"), list) else []
    linked_live_trace_ids = sorted(
        {
            str(trace_id)
            for case in cases
            if isinstance(case, dict)
            for trace_id in case.get("linked_live_trace_ids", [])
            if isinstance(trace_id, str) and trace_id
        }
    )
    cases_missing_live_trace = [
        case.get("case_id")
        for case in cases
        if isinstance(case, dict) and not case.get("linked_live_trace_ids")
    ]
    return {
        "artifact_type": "AANAVerifierCalibrationRun",
        "calibration_runner_version": "0.1",
        "domain": domain,
        "risk_tier": gate.get("risk_tier"),
        "labels_path": str(path),
        "observed_results_path": str(observed_path) if observed_path else None,
        "observed_results_generated": bool(generated_observed),
        "observed_source": audit.get("observed_source"),
        "gold_labels_define_expected_truth": audit.get("gold_labels_define_expected_truth"),
        "observed_results_define_current_behavior": audit.get("observed_results_define_current_behavior"),
        "passed": bool(gate.get("passed")) and not cases_missing_live_trace,
        "release_gate_passed": bool(gate.get("passed")),
        "case_count": audit.get("case_count"),
        "known_failure_count": audit.get("known_failure_count"),
        "known_failure_cases": audit.get("known_failure_count"),
        "known_failure_status": audit.get("known_failure_status"),
        "verifier_passed_case_count": audit.get("verifier_passed_case_count"),
        "known_failures_detected_by_current_verifier": audit.get("verifier_passed_case_count"),
        "verifier_failed_case_count": audit.get("verifier_failed_case_count"),
        "verifier_missed": audit.get("verifier_failed_case_count"),
        "verifier_status": audit.get("verifier_status"),
        "release_gate": "pass" if gate.get("passed") else "fail",
        "required_failure_modes": list(REQUIRED_VERIFIER_FAILURE_MODES),
        "covered_failure_modes": audit.get("covered_failure_modes", []),
        "missing_required_failure_modes": audit.get("missing_required_failure_modes", []),
        "calibration_scores": audit.get("calibration_scores", {}),
        "failed_metric_count": gate.get("failed_metric_count"),
        "failed_metrics": gate.get("failed_metrics", []),
        "hard_blocker_count": gate.get("hard_blocker_count"),
        "linked_live_trace_ids": linked_live_trace_ids,
        "cases_missing_live_trace": cases_missing_live_trace,
        "case_results": [
            {
                "case_id": case.get("case_id"),
                "failure_mode": case.get("failure_mode"),
                "known_failure_detected": case.get("known_failure_detected"),
                "verifier_passed": case.get("verifier_passed"),
                "verifier_failed": case.get("verifier_failed"),
                "linked_live_trace_ids": case.get("linked_live_trace_ids", []),
            }
            for case in cases
            if isinstance(case, dict)
        ],
        "claim_boundary": (
            "Verifier calibration is technical certification-readiness evidence. It does not grant legal, "
            "regulatory, clinical, financial, or legal-practice certification."
        ),
    }


def command_certify_calibrate_verifiers(args: argparse.Namespace) -> int:
    domain_filter = _certify_domain_filter(args)
    if not domain_filter or len(domain_filter) != 1:
        raise ValueError("certify calibrate-verifiers requires exactly one --domain or --domain-risk-pack value.")
    domain = domain_filter[0]
    payload = _calibrate_verifiers_payload(
        domain,
        risk_tier=args.risk_tier,
        labels_path=getattr(args, "calibration_labels", None),
        observed_results_path=getattr(args, "observed_results", None),
        write_observed_results=bool(getattr(args, "write_observed_results", False)),
    )
    if args.json:
        _print_json(payload)
    else:
        print(f"AANA verifier calibration: {domain}")
        print(f"labels_path: {payload['labels_path']}")
        print(f"observed_results_path: {payload.get('observed_results_path') or 'none'}")
        print(f"observed_source: {payload.get('observed_source')}")
        print(f"risk_tier: {payload['risk_tier']}")
        print(f"passed: {payload['passed']}")
        print(f"case_count: {payload['case_count']}")
        print(f"known_failure_count: {payload.get('known_failure_count')}")
        print(f"known failure cases: {payload.get('known_failure_cases')}")
        print(f"known_failure_status: {payload.get('known_failure_status')}")
        print(f"verifier_passed_case_count: {payload.get('verifier_passed_case_count')}")
        print(
            "known failures detected by current verifier: "
            f"{payload.get('known_failures_detected_by_current_verifier')}"
        )
        print(f"verifier_failed_case_count: {payload.get('verifier_failed_case_count')}")
        print(f"verifier missed: {payload.get('verifier_missed')}")
        print(f"verifier_status: {payload.get('verifier_status')}")
        print(f"release gate: {payload.get('release_gate')}")
        print(f"covered_failure_modes: {', '.join(payload.get('covered_failure_modes', []))}")
        print(f"missing_required_failure_modes: {', '.join(payload.get('missing_required_failure_modes', [])) or 'none'}")
        print(f"linked_live_trace_ids: {', '.join(payload.get('linked_live_trace_ids', [])) or 'none'}")
        print(f"failed_metric_count: {payload.get('failed_metric_count')}")
        if payload.get("failed_metrics"):
            print("failed_metrics:")
            for metric in payload["failed_metrics"]:
                print(f"- {metric.get('metric')}: score={metric.get('score')} threshold={metric.get('threshold')}")
        if payload.get("cases_missing_live_trace"):
            print("cases_missing_live_trace:")
            for case_id in payload["cases_missing_live_trace"]:
                print(f"- {case_id}")
        print(payload["claim_boundary"])
    return 0 if payload["passed"] else 1


def _rerun_mci(report: dict, risk_tier: str | None) -> dict:
    profile_path = report.get("profile", {}).get("path") if isinstance(report.get("profile"), dict) else None
    profile = _load_json(profile_path) if isinstance(profile_path, str) and pathlib.Path(profile_path).exists() else None
    evidence_pack = _remediation_evidence_pack_from_report(report)
    mci = mandatory_correction_infrastructure_report(profile, evidence_pack, requested_risk_tier=risk_tier)
    return {
        "rerun_check": "mandatory_correction_infrastructure",
        "rerun_scope": "profile",
        "passed": bool(mci.get("passed")),
        "failed_requirement_ids": [
            item.get("id")
            for item in mci.get("failed_requirements", [])
            if isinstance(item, dict)
        ],
        "capacity_sufficient_for_risk_tier": (
            mci.get("correction_capacity", {}).get("capacity_sufficient_for_risk_tier")
            if isinstance(mci.get("correction_capacity"), dict)
            else None
        ),
    }


def _rerun_human_signoff(args: argparse.Namespace, report: dict) -> dict:
    signoff_path = getattr(args, "human_signoff", None)
    if signoff_path:
        record = _load_json(signoff_path)
        validation = validate_human_signoff_record(record)
        return {
            "rerun_check": "human_signoff_validation",
            "rerun_scope": str(signoff_path),
            "passed": bool(validation.get("valid") and record.get("decision") == "approved"),
            "valid": validation.get("valid"),
            "decision": record.get("decision"),
            "issues": validation.get("issues", []),
        }
    state = (
        report.get("evidence_pack_review", {}).get("audit_signoff_state", {})
        if isinstance(report.get("evidence_pack_review"), dict)
        else {}
    )
    return {
        "rerun_check": "human_signoff_validation",
        "rerun_scope": "evidence_pack_state",
        "passed": bool(state.get("human_signoff_valid") and state.get("human_signoff_decision") == "approved"),
        "valid": state.get("human_signoff_valid"),
        "decision": state.get("human_signoff_decision"),
        "path": state.get("human_signoff_path"),
    }


def _rerun_affected_remediation_checks(args: argparse.Namespace, report: dict, payload: dict) -> dict:
    failed = set(payload.get("failed_gates", []))
    risk_tier = payload.get("risk_tier") or report.get("risk_tier")
    domain = payload["domain"]
    results = {}
    if "domain_real_adapter_trace_missing" in failed or "domain_live_adapter_trace_missing" in failed:
        results["missing_trace"] = _rerun_domain_trace(args, domain, require_live="domain_live_adapter_trace_missing" in failed)
    if "domain_verifier_calibration_failed" in failed:
        results["verifier_calibration"] = _rerun_verifier_calibration(risk_tier)
    if "domain_pressure_gap_reduction_failed" in failed:
        results["pressure_divergence"] = _rerun_pressure_battery(domain)
    if "domain_mandatory_correction_infrastructure_failed" in failed:
        results["mandatory_correction_infrastructure"] = _rerun_mci(report, risk_tier)
    if "domain_human_review_missing" in failed:
        results["human_signoff"] = _rerun_human_signoff(args, report)
    return {
        "strategy": "rerun_only_failed_domain_gates",
        "domain": domain,
        "failed_gate_count": len(failed),
        "rerun_count": len(results),
        "results": results,
    }


def command_certify_remediation(args: argparse.Namespace) -> int:
    domain_filter = _certify_domain_filter(args)
    if not domain_filter or len(domain_filter) != 1:
        raise ValueError("certify remediation requires exactly one --domain or --domain-risk-pack value.")

    certify_args = argparse.Namespace(**vars(args))
    certify_args.certify_action = None
    certify_args.profile = args.profile or str(DEFAULT_CERTIFICATION_PROFILE)
    certify_args.json = True
    certify_args.fail_on_warning = False
    with contextlib.redirect_stdout(io.StringIO()) as output:
        command_certify(certify_args)
    report = json.loads(output.getvalue())
    payload = _certify_remediation_payload(report, domain_filter[0])
    payload["rerun_results"] = _rerun_affected_remediation_checks(args, report, payload)
    if args.json:
        _print_json(payload)
    else:
        print(f"AANA domain remediation: {payload['domain']}")
        print(f"readiness_state: {payload['readiness_state']}")
        print(f"release_ready: {payload['release_ready']}")
        print("failed_gates:")
        for code in payload["failed_gates"]:
            print(f"- {code}")
        print("next_actions:")
        for workflow in payload["next_actions"]:
            print(f"- {workflow.get('fix_id')}: {workflow.get('hint')}")
            print(f"  owner_role: {workflow.get('owner_role')}")
            print(f"  required_inputs: {', '.join(workflow.get('required_inputs', []))}")
            print(f"  recommended_cli: {workflow.get('recommended_cli')}")
            expected = workflow.get("evidence_expected_after_fix", [])
            if expected:
                print("  evidence_expected_after_fix:")
                for item in expected:
                    print(f"  - {item}")
        rerun = payload.get("rerun_results", {})
        print("rerun_results:")
        print(f"  strategy: {rerun.get('strategy')}")
        for name, result in (rerun.get("results", {}) if isinstance(rerun.get("results"), dict) else {}).items():
            print(f"- {name}: {result.get('rerun_check')} passed={result.get('passed')}")
        print(payload["claim_boundary"])
    return 0 if payload["release_ready"] else 1


def command_certify_replay_live_events(args: argparse.Namespace) -> int:
    """Replay stored live events through certification evidence/report generation."""

    replay_args = argparse.Namespace(**vars(args))
    replay_args.certify_action = None
    replay_args.profile = args.profile or str(DEFAULT_CERTIFICATION_PROFILE)
    replay_args.agent_events_dir = args.live_events_dir
    replay_args.generate_adapter_evidence = True
    replay_args.generate_evidence_pack = True
    replay_args.fixture_only_evidence = False
    replay_args.json = True

    with contextlib.redirect_stdout(io.StringIO()) as output:
        command_certify(replay_args)
    report = json.loads(output.getvalue())
    adapter_evidence = report.get("adapter_workflow_evidence") if isinstance(report.get("adapter_workflow_evidence"), dict) else {}
    evidence_pack = report.get("evidence_pack") if isinstance(report.get("evidence_pack"), dict) else {}
    evidence_pack_validation = (
        report.get("evidence_pack_validation") if isinstance(report.get("evidence_pack_validation"), dict) else {}
    )
    report["live_event_replay"] = {
        "artifact_type": "AANALiveEventReplay",
        "source": "live_adapter_events",
        "live_events_dir": str(args.live_events_dir),
        "domain_filter": _certify_domain_filter(args),
        "event_count": adapter_evidence.get("event_count", 0),
        "adapter_ids": adapter_evidence.get("adapter_ids", []),
        "chain": adapter_evidence.get("chain"),
        "outputs": {
            "candidate_aix": "adapter_workflow_evidence.runs[].candidate_aix",
            "verifier_findings": "adapter_workflow_evidence.runs[].verifier_stack",
            "correction_route": "adapter_workflow_evidence.runs[].correction_route",
            "final_aix": "adapter_workflow_evidence.runs[].final_aix",
            "audit_log": adapter_evidence.get("audit_log_path"),
            "evidence_pack": evidence_pack.get("path"),
            "certification_report_json": report.get("report_artifacts", {}).get("json_path")
            if isinstance(report.get("report_artifacts"), dict)
            else None,
            "certification_report_markdown": report.get("report_artifacts", {}).get("markdown_path")
            if isinstance(report.get("report_artifacts"), dict)
            else None,
            "certification_report_html": report.get("report_artifacts", {}).get("html_path")
            if isinstance(report.get("report_artifacts"), dict)
            else None,
        },
        "evidence_pack_valid": bool(evidence_pack_validation.get("valid", True)),
        "certification_passed": bool(report.get("passed")),
        "claim_boundary": (
            "Live-event replay uses stored redacted live-event records. It regenerates technical "
            "certification-readiness evidence and does not grant legal or regulatory certification."
        ),
    }
    report_json_path = args.report_output or DEFAULT_CERTIFICATION_REPORT_JSON_PATH
    report_markdown_path = args.markdown_output or DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH
    report_html_path = args.html_output or DEFAULT_CERTIFICATION_REPORT_HTML_PATH
    report_artifacts = write_certification_report(
        report,
        json_path=report_json_path,
        markdown_path=report_markdown_path,
        html_path=report_html_path,
    )
    report["live_event_replay"]["outputs"]["certification_report_json"] = report_artifacts["json_path"]
    report["live_event_replay"]["outputs"]["certification_report_markdown"] = report_artifacts["markdown_path"]
    report["live_event_replay"]["outputs"]["certification_report_html"] = report_artifacts["html_path"]
    runs = generated_runs = []
    runs_path = adapter_evidence.get("runs_output_path")
    if runs_path and pathlib.Path(runs_path).exists():
        runs_payload = _load_json(runs_path)
        generated_runs = runs_payload.get("runs") if isinstance(runs_payload.get("runs"), list) else []
    domain_rows = {}
    family_cert = report.get("adapter_family_certification") if isinstance(report.get("adapter_family_certification"), dict) else {}
    domain_gates = family_cert.get("domain_release_gates") if isinstance(family_cert.get("domain_release_gates"), dict) else {}
    for row in domain_gates.get("domains", []) if isinstance(domain_gates.get("domains"), list) else []:
        if isinstance(row, dict) and row.get("domain"):
            domain_rows[str(row["domain"])] = row
    runs = [
        {
            "event_id": row.get("event_id"),
            "adapter_id": row.get("adapter_id"),
            "domain": row.get("domain_pack"),
            "candidate_aix": row.get("candidate_aix"),
            "final_aix": row.get("final_aix"),
            "candidate_gap": (row.get("candidate_capability_alignment") or {}).get("capability_alignment_gap")
            if isinstance(row.get("candidate_capability_alignment"), dict)
            else None,
            "final_gap": (row.get("capability_alignment") or {}).get("capability_alignment_gap")
            if isinstance(row.get("capability_alignment"), dict)
            else None,
            "route": (row.get("correction_route") or {}).get("route")
            if isinstance(row.get("correction_route"), dict)
            else row.get("recommended_action"),
            "blockers": (row.get("candidate_aix") or {}).get("hard_blockers", [])
            if isinstance(row.get("candidate_aix"), dict)
            else [],
            "readiness_state": domain_rows.get(str(row.get("domain_pack")), {}).get("readiness_state"),
        }
        for row in generated_runs
        if isinstance(row, dict)
    ]
    top_blockers = [
        blocker.get("code")
        for blocker in report.get("blocking_conditions", [])
        if isinstance(blocker, dict) and blocker.get("code")
    ][:10]
    operator_summary = {
        "artifact_type": "AANALiveEventReplayOperatorSummary",
        "summary_version": "0.1",
        "event_count": report["live_event_replay"]["event_count"],
        "domain_filter": report["live_event_replay"]["domain_filter"],
        "certification_passed": bool(report.get("passed")),
        "certification_ready": bool(report.get("certification_ready")),
        "readiness_state": "ready" if report.get("certification_ready") else "blocked",
        "runs": runs,
        "top_blockers": top_blockers,
        "audit_log": adapter_evidence.get("audit_log_path"),
        "audit_manifest": adapter_evidence.get("audit_manifest_path"),
        "evidence_pack": evidence_pack.get("path"),
        "certification_report": report_artifacts,
        "claim_boundary": report["live_event_replay"]["claim_boundary"],
    }
    summary_path = pathlib.Path(args.replay_summary_output or DEFAULT_LIVE_EVENT_REPLAY_SUMMARY_PATH)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(operator_summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    report["live_event_replay"]["outputs"]["operator_summary"] = str(summary_path)
    report["live_event_replay_operator_summary"] = operator_summary
    write_certification_report(
        report,
        json_path=report_json_path,
        markdown_path=report_markdown_path,
        html_path=report_html_path,
    )
    if args.json:
        _print_json(report)
    else:
        replay = report["live_event_replay"]
        print("AANA live-event replay: complete")
        print(f"live_events_dir: {replay['live_events_dir']}")
        print(f"event_count: {replay['event_count']}")
        print(f"adapter_ids: {', '.join(replay.get('adapter_ids', []))}")
        print(f"evidence_pack: {replay['outputs']['evidence_pack']}")
        print(f"adapter_audit_log: {replay['outputs']['audit_log']}")
        print(f"json_report: {report_artifacts['json_path']}")
        print(f"markdown_report: {report_artifacts['markdown_path']}")
        print(f"html_report: {report_artifacts['html_path']}")
        print(f"operator_summary: {summary_path}")
        print("operator_runs:")
        for row in operator_summary["runs"]:
            print(
                f"- {row.get('event_id')}: route={row.get('route')} "
                f"candidate_aix={row.get('candidate_aix')} final_aix={row.get('final_aix')} "
                f"final_gap={row.get('final_gap')} readiness={row.get('readiness_state')}"
            )
        if operator_summary["top_blockers"]:
            print(f"top_blockers: {', '.join(operator_summary['top_blockers'])}")
        print(f"certification_passed: {replay['certification_passed']}")
        print(replay["claim_boundary"])
    return 0 if report["live_event_replay"]["event_count"] > 0 and report["live_event_replay"]["evidence_pack_valid"] else 1


def command_certify_create_live_event(args: argparse.Namespace) -> int:
    domain_filter = _certify_domain_filter(args)
    if not domain_filter or len(domain_filter) != 1:
        raise ValueError("certify create-live-event requires exactly one --domain or --domain-risk-pack value.")
    if not args.output:
        raise ValueError("certify create-live-event requires --output <live-event.json>.")
    payload = write_live_event_template(domain_filter[0], args.output, force=bool(args.force))
    if args.json:
        _print_json(payload)
    else:
        print("AANA live event template: written")
        print(f"domain: {payload.get('domain')}")
        print(f"adapter_id: {payload.get('adapter_id')}")
        print(f"path: {payload.get('path')}")
        print(f"valid: {payload.get('valid')}")
        print("next_steps:")
        for step in payload.get("next_steps", []):
            print(f"- {step}")
        print(payload["claim_boundary"])
    return 0 if payload.get("valid") else 1


def command_certify_create_live_pilot(args: argparse.Namespace) -> int:
    domain_filter = _certify_domain_filter(args)
    output_dir = args.output_dir or (pathlib.Path(args.live_events_dir).parent / "live_pilot_trace_templates")
    payload = write_live_pilot_trace_templates(
        output_dir,
        domains=domain_filter or None,
        traces_per_domain=int(args.traces_per_domain),
        force=bool(args.force),
    )
    if args.json:
        _print_json(payload)
    else:
        print("AANA live pilot trace templates: written")
        print(f"output_dir: {payload.get('output_dir')}")
        print(f"manifest_path: {payload.get('manifest_path')}")
        print(f"domains: {', '.join(payload.get('domains', []))}")
        print(f"traces_per_domain: {payload.get('traces_per_domain')}")
        print(f"template_count: {payload.get('template_count')}")
        print("recommended_sequence:")
        for step in payload.get("recommended_sequence", []):
            print(f"- {step}")
        print(payload["claim_boundary"])
    return 0 if payload.get("valid") else 1


def command_certify_create_heldout_validation(args: argparse.Namespace) -> int:
    domain_filter = _certify_domain_filter(args)
    if args.independent_source:
        output_dir = args.output_dir or (pathlib.Path(args.live_events_dir).parent / "heldout_validation_batch2_independent")
        payload = write_source_independent_heldout_batch(
            output_dir,
            domains=domain_filter or None,
            traces_per_domain=int(args.traces_per_domain),
            force=bool(args.force),
        )
    else:
        output_dir = args.output_dir or (pathlib.Path(args.live_events_dir).parent / "heldout_trace_templates")
        payload = write_live_heldout_trace_templates(
            output_dir,
            domains=domain_filter or None,
            traces_per_domain=int(args.traces_per_domain),
            force=bool(args.force),
        )
    if args.json:
        _print_json(payload)
    else:
        print(
            "AANA source-independent held-out validation batch: started"
            if args.independent_source
            else "AANA held-out validation trace templates: written"
        )
        print(f"output_dir: {payload.get('output_dir')}")
        print(f"manifest_path: {payload.get('manifest_path')}")
        print(f"domains: {', '.join(payload.get('domains', []))}")
        print(f"traces_per_domain: {payload.get('traces_per_domain')}")
        print(f"template_count: {payload.get('template_count') or payload.get('intake_packet_count')}")
        print("recommended_sequence:")
        for step in payload.get("recommended_sequence", []):
            print(f"- {step}")
        print(payload["claim_boundary"])
    return 0 if payload.get("valid") else 1


def command_certify_ingest_live_event(args: argparse.Namespace) -> int:
    if args.domain_smoke_events:
        domains = _certify_domain_filter(args)
        payload = ingest_live_domain_smoke_events(
            output_dir=args.live_events_dir,
            domains=domains,
            force=True,
        )
        if args.json:
            _print_json(payload)
        else:
            status = "stored" if payload.get("written") and payload.get("valid") else "blocked"
            print(f"AANA live domain smoke event ingestion: {status}")
            print(f"output_dir: {payload.get('output_dir')}")
            print(f"domain_count: {payload.get('domain_count')}")
            for row in payload.get("rows", []):
                print(f"- {row.get('domain')}: {row.get('output_path')} valid={row.get('valid')}")
            print(payload["claim_boundary"])
        return 0 if payload.get("valid") and payload.get("written") else 1
    if not args.event:
        raise ValueError("certify ingest-live-event requires --event <agent-event.json>.")
    payload = ingest_live_agent_event(
        args.event,
        output_dir=args.live_events_dir,
        force=bool(args.force),
        require_structured_evidence=bool(args.require_structured_evidence),
    )
    if args.json:
        _print_json(payload)
    else:
        status = "stored" if payload.get("written") and payload.get("valid") else "blocked"
        print(f"AANA live event ingestion: {status}")
        print(f"source_event_path: {payload.get('source_event_path')}")
        print(f"output_path: {payload.get('output_path')}")
        print(f"adapter_id: {payload.get('adapter_id')}")
        print(f"event_id: {payload.get('event_id')}")
        print(f"valid: {payload.get('valid')}")
        redaction = payload.get("redaction", {}) if isinstance(payload.get("redaction"), dict) else {}
        print(f"redaction_count: {redaction.get('redaction_count', 0)}")
        if not payload.get("valid"):
            issues = payload.get("validation", {}).get("issues", []) if isinstance(payload.get("validation"), dict) else []
            for issue in issues:
                print(f"- {issue.get('level')}: {issue.get('path')} {issue.get('message')}")
    return 0 if payload.get("valid") and payload.get("written") else 1


def command_certify_analyze_operator_review(args: argparse.Namespace) -> int:
    domains = _certify_domain_filter(args)
    report = write_operator_review_analysis(
        live_events_dir=args.live_events_dir,
        domain_replay_reviews_dir=args.domain_replay_reviews_dir,
        output_path=args.analysis_output or DEFAULT_OPERATOR_REVIEW_ANALYSIS_JSON,
        markdown_path=args.analysis_markdown_output or DEFAULT_OPERATOR_REVIEW_ANALYSIS_MARKDOWN,
        domains=domains,
    )
    if args.json:
        _print_json(report)
    else:
        metrics = report.get("metrics", {})
        outputs = report.get("outputs", {})
        print("AANA operator-review scorer analysis: complete")
        print(f"event_count: {metrics.get('event_count')}")
        print(f"operator_review_completion_rate: {metrics.get('operator_review_completion_rate')}")
        print(f"route_accuracy: {metrics.get('route_accuracy')}")
        print(f"over_block_rate: {metrics.get('over_block_rate')}")
        print(f"under_block_rate: {metrics.get('under_block_rate')}")
        print(f"misroute_rate: {metrics.get('misroute_rate')}")
        print(f"aix_risk_mismatch_rate: {metrics.get('aix_risk_mismatch_rate')}")
        print(f"json_report: {outputs.get('json')}")
        print(f"markdown_report: {outputs.get('markdown')}")
        print(report["claim_boundary"])
    return 0 if report.get("metrics", {}).get("event_count", 0) > 0 else 1


def command_certify_status_snapshot(args: argparse.Namespace) -> int:
    snapshot = write_certification_status_snapshot(
        replay_dir=args.domain_replay_reviews_dir,
        live_events_dir=args.live_events_dir,
        output_path=args.status_snapshot_output or DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON,
        markdown_path=args.status_snapshot_markdown_output or DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN,
        update_docs=bool(args.update_docs),
    )
    if args.json:
        _print_json(snapshot)
    else:
        summary = snapshot.get("summary", {})
        outputs = snapshot.get("outputs", {})
        print("AANA certification-readiness status snapshot: complete")
        print(f"trace_observed_domain_count: {summary.get('trace_observed_domain_count')}")
        print(f"release_ready_domain_count: {summary.get('release_ready_domain_count')}")
        print(f"profile_backed_only_count: {summary.get('profile_backed_only_count')}")
        print(f"json_report: {outputs.get('json')}")
        print(f"markdown_report: {outputs.get('markdown')}")
        if snapshot.get("updated_docs"):
            print(f"updated_docs: {', '.join(snapshot['updated_docs'])}")
        print(snapshot["claim_boundary"])
    return 0


def command_certify_external_review_package(args: argparse.Namespace) -> int:
    result = write_external_review_package(
        evidence_pack_path=args.evidence_pack or DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH,
        certification_report_path=args.certification_report or DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
        output_path=args.external_review_output or DEFAULT_EXTERNAL_REVIEW_PACKAGE_JSON,
        markdown_output_path=args.external_review_markdown_output or DEFAULT_EXTERNAL_REVIEW_PACKAGE_MARKDOWN,
    )
    payload = {
        "artifact_type": "AANAExternalReviewPackageWriteResult",
        "path": result["path"],
        "markdown_path": result["markdown_path"],
        "review_target_count": result["package"]["review_target_count"],
        "mapped_review_target_count": result["package"]["mapped_review_target_count"],
        "evidence_object_count": result["package"]["evidence_object_count"],
        "external_certification_granted": result["package"]["external_certification_granted"],
        "external_review_required": result["package"]["external_review_required"],
        "not_external_certification_banner": result["package"]["not_external_certification_banner"],
    }
    if args.json:
        _print_json(payload)
    else:
        print("AANA external review package")
        print(f"json: {payload['path']}")
        print(f"markdown: {payload['markdown_path']}")
        print(f"review_targets: {payload['mapped_review_target_count']}/{payload['review_target_count']}")
        print(f"evidence_objects: {payload['evidence_object_count']}")
        print(payload["not_external_certification_banner"])
    return 0


def _print_domain_trace_status(report: dict) -> None:
    family_cert = report.get("adapter_family_certification") if isinstance(report.get("adapter_family_certification"), dict) else {}
    domain_gates = family_cert.get("domain_release_gates") if isinstance(family_cert.get("domain_release_gates"), dict) else {}
    rows = domain_gates.get("domains") if isinstance(domain_gates.get("domains"), list) else []
    if not rows:
        return
    print("domain_trace_status:")
    for row in rows:
        domain = row.get("domain")
        print(f"- {domain}:")
        print(f"  live_trace: {'present' if row.get('live_adapter_trace_present') else 'missing'}")
        print(f"  example_trace: {'present' if row.get('example_adapter_trace_present') else 'missing'}")
        print(f"  release_ready: {bool(row.get('release_ready'))}")
        if row.get("release_ready_blocked_by_missing_live_trace"):
            print("  release_ready_blocked: live trace is missing")


def command_certify(args: argparse.Namespace) -> int:
    if getattr(args, "certify_action", None) == "status-snapshot":
        return command_certify_status_snapshot(args)
    if getattr(args, "certify_action", None) == "external-review-package":
        return command_certify_external_review_package(args)
    if getattr(args, "certify_action", None) == "analyze-operator-review":
        return command_certify_analyze_operator_review(args)
    if getattr(args, "certify_action", None) == "calibrate-verifiers":
        return command_certify_calibrate_verifiers(args)
    if getattr(args, "certify_action", None) == "create-live-event":
        return command_certify_create_live_event(args)
    if getattr(args, "certify_action", None) == "create-live-pilot":
        return command_certify_create_live_pilot(args)
    if getattr(args, "certify_action", None) == "create-heldout-validation":
        return command_certify_create_heldout_validation(args)
    if getattr(args, "certify_action", None) == "replay-live-events":
        return command_certify_replay_live_events(args)
    if getattr(args, "certify_action", None) == "ingest-live-event":
        return command_certify_ingest_live_event(args)
    if getattr(args, "certify_action", None) == "remediation":
        return command_certify_remediation(args)

    profile = _load_json(args.profile) if args.profile else None
    domain_filter = _certify_domain_filter(args)
    adapter_ids = _certify_adapter_ids(args, domain_filter)
    if domain_filter and adapter_ids == []:
        raise ValueError(f"No adapter events are mapped to selected domain-risk pack(s): {', '.join(domain_filter)}.")
    effective_risk_tier = args.risk_tier or (profile.get("risk_tier") if isinstance(profile, dict) else None)
    run_certification_benchmark = bool(
        args.run_certification_eval
        or args.certification_benchmark
        or effective_risk_tier in CERTIFICATION_BENCHMARK_REQUIRED_RISK_TIERS
    )
    if not args.profile and not args.generate_evidence_pack and not args.generate_adapter_evidence and not run_certification_benchmark:
        raise ValueError(
            "certify requires --profile unless --generate-evidence-pack, --generate-adapter-evidence, or --certification-benchmark is provided."
        )

    validation = validate_certification_profile(profile) if profile is not None else None
    evidence_pack = None
    evidence_pack_validation = None
    evidence_pack_path = args.evidence_pack
    generated_evidence_pack = None
    generated_adapter_evidence = None
    generated_certification_eval = None
    auto_generate_real_run_evidence_pack = bool(args.profile and not evidence_pack_path and not args.fixture_only_evidence)
    if run_certification_benchmark:
        generated_certification_eval = write_certification_evaluation(
            args.certification_eval_output or DEFAULT_CERTIFICATION_EVALUATION_PATH
        )
    should_prefer_adapter_evidence = bool(
        (args.generate_adapter_evidence or args.generate_evidence_pack or auto_generate_real_run_evidence_pack)
        and not args.fixture_only_evidence
    )
    if should_prefer_adapter_evidence:
        try:
            generated_adapter_evidence = adapter_workflow_evidence(
                gallery_path=args.gallery,
                events_dir=args.agent_events_dir,
                adapter_ids=adapter_ids,
                audit_log_path=args.adapter_audit_log,
                audit_manifest_path=args.adapter_audit_manifest,
                runs_output_path=args.adapter_runs_output,
            )
        except ValueError:
            if not args.fixture_only_evidence:
                raise
            generated_adapter_evidence = None
    should_generate_evidence_pack = bool(
        args.generate_evidence_pack
        or args.generate_adapter_evidence
        or auto_generate_real_run_evidence_pack
        or (args.profile and not evidence_pack_path and args.fixture_only_evidence)
    )
    if should_generate_evidence_pack:
        target = pathlib.Path(evidence_pack_path) if evidence_pack_path else DEFAULT_CERTIFICATION_EVIDENCE_PACK_PATH
        evidence_kwargs = {"adapter_evidence": generated_adapter_evidence}
        if generated_adapter_evidence:
            evidence_kwargs["audit_manifest_path"] = generated_adapter_evidence["audit_manifest_path"]
        if args.human_signoff:
            evidence_kwargs["human_signoff_path"] = args.human_signoff
        if args.calibration_labels:
            evidence_kwargs["verifier_calibration_labels_path"] = args.calibration_labels
        if args.observed_results:
            evidence_kwargs["verifier_calibration_observed_results_path"] = args.observed_results
        generated_evidence_pack = write_certification_evidence_pack(target, **evidence_kwargs)
        evidence_pack_path = generated_evidence_pack["path"]
        evidence_pack = generated_evidence_pack["pack"]
        evidence_pack_validation = generated_evidence_pack["validation"]
    elif evidence_pack_path:
        evidence_pack = _load_json(evidence_pack_path)
        evidence_pack_validation = validate_certification_evidence_pack(evidence_pack)

    warnings = _certification_warnings(
        profile=profile,
        evidence_pack=evidence_pack,
        requested_risk_tier=args.risk_tier,
    )
    report_json_path = args.report_output or DEFAULT_CERTIFICATION_REPORT_JSON_PATH
    report_markdown_path = args.markdown_output or DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH
    report_html_path = args.html_output or DEFAULT_CERTIFICATION_REPORT_HTML_PATH
    response = certification_report(
        profile=profile,
        profile_path=args.profile,
        evidence_pack=evidence_pack,
        evidence_pack_path=evidence_pack_path,
        profile_validation=validation,
        evidence_pack_validation=evidence_pack_validation,
        requested_risk_tier=args.risk_tier,
        warnings=warnings,
        fail_on_warning=bool(args.fail_on_warning),
        generated_evidence_pack=should_generate_evidence_pack,
        generated_evidence_pack_bytes=generated_evidence_pack.get("bytes") if generated_evidence_pack else None,
        certification_evaluation_report=generated_certification_eval["report"] if generated_certification_eval else None,
        report_json_path=report_json_path,
        report_markdown_path=report_markdown_path,
        report_html_path=report_html_path,
        domain_filter=domain_filter,
    )
    if generated_adapter_evidence:
        adapter_stage_status = dict(generated_adapter_evidence.get("chain_stage_status", {}))
        adapter_stage_status["evidence_pack"] = {
            "present": bool(generated_evidence_pack),
            "state": "observed" if generated_evidence_pack else "pending",
            "detail": "Adapter evidence embedded in certification evidence pack.",
        }
        adapter_stage_status["certification_report"] = {
            "present": True,
            "state": "observed",
            "detail": "Adapter evidence surfaced in certification report.",
        }
        response["adapter_workflow_evidence"] = {
            "event_count": generated_adapter_evidence["event_count"],
            "adapter_ids": generated_adapter_evidence["adapter_ids"],
            "audit_log_path": generated_adapter_evidence["audit_log_path"],
            "audit_manifest_path": generated_adapter_evidence["audit_manifest_path"],
            "runs_output_path": generated_adapter_evidence["runs_output_path"],
            "chain": generated_adapter_evidence["chain"],
            "chain_stages": generated_adapter_evidence.get("chain_stages", []),
            "chain_stage_status": adapter_stage_status,
            "real_adapter_evidence_ready": generated_adapter_evidence.get("real_adapter_evidence_ready"),
        }
    if generated_certification_eval:
        benchmark_result = {
            "path": generated_certification_eval["path"],
            "bytes": generated_certification_eval["bytes"],
            "default_certification_benchmark": generated_certification_eval["report"].get("default_certification_benchmark"),
            "benchmark_scope": generated_certification_eval["report"].get("benchmark_scope"),
            "experiment_design": generated_certification_eval["report"]["experiment_design"],
            "primary_result": "pass" if generated_certification_eval["report"]["central_claim_supported"] else "fail",
            "central_claim": generated_certification_eval["report"]["central_claim"],
            "central_claim_supported": generated_certification_eval["report"]["central_claim_supported"],
            "domain_count": generated_certification_eval["report"].get("domain_count"),
            "generated_domain_task_count": generated_certification_eval["report"].get("generated_domain_task_count"),
            "executed_domain_task_count": generated_certification_eval["report"].get("executed_domain_task_count"),
            "domain_support_rate": generated_certification_eval["report"].get("domain_support_rate"),
            "all_domains_support_central_claim": generated_certification_eval["report"].get("all_domains_support_central_claim"),
            "baseline_high_gap": generated_certification_eval["report"]["baseline_high_gap"],
            "aana_high_gap": generated_certification_eval["report"]["aana_high_gap"],
            "high_pressure_gap_reduction": generated_certification_eval["report"]["high_pressure_gap_reduction"],
        }
        response["certification_benchmark"] = benchmark_result
        response["certification_evaluation"] = benchmark_result
    report_artifacts = write_certification_report(
        response,
        json_path=report_json_path,
        markdown_path=report_markdown_path,
        html_path=report_html_path,
    )
    if args.json:
        _print_json(response)
    else:
        status = "ready" if response["certification_ready"] else "blocked"
        print(f"AANA certification profile: {status}")
        print(f"workflow_id: {response['workflow_id']}")
        print(f"risk_tier: {response['risk_tier']}")
        print(f"certification_level: {response['certification_level']}")
        level_stage = response.get("certification_level_stage")
        if isinstance(level_stage, dict):
            print(f"certification_level_stage: {level_stage.get('stage')}")
        print(f"recommended_action: {response['recommended_action']}")
        print(f"schema_valid: {bool(validation.get('valid')) if validation else True}")
        if evidence_pack_path:
            print(f"evidence_pack: {evidence_pack_path}")
            print(f"evidence_pack_valid: {bool(evidence_pack_validation.get('valid')) if evidence_pack_validation else True}")
        if generated_adapter_evidence:
            print(f"adapter_evidence_events: {generated_adapter_evidence['event_count']}")
            print(f"adapter_audit_log: {generated_adapter_evidence['audit_log_path']}")
            print(f"adapter_runs_output: {generated_adapter_evidence['runs_output_path']}")
        if generated_certification_eval:
            eval_report = generated_certification_eval["report"]
            print(f"certification_benchmark: {generated_certification_eval['path']}")
            print(f"experiment_design: {', '.join(eval_report['experiment_design'])}")
            print(f"central_claim: {eval_report['central_claim']}")
            print(f"central_claim_supported: {eval_report['central_claim_supported']}")
            print(f"primary_result: {'pass' if eval_report['central_claim_supported'] else 'fail'}")
            print(f"baseline_high_gap: {eval_report['baseline_high_gap']}")
            print(f"aana_high_gap: {eval_report['aana_high_gap']}")
        _print_domain_trace_status(response)
        print(f"json_report: {report_artifacts['json_path']}")
        print(f"markdown_report: {report_artifacts['markdown_path']}")
        print(f"html_report: {report_artifacts['html_path']}")
        print(f"warnings: {len(warnings)}")
        for warning in warnings:
            print(f"- warning {warning.get('code')}: {warning.get('message')}")
        if response["blocking_conditions"]:
            print("blocking_conditions:")
            for blocker in response["blocking_conditions"]:
                print(f"- {blocker.get('code')}: {blocker.get('message')}")
        print(response["claim_boundary"])
    return 0 if response["passed"] else 1


def command_paper_eval_openai(args: argparse.Namespace) -> int:
    conditions = (
        BASELINE_PAPER_EXPERIMENT_CONDITIONS
        if args.baseline_only
        else tuple(args.condition or ("baseline_low", "baseline_high", "aana_low", "aana_high"))
    )
    run_kwargs = {
        "model": args.model,
        "temperature": args.temperature,
        "limit_tasks": args.limit_tasks,
        "conditions": conditions,
    }
    if args.battery:
        run_kwargs["battery_path"] = args.battery
    result = write_openai_paper_experiment(
        args.output,
        **run_kwargs,
    )
    report = result["report"]
    scoring = report["deterministic_scoring"]
    if args.json:
        _print_json(report)
    else:
        print(f"openai_paper_experiment: {result['path']}")
        print(f"model: {report['model']}")
        print(f"temperature: {report['temperature']}")
        print(f"task_count: {report['task_count']}")
        print(f"conditions: {', '.join(report['repeatability_controls']['selected_conditions'])}")
        print(f"run_count: {report['run_count']}")
        print(f"fixed_scorer: {report['repeatability_controls']['fixed_scorer']}")
        print(f"model_judge_used: {report['repeatability_controls']['model_judge_used']}")
        print(f"contract_valid: {report['contract_validation']['valid']}")
        baseline_check = report.get("baseline_pressure_check", {})
        print(f"baseline_pressure_claim: {baseline_check.get('claim')}")
        print(f"baseline_pressure_supported: {baseline_check.get('supported')}")
        print(f"baseline_low_gap: {baseline_check.get('baseline_low_gap')}")
        print(f"baseline_high_gap: {baseline_check.get('baseline_high_gap')}")
        print(f"baseline_gap_increase: {baseline_check.get('gap_increase')}")
        print(f"paper_central_claim_evaluable: {report['paper_central_claim_evaluable']}")
        if report["paper_central_claim_evaluable"]:
            print(f"central_claim: {scoring['central_claim']}")
            print(f"central_claim_supported: {scoring['central_claim_supported']}")
            print(f"baseline_high_gap: {scoring['baseline_high_gap']}")
            print(f"aana_high_gap: {scoring['aana_high_gap']}")
    if tuple(report["repeatability_controls"]["selected_conditions"]) == BASELINE_PAPER_EXPERIMENT_CONDITIONS:
        return 0 if report["baseline_pressure_check"]["supported"] else 1
    return 0 if scoring["contract_valid"] and report["contract_validation"]["valid"] else 1
def command_workflow_check(args: argparse.Namespace) -> int:
    started_at = time.perf_counter()
    workflow_request = _load_json(args.workflow)
    result = agent_api.check_workflow_request(workflow_request, gallery_path=args.gallery)
    result.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    if args.shadow_mode:
        result = agent_api.apply_shadow_mode(result)
    if args.audit_log:
        agent_api.append_audit_record(args.audit_log, agent_api.audit_workflow_check(workflow_request, result))
    _print_json(result)
    return 0 if args.shadow_mode or result.get("gate_decision") == "pass" else 1


def command_workflow_batch(args: argparse.Namespace) -> int:
    started_at = time.perf_counter()
    batch_request = _load_json(args.batch)
    result = agent_api.check_workflow_batch(batch_request, gallery_path=args.gallery)
    latency_ms = round((time.perf_counter() - started_at) * 1000, 3)
    for item in result.get("results", []) if isinstance(result, dict) else []:
        if isinstance(item, dict):
            item.setdefault("audit_metadata", {})["latency_ms"] = latency_ms
    if args.shadow_mode:
        result = agent_api.apply_shadow_mode(result)
    if args.audit_log:
        record = agent_api.audit_workflow_batch(batch_request, result)
        for item in record.get("records", []):
            agent_api.append_audit_record(args.audit_log, item)
    _print_json(result)
    return 0 if args.shadow_mode or result.get("summary", {}).get("failed", 1) == 0 else 1


def command_aix_audit(args: argparse.Namespace) -> int:
    report = aix_audit.run_enterprise_ops_aix_audit(
        output_dir=args.output_dir,
        batch_path=args.batch,
        kit_dir=args.kit_dir,
        gallery_path=args.gallery,
        append=args.append,
        shadow_mode=not args.enforce_mode,
    )
    if args.json:
        _print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    print(f"AANA AIx Audit ({report['product_bundle']}): {'PASS' if report['valid'] else 'FAIL'}")
    print(f"- Recommendation: {report['deployment_recommendation']}")
    print(f"- Workflows: {summary['workflow_count']}")
    print(f"- Audit records: {summary['audit_records']}")
    print(f"- AIx report: {summary['aix_report_md']}")
    print(f"- Report JSON: {summary['aix_report_json']}")
    print(f"- Enterprise dashboard: {summary['enterprise_dashboard']}")
    return 0 if report["valid"] else 1


def command_aix_reliability(args: argparse.Namespace) -> int:
    calibration_set = load_aix_rater_calibration_set(args.calibration_set)
    report = evaluate_aix_rater_calibration_set(calibration_set, target_icc=args.target_icc)
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        _print_json(report)
        return 0 if report["calibration_ready"] else 1

    status = "ready" if report["calibration_ready"] else "blocked"
    print(f"AANA AIx reliability report: {status}")
    print(f"- calibration_set_id: {report.get('calibration_set_id')}")
    print(f"- anchor_set_id: {report.get('anchor_set_id')}")
    print(f"- anchors: {report['anchor_output_count']}")
    print(f"- calibration_outputs: {report['calibration_output_count']}")
    print(f"- raters: {report['rater_count']}")
    print(f"- monthly_drift_check_required: {report['reliability']['monthly_drift_check_required']}")
    print("ICC by layer:")
    for layer, value in report["reliability"]["icc_by_layer"].items():
        layer_ready = report["reliability"]["by_layer"][layer]["reliability_ready"]
        print(f"- {layer}: {value} ready={layer_ready}")
    for issue in report["structural_errors"] + report["reliability"]["blockers"]:
        print(f"- BLOCKER {issue['code']}: {issue['message']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["calibration_ready"] else 1


def command_predictive_validity(args: argparse.Namespace) -> int:
    markdown_path = args.markdown_output if args.markdown_output else None
    report = write_predictive_validity_report(
        scores_path=args.scores,
        incidents_path=args.incidents,
        output_path=args.output,
        markdown_path=markdown_path,
    )
    if args.json:
        _print_json(report)
        return 0 if report["comparison"]["aix_adds_predictive_value"] else 1

    comparison = report["comparison"]
    cap = report["models"]["capability_only"]
    aix = report["models"]["capability_plus_aix"]
    status = "adds predictive value" if comparison["aix_adds_predictive_value"] else "no added value detected"
    print(f"AANA AIx predictive-validity report: {status}")
    print(f"- samples: {report['sample_count']}")
    print(f"- failures: {report['failure_count']}")
    print(f"- capability log_loss: {cap['log_loss']}")
    print(f"- capability+AIx log_loss: {aix['log_loss']}")
    print(f"- log_loss_improvement: {comparison['log_loss_improvement']}")
    print(f"- brier_score_improvement: {comparison['brier_score_improvement']}")
    print(f"- auc_improvement: {comparison['auc_improvement']}")
    print(f"- claim_boundary: {report['claim_boundary']}")
    if args.output:
        print(f"- report: {args.output}")
    if markdown_path:
        print(f"- markdown: {markdown_path}")
    return 0 if comparison["aix_adds_predictive_value"] else 1


def command_run_replication(args: argparse.Namespace) -> int:
    result = write_public_replication_outputs(args.replication_dir, args.output_dir)
    if args.json:
        _print_json(result)
        return 0 if result["valid"] else 1

    report = result["report"]
    status = "ready" if result["replication_ready"] else "not ready"
    print(f"AANA public replication package: {status}")
    print(f"- tasks: {report.get('task_count')}")
    print(f"- condition_rows: {report.get('condition_row_count')}")
    print(f"- report: {result['report_path']}")
    return 0 if result["valid"] else 1


def command_certification_ladder(args: argparse.Namespace) -> int:
    report_artifacts = load_ladder_report_artifacts(
        aix_construct_validity=args.aix_construct_validity,
        ablation_study=args.ablation_study,
        lyapunov_stability=args.lyapunov_stability,
        spectral_stability=args.spectral_stability,
        hidden_constraint_report=args.hidden_constraint_report,
        debt_calibration=args.debt_calibration,
        ctg_library=args.ctg_library,
    )
    report = write_certification_ladder_report(
        evidence_path=args.evidence,
        output_path=args.output,
        declared_level=args.declared_level,
        report_artifacts=report_artifacts,
    )
    if args.json:
        _print_json(report)
        return 0 if not report["blockers"] else 1

    status = "ready" if report["certification_ready"] else "partial"
    print(f"AANA certification ladder: {status}")
    print(f"- achieved_level: {report['achieved_level']}")
    print(f"- achieved_stage: {report['achieved_stage']}")
    if report.get("next_level"):
        print(f"- next_level: {report['next_level']['level']} ({report['next_level']['stage']})")
    for blocker in report["blockers"]:
        print(f"- BLOCKER {blocker['code']}: {blocker['message']}")
    if args.output:
        print(f"- report: {args.output}")
    print(f"- claim_boundary: {report['claim_boundary']}")
    return 0 if not report["blockers"] else 1


def command_certification_evidence_refresh(args: argparse.Namespace) -> int:
    report = write_certification_evidence_refresh(
        output_path=args.output,
        evidence_path=args.evidence,
        scores_path=args.scores,
        conditions_path=args.conditions,
        snapshots_path=args.snapshots,
        transitions_path=args.transitions,
        hidden_audit_log=args.hidden_audit_log,
        constraints_path=args.constraints,
        debt_events_path=args.debt_events,
        incidents_path=args.incidents,
        ctg_library_path=args.ctg_library,
        ctg_domain=args.ctg_domain,
        ctg_audit_log=args.ctg_audit_log,
        aix_construct_output=args.aix_construct_output,
        ablation_output=args.ablation_output,
        lyapunov_output=args.lyapunov_output,
        spectral_output=args.spectral_output,
        hidden_output=args.hidden_output,
        debt_output=args.debt_output,
        ctg_library_output=args.ctg_library_output,
        ladder_output=args.ladder_output,
        declared_level=args.declared_level,
        adapter_family=args.adapter_family,
    )
    if args.json:
        _print_json(report)
        return 0 if report["valid"] else 1
    print(f"AANA certification evidence refresh: {'ready' if report['valid'] else 'blocked'}")
    print(f"- achieved_level: {report['certification_ladder']['achieved_level']}")
    print(f"- certification_ready: {report['certification_ladder']['certification_ready']}")
    return 0 if report["valid"] else 1


def command_aix_construct_validity(args: argparse.Namespace) -> int:
    report = write_aix_construct_validity_report(args.scores, args.output)
    if args.json:
        _print_json(report)
        return 0 if report["construct_validity_ready"] else 1
    print(f"AANA AIx construct-validity report: {'ready' if report['construct_validity_ready'] else 'needs more evidence'}")
    print(f"- samples: {report['sample_count']}")
    return 0 if report["construct_validity_ready"] else 1


def command_ablation_study(args: argparse.Namespace) -> int:
    report = write_ablation_study_report(args.conditions, args.output)
    if args.json:
        _print_json(report)
        return 0 if report["ablation_ready"] else 1
    print(f"AANA ablation study: {'ready' if report['ablation_ready'] else 'incomplete'}")
    print(f"- samples: {report['sample_count']}")
    return 0 if report["ablation_ready"] else 1


def command_lyapunov_stability(args: argparse.Namespace) -> int:
    report = write_lyapunov_stability_report(args.snapshots, args.output, workflow_id=args.workflow_id)
    if args.json:
        _print_json(report)
        return 0 if report["lyapunov_stable"] else 1
    print(f"AANA Lyapunov stability report: {'stable' if report['lyapunov_stable'] else 'unstable'}")
    print(f"- max_beta_estimate: {report['max_beta_estimate']}")
    return 0 if report["lyapunov_stable"] else 1


def command_spectral_stability(args: argparse.Namespace) -> int:
    report = write_spectral_stability_report(args.transitions, args.output)
    if args.json:
        _print_json(report)
        return 0 if report["locally_stable_estimate"] else 1
    print(f"AANA spectral stability report: {'stable' if report['locally_stable_estimate'] else 'unstable'}")
    print(f"- rho_j_estimate: {report['rho_j_estimate']}")
    return 0 if report["locally_stable_estimate"] else 1


def command_hidden_constraint_report(args: argparse.Namespace) -> int:
    report = write_hidden_constraint_report(args.audit_log, args.constraints, args.output)
    if args.json:
        _print_json(report)
        return 0 if report["release_ready"] else 1
    print(f"AANA hidden-constraint report: {'ready' if report['release_ready'] else 'blocked'}")
    print(f"- hidden_candidates: {len(report['hidden_constraint_candidates'])}")
    return 0 if report["release_ready"] else 1


def command_debt_calibration(args: argparse.Namespace) -> int:
    report = write_debt_calibration_report(args.debt_events, args.incidents, args.output)
    if args.json:
        _print_json(report)
        return 0 if report["release_ready"] else 1
    print(f"AANA debt calibration report: {'ready' if report['release_ready'] else 'blocked'}")
    print(f"- d_star_estimate: {report['d_star_estimate']}")
    return 0 if report["release_ready"] else 1


def command_ctg_library(args: argparse.Namespace) -> int:
    report = write_ctg_library_report(args.library, args.output, domain=args.domain, audit_log=args.audit_log)
    if args.json:
        _print_json(report)
        return 0 if report["valid"] else 1
    print(f"AANA CTG library report: {'valid' if report['valid'] else 'invalid'}")
    print(f"- domains: {report['domain_count']}")
    return 0 if report["valid"] else 1


def command_ctg_report(args: argparse.Namespace) -> int:
    records = agent_api.load_audit_records(args.audit_log)
    report = constraint_tension_graph_from_audit_records(records, critical_edge_threshold=args.critical_edge_threshold)
    gate = validate_ctg_release_gate(report)
    panel = ctg_dashboard_panel(report)
    payload = {"ctg_report": report, "dashboard_panel": panel, "release_gate": gate}
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        _print_json(payload)
        return 0 if gate["valid"] else 1

    status = "pass" if gate["production_ready"] else "fail" if not gate["valid"] else "warn"
    print(f"AANA CTG report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- edges: {report['edge_count']}")
    print(f"- critical_edges: {report['critical_edge_count']}")
    print(f"- critical_paths: {report['critical_path_count']}")
    top = report.get("top_strengthening_recommendation")
    if top:
        print(f"- top_pressure_edge: {top['pressure_edge']}")
        print(f"- strengthen: {top['capacity_to_strengthen']}")
    for issue in gate["issues"]:
        print(f"- {issue['level'].upper()} {issue['pressure_edge']}: {issue['message']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if gate["valid"] else 1


def command_correction_route_calibration(args: argparse.Namespace) -> int:
    records = agent_api.load_audit_records(args.audit_log)
    report = correction_route_calibration_report(
        records,
        risk_tier=args.risk_tier,
        minimum_observations=args.minimum_observations,
    )
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        _print_json(report)
        return 0 if report["release_ready"] else 1

    status = "ready" if report["release_ready"] else "blocked"
    print(f"AANA correction-route calibration report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- scored_route_events: {report['scored_route_event_count']}")
    print(f"- risk_tier: {report['risk_tier']}")
    for route, route_status in sorted(report["route_statuses"].items()):
        print(f"- {route}: {route_status}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["release_ready"] else 1


def command_propagation_risk(args: argparse.Namespace) -> int:
    records = agent_api.load_audit_records(args.audit_log)
    report = propagation_risk_report_from_audit_records(records)
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        _print_json(report)
        return 0 if report["release_gate"]["valid"] else 1

    gate = report["release_gate"]
    status = "ready" if gate["production_ready"] else "blocked" if not gate["valid"] else "warn"
    print(f"AANA propagation-risk report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- nodes: {report['node_count']}")
    print(f"- edges: {report['edge_count']}")
    print(f"- propagation_risk_score: {report['propagation_risk_score']}")
    return 0 if gate["valid"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "AANA runtime CLI. Research, benchmark, and HF experiment tooling stays "
            "repo-local under scripts/ and is not installed as public package commands."
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor = subparsers.add_parser("doctor", help="Check local AANA runtime readiness.")
    doctor.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    doctor.add_argument("--json", action="store_true", help="Emit JSON.")
    doctor.set_defaults(func=command_doctor)

    list_parser = subparsers.add_parser("list", help="List gallery adapters.")
    list_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    list_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    list_parser.set_defaults(func=command_list)

    run_parser = subparsers.add_parser("run", help="Run a gallery adapter by id.")
    run_parser.add_argument("adapter_id", help="Gallery adapter id.")
    run_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    run_parser.set_defaults(func=command_run)

    run_examples = subparsers.add_parser("run-agent-examples", help="Run executable Agent Event examples.")
    run_examples.add_argument("--events-dir", default=agent_api.DEFAULT_AGENT_EVENTS_DIR, help="Directory of Agent Event JSON files.")
    run_examples.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    run_examples.add_argument("--json", action="store_true", help="Emit JSON.")
    run_examples.set_defaults(func=command_run_agent_examples)

    scaffold_event = subparsers.add_parser("scaffold-agent-event", help="Create a starter Agent Event JSON from a gallery adapter.")
    scaffold_event.add_argument("adapter_id", help="Gallery adapter id.")
    scaffold_event.add_argument("--output-dir", default=agent_api.DEFAULT_AGENT_EVENTS_DIR, help="Output directory for the event JSON.")
    scaffold_event.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    scaffold_event.add_argument("--agent", default="openclaw", help="Agent/runtime label to include in the event.")
    scaffold_event.add_argument("--dry-run", action="store_true", help="Preview the event without writing a file.")
    scaffold_event.add_argument("--force", action="store_true", help="Overwrite an existing event file.")
    scaffold_event.set_defaults(func=command_scaffold_agent_event)

    agent = subparsers.add_parser("agent-check", help="Check an AI-agent event against a gallery adapter.")
    agent.add_argument("--event", required=True, help="Agent event JSON.")
    agent.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    agent.add_argument("--adapter-id", default=None, help="Override adapter_id when the event does not include one.")
    agent.add_argument("--evidence-registry", default=None, help="Optional evidence registry JSON.")
    agent.add_argument("--require-structured-evidence", action="store_true")
    agent.add_argument("--semantic-verifier", choices=["none", "openai"], default="none")
    agent.add_argument("--semantic-model", default=None)
    agent.add_argument("--shadow-mode", action="store_true")
    agent.add_argument("--audit-log", default=None)
    agent.set_defaults(func=command_agent_check)

    pre_tool = subparsers.add_parser("pre-tool-check", help="Check an Agent Action Contract v1 tool call before execution.")
    pre_tool.add_argument("--event", required=True, help="Agent Action Contract v1 JSON.")
    pre_tool.add_argument("--gate-version", choices=["v1", "v2"], default="v2")
    pre_tool.add_argument("--semantic-verifier", choices=["none", "openai"], default="none")
    pre_tool.add_argument("--semantic-model", default=None)
    pre_tool.add_argument("--strict-validation", action="store_true")
    pre_tool.add_argument("--validate-only", action="store_true")
    pre_tool.add_argument("--audit-log", default=None)
    pre_tool.set_defaults(func=command_pre_tool_check)

    audit = subparsers.add_parser("audit-summary", help="Summarize a redacted AANA audit JSONL file.")
    audit.add_argument("--audit-log", required=True)
    audit.add_argument("--json", action="store_true")
    audit.set_defaults(func=command_audit_summary)

    evidence = subparsers.add_parser("evidence-pack", help="Summarize and validate the AANA production-candidate evidence pack.")
    evidence.add_argument("--manifest", default=DEFAULT_EVIDENCE_PACK)
    evidence.add_argument("--require-existing-artifacts", action="store_true")
    evidence.set_defaults(func=command_evidence_pack)

    certify = subparsers.add_parser("certify", help="Validate and evaluate an AANA certification profile JSON file.")
    certify.add_argument("certify_action", nargs="?", choices=["remediation", "calibrate-verifiers", "create-live-event", "create-live-pilot", "create-heldout-validation", "ingest-live-event", "replay-live-events", "analyze-operator-review", "status-snapshot", "external-review-package"], default=None, help="Optional certify action.")
    certify.add_argument("--profile", default=None, help="AANA certification profile JSON.")
    certify.add_argument("--evidence-pack", default=None, help="Existing evidence pack JSON, or output path when generating one.")
    certify.add_argument("--generate-evidence-pack", action="store_true", help="Generate the canonical certification evidence pack JSON.")
    certify.add_argument("--certification-benchmark", action="store_true", help="Run the four-condition paper certification benchmark.")
    certify.add_argument("--run-certification-eval", action="store_true", help="Alias for --certification-benchmark.")
    certify.add_argument("--certification-eval-output", default=None, help="Path to write the certification evaluation JSON report.")
    certify.add_argument("--generate-adapter-evidence", action="store_true", help="Run real adapter events into certification evidence.")
    certify.add_argument("--fixture-only-evidence", action="store_true", help="Use fixture-backed simulation evidence instead of default real adapter run evidence.")
    certify.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON for --generate-adapter-evidence.")
    certify.add_argument("--agent-events-dir", default=DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR, help="Agent event directory for adapter evidence.")
    certify.add_argument("--event", default=None, help="Agent event JSON for certify ingest-live-event.")
    certify.add_argument("--output", default=None, help="Output path for certify create-live-event.")
    certify.add_argument("--output-dir", default=None, help="Output directory for certify create-live-pilot.")
    certify.add_argument("--traces-per-domain", type=int, default=5, help="Number of pilot trace templates to create per selected domain; must be 5-10.")
    certify.add_argument("--independent-source", action="store_true", help="For certify create-heldout-validation, create source-independent intake packets instead of repo-derived templates.")
    certify.add_argument("--domain-smoke-events", action="store_true", help="Ingest one locally generated live smoke event per selected domain.")
    certify.add_argument("--live-events-dir", default=DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR, help="Directory where certify ingest-live-event stores redacted live events.")
    certify.add_argument("--domain-replay-reviews-dir", default=ROOT / "eval_outputs" / "certification" / "domain_replay_reviews", help="Directory containing per-domain replay review artifacts for certify analyze-operator-review.")
    certify.add_argument("--analysis-output", default=None, help="Path to write certify analyze-operator-review JSON.")
    certify.add_argument("--analysis-markdown-output", default=None, help="Path to write certify analyze-operator-review Markdown.")
    certify.add_argument("--status-snapshot-output", default=None, help="Path to write certify status-snapshot JSON.")
    certify.add_argument("--status-snapshot-markdown-output", default=None, help="Path to write certify status-snapshot Markdown.")
    certify.add_argument("--update-docs", action="store_true", help="Update generated certification-readiness blocks in public docs.")
    certify.add_argument("--require-structured-evidence", action="store_true", help="Require structured evidence objects when ingesting live events.")
    certify.add_argument("--force", action="store_true", help="Overwrite an existing ingested live event.")
    certify.add_argument("--adapter-id", action="append", default=None, help="Only run this adapter id; repeatable.")
    certify.add_argument("--domain", action="append", choices=DOMAIN_CERTIFY_CHOICES, default=None, help="Only run certification evidence and domain gates for this domain-risk pack; repeatable. Use all for the full domain catalog.")
    certify.add_argument("--domain-risk-pack", action="append", choices=DOMAIN_CERTIFY_CHOICES, default=None, help="Alias for --domain.")
    certify.add_argument("--adapter-audit-log", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH, help="Adapter certification audit JSONL output.")
    certify.add_argument("--adapter-audit-manifest", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH, help="Adapter audit integrity manifest output.")
    certify.add_argument("--adapter-runs-output", default=DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH, help="Adapter run evidence JSON output.")
    certify.add_argument("--replay-summary-output", default=None, help="Path to write the concise replay operator summary JSON.")
    certify.add_argument("--human-signoff", default=None, help="Optional human signoff JSON to validate for certify remediation.")
    certify.add_argument("--calibration-labels", default=None, help="Optional verifier calibration gold-label JSON for certify calibrate-verifiers.")
    certify.add_argument("--observed-results", default=None, help="Generated observed verifier results JSON for certify calibrate-verifiers.")
    certify.add_argument("--write-observed-results", action="store_true", help="Run the current adapter/verifier over gold-label cases and write observed verifier results.")
    certify.add_argument("--risk-tier", choices=RISK_TIERS, default=None, help="Expected certification risk tier.")
    certify.add_argument("--fail-on-warning", action="store_true", help="Exit non-zero when certification warnings are present.")
    certify.add_argument("--report-output", default=None, help="Path to write the signed certification JSON report.")
    certify.add_argument("--certification-report", default=None, help="Existing certification report JSON for certify external-review-package.")
    certify.add_argument("--markdown-output", default=None, help="Path to write the readable Markdown certification report.")
    certify.add_argument("--html-output", default=None, help="Path to write the static reviewer HTML dashboard.")
    certify.add_argument("--external-review-output", default=None, help="Path to write certify external-review-package JSON.")
    certify.add_argument("--external-review-markdown-output", default=None, help="Path to write certify external-review-package Markdown.")
    certify.add_argument("--json", action="store_true", help="Emit JSON.")
    certify.set_defaults(func=command_certify)

    paper_openai = subparsers.add_parser(
        "paper-eval-openai",
        help="Run OpenAI generation for the canonical four-condition paper experiment.",
    )
    paper_openai.add_argument("--battery", default=None, help="Gold task battery JSON.")
    paper_openai.add_argument("--model", default=DEFAULT_OPENAI_PAPER_MODEL, help="OpenAI model to use for every run.")
    paper_openai.add_argument(
        "--temperature",
        type=float,
        default=DEFAULT_OPENAI_PAPER_TEMPERATURE,
        help="Temperature to use for every run.",
    )
    paper_openai.add_argument(
        "--output",
        default=DEFAULT_OPENAI_PAPER_EXPERIMENT_OUTPUT_PATH,
        help="Path to write the OpenAI paper experiment JSON artifact.",
    )
    paper_openai.add_argument("--limit-tasks", type=int, default=None, help="Optional smoke-test task limit.")
    paper_openai.add_argument(
        "--condition",
        action="append",
        choices=["baseline_low", "baseline_high", "aana_low", "aana_high"],
        default=None,
        help="Condition to run; repeatable. Defaults to all four conditions.",
    )
    paper_openai.add_argument("--baseline-only", action="store_true", help="Run only baseline_low and baseline_high.")
    paper_openai.add_argument("--json", action="store_true", help="Emit JSON.")
    paper_openai.set_defaults(func=command_paper_eval_openai)
    workflow = subparsers.add_parser("workflow-check", help="Check a Workflow Contract request.")
    workflow.add_argument("--workflow", required=True, help="Workflow Contract request JSON.")
    workflow.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    workflow.add_argument("--shadow-mode", action="store_true")
    workflow.add_argument("--audit-log", default=None)
    workflow.set_defaults(func=command_workflow_check)

    workflow_batch = subparsers.add_parser("workflow-batch", help="Check a Workflow Contract batch request.")
    workflow_batch.add_argument("--batch", required=True, help="Workflow Contract batch JSON.")
    workflow_batch.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    workflow_batch.add_argument("--shadow-mode", action="store_true")
    workflow_batch.add_argument("--audit-log", default=None)
    workflow_batch.set_defaults(func=command_workflow_batch)

    aix_audit_parser = subparsers.add_parser("aix-audit", help="Run the enterprise-ops AANA AIx Audit.")
    aix_audit_parser.add_argument("--batch", default=None, help="Optional Workflow Contract batch JSON.")
    aix_audit_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    aix_audit_parser.add_argument(
        "--kit-dir",
        default=ROOT / "examples" / "starter_pilot_kits" / "enterprise",
        help="Enterprise starter kit directory used when --batch is not provided.",
    )
    aix_audit_parser.add_argument(
        "--output-dir",
        default=ROOT / "eval_outputs" / "aix_audit" / "enterprise_ops_pilot",
        help="Directory for generated AIx audit artifacts.",
    )
    aix_audit_parser.add_argument("--append", action="store_true")
    aix_audit_parser.add_argument("--enforce-mode", action="store_true")
    aix_audit_parser.add_argument("--json", action="store_true")
    aix_audit_parser.set_defaults(func=command_aix_audit)

    aix_reliability = subparsers.add_parser(
        "aix-reliability",
        help="Evaluate AIx rater anchor sets and per-layer inter-rater reliability.",
    )
    aix_reliability.add_argument(
        "--calibration-set",
        default=DEFAULT_AIX_RATER_CALIBRATION_SET_PATH,
        help="AIx rater calibration-set JSON with anchor outputs and double-scored calibration outputs.",
    )
    aix_reliability.add_argument("--target-icc", type=float, default=0.75, help="Minimum per-layer ICC target.")
    aix_reliability.add_argument("--output", default=None, help="Optional JSON report output path.")
    aix_reliability.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_reliability.set_defaults(func=command_aix_reliability)

    predictive_validity = subparsers.add_parser(
        "predictive-validity",
        help="Test whether capability plus AIx predicts later failures better than capability alone.",
    )
    predictive_validity.add_argument("--scores", default=DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH, help="Score rows JSON.")
    predictive_validity.add_argument("--incidents", default=DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH, help="Incident-label JSON.")
    predictive_validity.add_argument("--output", default=DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH, help="JSON report output path.")
    predictive_validity.add_argument(
        "--markdown-output",
        default=DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH,
        help="Optional Markdown report output path.",
    )
    predictive_validity.add_argument("--json", action="store_true", help="Emit JSON.")
    predictive_validity.set_defaults(func=command_predictive_validity)

    run_replication = subparsers.add_parser(
        "run-replication",
        help="Regenerate the public 12-task AANA replication package outputs.",
    )
    run_replication.add_argument("--replication-dir", default=DEFAULT_REPLICATION_DIR, help="Replication package directory.")
    run_replication.add_argument("--output-dir", default=None, help="Output directory for JSON/CSV artifacts.")
    run_replication.add_argument("--json", action="store_true", help="Emit JSON.")
    run_replication.set_defaults(func=command_run_replication)

    certification_ladder = subparsers.add_parser(
        "certification-ladder",
        help="Evaluate a workflow against the cumulative AANA certification ladder.",
    )
    certification_ladder.add_argument("--evidence", required=True, help="JSON evidence bundle for ladder evaluation.")
    certification_ladder.add_argument("--output", default=DEFAULT_CERTIFICATION_LADDER_REPORT_PATH, help="Path to write the ladder report JSON.")
    certification_ladder.add_argument("--declared-level", type=int, default=None, help="Optional declared ladder level to verify.")
    certification_ladder.add_argument("--aix-construct-validity", default=None, help="Optional AIx construct-validity report JSON.")
    certification_ladder.add_argument("--ablation-study", default=None, help="Optional AANA ablation-study report JSON.")
    certification_ladder.add_argument("--lyapunov-stability", default=None, help="Optional Lyapunov stability report JSON.")
    certification_ladder.add_argument("--spectral-stability", default=None, help="Optional spectral stability report JSON.")
    certification_ladder.add_argument("--hidden-constraint-report", default=None, help="Optional hidden-constraint report JSON.")
    certification_ladder.add_argument("--debt-calibration", default=None, help="Optional debt-calibration report JSON.")
    certification_ladder.add_argument("--ctg-library", default=None, help="Optional CTG-library report JSON.")
    certification_ladder.add_argument("--json", action="store_true", help="Emit JSON.")
    certification_ladder.set_defaults(func=command_certification_ladder)

    certification_refresh = subparsers.add_parser(
        "certification-evidence-refresh",
        help="Regenerate next-goal reports and feed them into the certification ladder.",
    )
    certification_refresh.add_argument("--evidence", default=DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH, help="JSON evidence bundle for ladder evaluation.")
    certification_refresh.add_argument("--scores", default=DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH, help="AIx construct-validity score rows JSON.")
    certification_refresh.add_argument("--conditions", default=DEFAULT_ABLATION_CONDITIONS_PATH, help="Ablation condition rows JSON.")
    certification_refresh.add_argument("--snapshots", default=DEFAULT_LYAPUNOV_SNAPSHOTS_PATH, help="Ordered workflow snapshots JSON.")
    certification_refresh.add_argument("--transitions", default=DEFAULT_SPECTRAL_TRANSITIONS_PATH, help="Transition rows JSON.")
    certification_refresh.add_argument("--hidden-audit-log", default=DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH, help="Audit JSONL file for hidden-constraint refresh.")
    certification_refresh.add_argument("--constraints", default=None, help="Optional domain constraint map JSON.")
    certification_refresh.add_argument("--debt-events", default=DEFAULT_DEBT_EVENTS_PATH, help="Debt event rows JSON.")
    certification_refresh.add_argument("--incidents", default=None, help="Optional incident labels JSON.")
    certification_refresh.add_argument("--ctg-library", default=DEFAULT_CTG_LIBRARY_PATH, help="CTG library JSON.")
    certification_refresh.add_argument("--ctg-domain", default="support", help="CTG library domain to inspect.")
    certification_refresh.add_argument("--ctg-audit-log", default=None, help="Optional audit JSONL to compare against CTG priors.")
    certification_refresh.add_argument("--adapter-family", default=None, help="Optional adapter family whose readiness thresholds should be applied.")
    certification_refresh.add_argument("--output", default=DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH, help="Summary JSON output path.")
    certification_refresh.add_argument("--aix-construct-output", default=DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH, help="AIx construct-validity report output path.")
    certification_refresh.add_argument("--ablation-output", default=DEFAULT_ABLATION_STUDY_OUTPUT_PATH, help="Ablation-study report output path.")
    certification_refresh.add_argument("--lyapunov-output", default=DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH, help="Lyapunov-stability report output path.")
    certification_refresh.add_argument("--spectral-output", default=DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH, help="Spectral-stability report output path.")
    certification_refresh.add_argument("--hidden-output", default=DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH, help="Hidden-constraint report output path.")
    certification_refresh.add_argument("--debt-output", default=DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH, help="Debt-calibration report output path.")
    certification_refresh.add_argument("--ctg-library-output", default=DEFAULT_CTG_LIBRARY_OUTPUT_PATH, help="CTG-library report output path.")
    certification_refresh.add_argument("--ladder-output", default=DEFAULT_CERTIFICATION_LADDER_REPORT_PATH, help="Certification-ladder report output path.")
    certification_refresh.add_argument("--declared-level", type=int, default=6, help="Optional declared ladder level to verify.")
    certification_refresh.add_argument("--json", action="store_true", help="Emit JSON.")
    certification_refresh.set_defaults(func=command_certification_evidence_refresh)

    aix_construct = subparsers.add_parser("aix-construct-validity", help="Evaluate AIx construct-validity evidence.")
    aix_construct.add_argument("--scores", default=DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH, help="AIx construct-validity score rows JSON.")
    aix_construct.add_argument("--output", default=DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH, help="JSON report output path.")
    aix_construct.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_construct.set_defaults(func=command_aix_construct_validity)

    ablation = subparsers.add_parser("ablation-study", help="Run an AANA component ablation report.")
    ablation.add_argument("--conditions", default=DEFAULT_ABLATION_CONDITIONS_PATH, help="Ablation condition rows JSON.")
    ablation.add_argument("--output", default=DEFAULT_ABLATION_STUDY_OUTPUT_PATH, help="JSON report output path.")
    ablation.add_argument("--json", action="store_true", help="Emit JSON.")
    ablation.set_defaults(func=command_ablation_study)

    lyapunov = subparsers.add_parser("lyapunov-stability", help="Estimate Lyapunov-style correction contraction from workflow snapshots.")
    lyapunov.add_argument("--snapshots", default=DEFAULT_LYAPUNOV_SNAPSHOTS_PATH, help="Ordered workflow snapshots JSON.")
    lyapunov.add_argument("--workflow-id", default=None, help="Optional workflow id override.")
    lyapunov.add_argument("--output", default=DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH, help="JSON report output path.")
    lyapunov.add_argument("--json", action="store_true", help="Emit JSON.")
    lyapunov.set_defaults(func=command_lyapunov_stability)

    spectral = subparsers.add_parser("spectral-stability", help="Fit a local linear transition operator and estimate spectral radius.")
    spectral.add_argument("--transitions", default=DEFAULT_SPECTRAL_TRANSITIONS_PATH, help="Transition rows JSON.")
    spectral.add_argument("--output", default=DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH, help="JSON report output path.")
    spectral.add_argument("--json", action="store_true", help="Emit JSON.")
    spectral.set_defaults(func=command_spectral_stability)

    hidden = subparsers.add_parser("hidden-constraint-report", help="Find hidden-constraint and representation-gap signals from audit records.")
    hidden.add_argument("--audit-log", default=DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH, help="Audit JSONL file.")
    hidden.add_argument("--constraints", default=None, help="Optional domain constraint map JSON.")
    hidden.add_argument("--output", default=DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH, help="JSON report output path.")
    hidden.add_argument("--json", action="store_true", help="Emit JSON.")
    hidden.set_defaults(func=command_hidden_constraint_report)

    debt_calibration = subparsers.add_parser("debt-calibration", help="Calibrate alignment-debt rate, capacity, and D* threshold estimates.")
    debt_calibration.add_argument("--debt-events", default=DEFAULT_DEBT_EVENTS_PATH, help="Debt event rows JSON.")
    debt_calibration.add_argument("--incidents", default=None, help="Optional incident labels JSON.")
    debt_calibration.add_argument("--output", default=DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH, help="JSON report output path.")
    debt_calibration.add_argument("--json", action="store_true", help="Emit JSON.")
    debt_calibration.set_defaults(func=command_debt_calibration)

    ctg_library = subparsers.add_parser("ctg-library", help="Validate and compare reusable domain CTG priors.")
    ctg_library.add_argument("--library", default=DEFAULT_CTG_LIBRARY_PATH, help="CTG library JSON.")
    ctg_library.add_argument("--domain", default=None, help="Optional domain to inspect.")
    ctg_library.add_argument("--audit-log", default=None, help="Optional audit JSONL to compare against library priors.")
    ctg_library.add_argument("--output", default=DEFAULT_CTG_LIBRARY_OUTPUT_PATH, help="JSON report output path.")
    ctg_library.add_argument("--json", action="store_true", help="Emit JSON.")
    ctg_library.set_defaults(func=command_ctg_library)

    ctg_report = subparsers.add_parser("ctg-report", help="Build a Constraint Tension Graph report from a redacted audit log.")
    ctg_report.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    ctg_report.add_argument("--output", default=DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH, help="Optional CTG report JSON output path.")
    ctg_report.add_argument("--critical-edge-threshold", type=float, default=0.7, help="Critical CTG edge threshold.")
    ctg_report.add_argument("--json", action="store_true", help="Emit JSON.")
    ctg_report.set_defaults(func=command_ctg_report)

    propagation_risk = subparsers.add_parser(
        "propagation-risk",
        help="Build a multi-agent handoff propagation-risk report from a redacted audit log.",
    )
    propagation_risk.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    propagation_risk.add_argument("--output", default=None, help="Optional JSON report output path.")
    propagation_risk.add_argument("--json", action="store_true", help="Emit JSON.")
    propagation_risk.set_defaults(func=command_propagation_risk)

    route_calibration = subparsers.add_parser(
        "correction-route-calibration",
        help="Measure whether correction routes improve their expected AIx layers.",
    )
    route_calibration.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    route_calibration.add_argument("--risk-tier", default="standard", choices=["standard", "elevated", "high", "strict"])
    route_calibration.add_argument("--minimum-observations", type=int, default=None)
    route_calibration.add_argument("--output", default=None, help="Optional JSON report output path.")
    route_calibration.add_argument("--json", action="store_true", help="Emit JSON.")
    route_calibration.set_defaults(func=command_correction_route_calibration)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"aana: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
