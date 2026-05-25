"""Runtime-focused command line interface for the public AANA package."""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

from aana.sdk import architecture_decision, with_architecture_decision
from eval_pipeline import agent_api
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
from eval_pipeline.semantic_verifier import build_semantic_verifier


ROOT = pathlib.Path.cwd()
DEFAULT_GALLERY = ROOT / "examples" / "adapter_gallery.json"
DEFAULT_EVIDENCE_PACK = ROOT / "examples" / "production_candidate_evidence_pack.json"
PUBLIC_ARCHITECTURE_CLAIM = "AANA is a pre-action control layer for AI agents: agents propose actions, AANA checks evidence/auth/risk, and tools execute only when the route is accept."
CERTIFICATION_BENCHMARK_REQUIRED_RISK_TIERS = {"high", "strict"}


def _print_json(data: object) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _load_json(path: str | pathlib.Path) -> dict:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"{path} must contain a JSON object.")
    return payload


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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "AANA runtime CLI. Research, benchmark, and HF experiment tooling stays "
            "repo-local under scripts/ and is not installed as public package commands."
        )
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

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
