"""Runtime-focused command line interface for the public AANA package."""

from __future__ import annotations

import argparse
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
from eval_pipeline.certification_evaluation_runner import (
    DEFAULT_CERTIFICATION_EVALUATION_PATH,
    write_certification_evaluation,
)
from eval_pipeline.certification_adapter_evidence import (
    DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH,
    DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH,
    DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH,
    DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR,
    adapter_workflow_evidence,
)
from eval_pipeline.certification_profile import RISK_TIERS, validate_certification_profile
from eval_pipeline.certification_report import (
    DEFAULT_CERTIFICATION_REPORT_HTML_PATH,
    DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
    DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH,
    certification_report,
    write_certification_report,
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
PUBLIC_ARCHITECTURE_CLAIM = "AANA is a pre-action control layer for AI agents: agents propose actions, AANA checks evidence/auth/risk, and tools execute only when the route is accept."
CERTIFICATION_BENCHMARK_REQUIRED_RISK_TIERS = {"high", "strict"}


def _check_status(name: str, status: str, message: str, details: dict | None = None) -> dict:
    return {
        "name": name,
        "status": status,
        "message": message,
        "details": details or {},
    }


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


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


def command_certify(args: argparse.Namespace) -> int:
    profile = _load_json(args.profile) if args.profile else None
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
                adapter_ids=args.adapter_id,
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
    certify.add_argument("--adapter-id", action="append", default=None, help="Only run this adapter id; repeatable.")
    certify.add_argument("--adapter-audit-log", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH, help="Adapter certification audit JSONL output.")
    certify.add_argument("--adapter-audit-manifest", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH, help="Adapter audit integrity manifest output.")
    certify.add_argument("--adapter-runs-output", default=DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH, help="Adapter run evidence JSON output.")
    certify.add_argument("--risk-tier", choices=RISK_TIERS, default=None, help="Expected certification risk tier.")
    certify.add_argument("--fail-on-warning", action="store_true", help="Exit non-zero when certification warnings are present.")
    certify.add_argument("--report-output", default=None, help="Path to write the signed certification JSON report.")
    certify.add_argument("--markdown-output", default=None, help="Path to write the readable Markdown certification report.")
    certify.add_argument("--html-output", default=None, help="Path to write the static reviewer HTML dashboard.")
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
