#!/usr/bin/env python
"""Small command hub for trying and extending AANA adapters."""

# ruff: noqa: E402

import argparse
import contextlib
import io
import importlib
import json
import os
import pathlib
import platform
import subprocess
import sys
import time


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts" / "adapters"))
sys.path.insert(0, str(ROOT / "scripts" / "validation"))
sys.path.insert(0, str(ROOT))

import new_adapter
import run_adapter
from eval_pipeline import adapter_gallery_validation as validate_adapter_gallery
from eval_pipeline import adapter_validation as validate_adapter
from eval_pipeline import (
    civic_family,
    common,
    contract_freeze,
    croissant_evidence,
    dataperf_dynabench_audit,
    bundle_certification,
    certification_ladder,
    certification_profile,
    durable_audit_storage,
    enterprise_family,
    enterprise_connector_readiness,
    enterprise_live_connectors,
    enterprise_support_demo,
    evidence_integrations,
    live_monitoring,
    medperf_aix,
    mlcommons_aix,
    mlcommons_endpoint_sidecar,
    mlcflow_aana_step,
    personal_family,
    pilot_certification,
    production,
    production_candidate_check,
    production_candidate_profile,
    production_certification,
    public_replication,
    runtime_human_review,
    support_aix_calibration,
    workflow_aix,
    aix_rater_calibration_set,
    aix_predictive_validity,
    aix_audit,
    aix_construct_validity,
    ablation_study,
    lyapunov_stability,
    spectral_stability,
    hidden_constraint_report,
    debt_calibration,
    ctg_library,
    certification_evidence_refresh,
)
from eval_pipeline import agent_api
constraint_tension_graph_module = importlib.import_module("eval_pipeline.constraint_tension_graph")
alignment_debt_module = importlib.import_module("eval_pipeline.alignment_debt")
correction_route_module = importlib.import_module("eval_pipeline.correction_operator_registry")
propagation_graph_module = importlib.import_module("eval_pipeline.propagation_graph")
aix_construct_validity = importlib.import_module("eval_pipeline.aix_construct_validity")
ablation_study = importlib.import_module("eval_pipeline.ablation_study")
lyapunov_stability = importlib.import_module("eval_pipeline.lyapunov_stability")
spectral_stability = importlib.import_module("eval_pipeline.spectral_stability")
hidden_constraint_report = importlib.import_module("eval_pipeline.hidden_constraint_report")
debt_calibration = importlib.import_module("eval_pipeline.debt_calibration")
ctg_library = importlib.import_module("eval_pipeline.ctg_library")
certification_evidence_refresh = importlib.import_module("eval_pipeline.certification_evidence_refresh")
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
    write_source_independent_heldout_batch,
    write_live_heldout_trace_templates,
    write_live_event_template,
    write_live_pilot_trace_templates,
)
from eval_pipeline.operator_review_analysis import (
    DEFAULT_DOMAIN_FAILURE_ANALYSIS_DIRNAME,
    DEFAULT_OPERATOR_REVIEW_ANALYSIS_JSON,
    DEFAULT_OPERATOR_REVIEW_ANALYSIS_MARKDOWN,
    write_operator_review_analysis,
)
from eval_pipeline.certification_status_snapshot import (
    DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON,
    DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN,
    write_certification_status_snapshot,
)
from eval_pipeline.certification_policy_freeze import (
    DEFAULT_POLICY_FREEZE_PATH,
    verify_certification_policy_freeze,
    write_certification_policy_freeze,
)
from eval_pipeline.certification_report import (
    DEFAULT_CERTIFICATION_REPORT_HTML_PATH,
    DEFAULT_CERTIFICATION_REPORT_JSON_PATH,
    DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH,
    certification_report as build_certification_report,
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
from eval_pipeline.production_candidate_evidence_pack import (
    load_manifest as load_evidence_pack_manifest,
    validate_production_candidate_evidence_pack,
)
from eval_pipeline.pre_tool_call_gate import gate_pre_tool_call, gate_pre_tool_call_v2, validate_event as validate_tool_precheck_event
from eval_pipeline.semantic_verifier import build_semantic_verifier
from aana.sdk import architecture_decision, with_architecture_decision


DEFAULT_GALLERY = ROOT / "examples" / "adapter_gallery.json"
DEFAULT_EVIDENCE_PACK = ROOT / "examples" / "production_candidate_evidence_pack.json"
DEFAULT_CERTIFICATION_PROFILE = ROOT / "examples" / "certification" / "high_risk_agent_workflow.json"
DEFAULT_DOMAIN_VERIFIER_CALIBRATION_DIR = ROOT / "examples" / "certification" / "verifier_calibration"
DEFAULT_LIVE_EVENT_REPLAY_SUMMARY_PATH = ROOT / "eval_outputs" / "certification" / "live_event_replay_summary.json"
CLI_CONTRACT_VERSION = "0.1"
EXIT_OK = 0
EXIT_VALIDATION = 1
EXIT_USAGE = 2
EXIT_CODE_CONTRACT = {
    str(EXIT_OK): "Command completed successfully.",
    str(EXIT_VALIDATION): "The command ran and found validation, gate, release, or policy failures.",
    str(EXIT_USAGE): "The command could not run because inputs, paths, JSON, or arguments were invalid.",
}
DOMAIN_CERTIFY_CHOICES = ["all", *DOMAIN_PACK_ORDER]
READ_FILE_ARGS_BY_COMMAND = {
    "run-file": ["adapter", "candidate_file"],
    "agent-check": ["event", "evidence_registry"],
    "pre-tool-check": ["event"],
    "evidence-pack": ["manifest"],
    "workflow-check": ["workflow", "evidence_registry"],
    "workflow-batch": ["batch", "evidence_registry"],
    "validate-workflow": ["workflow"],
    "validate-workflow-batch": ["batch"],
    "validate-evidence-registry": ["evidence_registry"],
    "evidence-integrations": ["evidence_registry", "mock_fixtures"],
    "validate-workflow-evidence": ["workflow", "evidence_registry"],
    "validate-event": ["event", "evidence_registry"],
    "audit-validate": ["audit_log"],
    "audit-summary": ["audit_log"],
    "audit-metrics": ["audit_log"],
    "alignment-debt": ["audit_log"],
    "audit-drift": ["audit_log", "baseline_metrics"],
    "audit-reviewer-report": ["audit_log", "metrics", "drift_report", "manifest"],
    "audit-manifest": ["audit_log", "previous_manifest"],
    "audit-verify": ["manifest"],
    "certify": ["profile"],
    "human-review-export": ["audit_log"],
    "live-monitoring": ["audit_log"],
    "durable-audit-storage": [],
    "aix-audit": ["batch", "gallery"],
    "aix-reliability": ["calibration_set"],
    "predictive-validity": ["scores", "incidents"],
    "run-replication": [],
    "certification-ladder": [
        "evidence",
        "aix_construct_validity",
        "ablation_study",
        "lyapunov_stability",
        "spectral_stability",
        "hidden_constraint_report",
        "debt_calibration",
        "ctg_library",
    ],
    "certification-evidence-refresh": [
        "evidence",
        "scores",
        "conditions",
        "snapshots",
        "transitions",
        "hidden_audit_log",
        "constraints",
        "debt_events",
        "incidents",
        "ctg_library",
        "ctg_audit_log",
    ],
    "aix-construct-validity": ["scores"],
    "ablation-study": ["conditions"],
    "lyapunov-stability": ["snapshots"],
    "spectral-stability": ["transitions"],
    "hidden-constraint-report": ["audit_log", "constraints"],
    "debt-calibration": ["debt_events", "incidents"],
    "ctg-library": ["library", "audit_log"],
    "ctg-report": ["audit_log"],
    "propagation-risk": ["audit_log"],
    "correction-route-calibration": ["audit_log"],
    "enterprise-connectors": [],
    "enterprise-live-connectors": ["config"],
    "enterprise-support-demo": ["gallery"],
    "production-candidate-profile": ["profile"],
    "production-candidate-check": ["profile"],
    "mlcommons-aix-report": ["results"],
    "croissant-evidence-import": ["metadata"],
    "medperf-aix-profile": [],
    "mlcommons-endpoint-sidecar": [],
    "mlcflow-aana-step": ["results"],
    "dataperf-dynabench-audit": ["metadata", "benchmark"],
    "production-preflight": ["deployment_manifest", "evidence_registry", "observability_policy"],
    "pilot-certify": ["gallery", "evidence_registry"],
    "certify-bundle": ["gallery", "evidence_registry", "mock_fixtures", "certification_policy"],
    "enterprise-certify": ["gallery", "evidence_registry", "mock_fixtures", "certification_policy"],
    "personal-certify": ["gallery", "evidence_registry", "mock_fixtures", "certification_policy"],
    "civic-certify": ["gallery", "evidence_registry", "mock_fixtures", "certification_policy"],
    "production-certify": [
        "certification_policy",
        "deployment_manifest",
        "governance_policy",
        "evidence_registry",
        "observability_policy",
        "audit_log",
        "external_evidence",
    ],
    "contract-freeze": ["gallery", "evidence_registry"],
    "validate-deployment": ["deployment_manifest"],
    "validate-governance": ["governance_policy"],
    "validate-observability": ["observability_policy"],
    "release-check": [
        "deployment_manifest",
        "governance_policy",
        "evidence_registry",
        "observability_policy",
        "audit_log",
        "lyapunov_report",
        "spectral_report",
        "hidden_constraint_report",
        "debt_calibration_report",
        "ctg_library_report",
    ],
    "validate-adapter": ["adapter"],
}
READ_DIR_ARGS_BY_COMMAND = {
    "run-agent-examples": ["events_dir"],
}


class CliError(RuntimeError):
    def __init__(self, message, exit_code=EXIT_USAGE, details=None):
        super().__init__(message)
        self.exit_code = exit_code
        self.details = details or {}


def load_gallery(path=DEFAULT_GALLERY):
    return validate_adapter_gallery.load_gallery(path)


def gallery_entries(gallery):
    return gallery.get("adapters", []) if isinstance(gallery.get("adapters"), list) else []


def find_entry(gallery, adapter_id):
    for entry in gallery_entries(gallery):
        if entry.get("id") == adapter_id:
            return entry
    available = ", ".join(entry.get("id", "") for entry in gallery_entries(gallery))
    raise ValueError(f"Unknown adapter id: {adapter_id}. Available adapters: {available}.")


def print_json(data):
    print(json.dumps(data, indent=2, ensure_ascii=False))


def canonical_domain(value):
    if not value:
        return None
    normalized = DOMAIN_PACK_ALIASES.get(value, value)
    return normalized if normalized in DOMAIN_PACK_ORDER else None


def certify_domain_filter(args):
    requested = []
    for value in [*(args.domain or []), *(args.domain_risk_pack or [])]:
        if value == "all":
            return None
        domain = canonical_domain(value)
        if domain is None:
            raise ValueError(f"Unknown domain-risk pack: {value}.")
        requested.append(domain)
    return sorted(set(requested)) or None


def affected_domains_from_failure_reports(failure_analysis_dir, selected_domains=None):
    path = pathlib.Path(failure_analysis_dir)
    selected = set(selected_domains or [])
    affected = []
    if not path.exists():
        return affected
    for report_path in sorted(path.glob("*_failure_analysis.json")):
        try:
            report = agent_api.load_json_file(report_path)
        except (OSError, json.JSONDecodeError):
            continue
        domain = canonical_domain(str(report.get("domain") or ""))
        if not domain:
            continue
        if selected and domain not in selected:
            continue
        failure_count = report.get("failure_event_count")
        failure_classes = report.get("failure_class_counts")
        has_failures = (
            isinstance(failure_count, int)
            and failure_count > 0
        ) or (
            isinstance(failure_classes, dict)
            and any(isinstance(count, int) and count > 0 for count in failure_classes.values())
        )
        if has_failures:
            affected.append(domain)
    return sorted(set(affected))


def adapter_ids_for_domains(domains):
    if not domains:
        return []
    selected = set(domains)
    return sorted(adapter_id for adapter_id, domain in DOMAIN_PACK_ADAPTER_MAPPING.items() if domain in selected)


def certify_adapter_ids(args, domains):
    explicit = list(args.adapter_id or [])
    domain_adapter_ids = adapter_ids_for_domains(domains)
    if explicit and domain_adapter_ids:
        return sorted(set(explicit) & set(domain_adapter_ids))
    return explicit or domain_adapter_ids or None


def cli_command_matrix():
    return [
        {
            "command": "list",
            "category": "discovery",
            "json_output": True,
            "reads": ["--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py list --json",
        },
        {
            "command": "aix-tuning",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py aix-tuning --json",
        },
        {
            "command": "support-aix-calibration",
            "category": "readiness",
            "json_output": True,
            "reads": ["--support-fixtures", "--calibration-fixtures"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py support-aix-calibration --json",
        },
        {
            "command": "aix-reliability",
            "category": "readiness",
            "json_output": True,
            "reads": ["--calibration-set"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py aix-reliability --json",
        },
        {
            "command": "predictive-validity",
            "category": "readiness",
            "json_output": True,
            "reads": ["--scores", "--incidents"],
            "writes": ["--output", "--markdown-output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py predictive-validity --json",
        },
        {
            "command": "run-replication",
            "category": "readiness",
            "json_output": True,
            "reads": ["--replication-dir"],
            "writes": ["--output-dir"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py run-replication --json",
        },
        {
            "command": "certification-ladder",
            "category": "readiness",
            "json_output": True,
            "reads": [
                "--evidence",
                "--aix-construct-validity",
                "--ablation-study",
                "--lyapunov-stability",
                "--spectral-stability",
                "--hidden-constraint-report",
                "--debt-calibration",
                "--ctg-library",
            ],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py certification-ladder --evidence eval_outputs/certification/ladder-evidence.json --aix-construct-validity eval_outputs/aix_construct_validity.json --json",
        },
        {
            "command": "certification-evidence-refresh",
            "category": "readiness",
            "json_output": True,
            "reads": [
                "--evidence",
                "--scores",
                "--conditions",
                "--snapshots",
                "--transitions",
                "--hidden-audit-log",
                "--constraints",
                "--debt-events",
                "--incidents",
                "--ctg-library",
                "--ctg-audit-log",
                "--adapter-family",
            ],
            "writes": [
                "--output",
                "--aix-construct-output",
                "--ablation-output",
                "--lyapunov-output",
                "--spectral-output",
                "--hidden-output",
                "--debt-output",
                "--ctg-library-output",
                "--ladder-output",
            ],
            "dry_run": False,
            "example": "python scripts/aana_cli.py certification-evidence-refresh --json",
        },
        {
            "command": "aix-construct-validity",
            "category": "readiness",
            "json_output": True,
            "reads": ["--scores"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py aix-construct-validity --json",
        },
        {
            "command": "ablation-study",
            "category": "readiness",
            "json_output": True,
            "reads": ["--conditions"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py ablation-study --json",
        },
        {
            "command": "lyapunov-stability",
            "category": "readiness",
            "json_output": True,
            "reads": ["--snapshots"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py lyapunov-stability --json",
        },
        {
            "command": "spectral-stability",
            "category": "readiness",
            "json_output": True,
            "reads": ["--transitions"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py spectral-stability --json",
        },
        {
            "command": "hidden-constraint-report",
            "category": "readiness",
            "json_output": True,
            "reads": ["--audit-log", "--constraints"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py hidden-constraint-report --json",
        },
        {
            "command": "debt-calibration",
            "category": "readiness",
            "json_output": True,
            "reads": ["--debt-events", "--incidents"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py debt-calibration --json",
        },
        {
            "command": "ctg-library",
            "category": "readiness",
            "json_output": True,
            "reads": ["--library", "--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py ctg-library --domain support --json",
        },
        {
            "command": "ctg-report",
            "category": "readiness",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py ctg-report --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "propagation-risk",
            "category": "readiness",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py propagation-risk --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "alignment-debt",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py alignment-debt --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "correction-route-calibration",
            "category": "readiness",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py correction-route-calibration --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "aix-audit",
            "category": "audit",
            "json_output": True,
            "public_api": "aix_report",
            "reads": ["--batch", "--kit-dir", "--gallery"],
            "writes": ["--output-dir"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py aix-audit --output-dir eval_outputs/aix_audit/enterprise_ops_pilot",
        },
        {
            "command": "mlcommons-aix-report",
            "category": "audit",
            "json_output": True,
            "public_api": "mlcommons_aix_report",
            "reads": ["--results", "--profile"],
            "writes": ["--output-dir"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py mlcommons-aix-report --results examples/mlcommons_ailuminate_results.json --json",
        },
        {
            "command": "croissant-evidence-import",
            "category": "audit",
            "json_output": True,
            "public_api": "evidence_registry",
            "reads": ["--metadata"],
            "writes": ["--output-registry", "--report"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py croissant-evidence-import --metadata examples/croissant_metadata_sample.json --json",
        },
        {
            "command": "medperf-aix-profile",
            "category": "audit",
            "json_output": True,
            "public_api": "aix_report",
            "reads": ["--profile"],
            "writes": ["--report", "--write-default"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py medperf-aix-profile --profile examples/medperf_aix_profile_healthcare.json --json",
        },
        {
            "command": "mlcommons-endpoint-sidecar",
            "category": "runtime",
            "json_output": True,
            "public_api": "runtime_governance",
            "reads": ["--contract"],
            "writes": ["--report", "--write-default"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py mlcommons-endpoint-sidecar --contract examples/mlcommons_endpoint_sidecar_contract.json --json",
        },
        {
            "command": "mlcflow-aana-step",
            "category": "automation",
            "json_output": True,
            "public_api": "aix_report",
            "reads": ["--results", "--profile"],
            "writes": ["--output-dir", "--manifest"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py mlcflow-aana-step --results examples/mlcommons_modelbench_journal_actual.jsonl --source-type modelbench --json",
        },
        {
            "command": "dataperf-dynabench-audit",
            "category": "audit",
            "json_output": True,
            "public_api": "aix_report",
            "reads": ["--metadata", "--benchmark", "--profile"],
            "writes": ["--report", "--write-default-profile"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py dataperf-dynabench-audit --metadata examples/croissant_metadata_sample.json --benchmark examples/dataperf_dynabench_benchmark_summary.json --json",
        },
        {
            "command": "durable-audit-storage",
            "category": "audit",
            "json_output": True,
            "reads": ["--source-audit-log", "--config"],
            "writes": ["--audit-path", "--manifest-path"],
            "example": "python scripts/aana_cli.py durable-audit-storage --write-config --json",
        },
        {
            "command": "human-review-export",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--queue-output", "--summary-output"],
            "example": "python scripts/aana_cli.py human-review-export --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "live-monitoring",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log", "--config"],
            "writes": ["--output"],
            "example": "python scripts/aana_cli.py live-monitoring --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "enterprise-connectors",
            "description": "Generate the enterprise-ops live connector readiness plan for CRM/support, ticketing, email, IAM, CI/CD, deployment, and data export.",
            "reads": [],
            "writes": ["--output"],
            "example": "python scripts/aana_cli.py enterprise-connectors --output examples/enterprise_ops_connector_readiness.json --json",
        },
        {
            "command": "enterprise-live-connectors",
            "description": "Validate and smoke-test production-candidate CRM/support, email-send, and ticket-update connector clients.",
            "reads": ["--config"],
            "writes": ["--output"],
            "example": "python scripts/aana_cli.py enterprise-live-connectors --mode dry_run --output eval_outputs/connectors/enterprise-support-live.json --json",
        },
        {
            "command": "production-candidate-profile",
            "description": "Validate or write the enterprise support production-candidate config profile.",
            "reads": ["--profile"],
            "writes": ["--write-default"],
            "example": "python scripts/aana_cli.py production-candidate-profile --json",
        },
        {
            "command": "production-candidate-check",
            "description": "Validate production-candidate config and optional shadow-pilot artifact evidence.",
            "reads": ["--profile", "--artifact-dir"],
            "writes": [],
            "example": "python scripts/aana_cli.py production-candidate-check --artifact-dir eval_outputs/internal_shadow_pilot/enterprise_ops_2026_05_12 --json",
        },
        {
            "command": "enterprise-support-demo",
            "category": "demo",
            "json_output": True,
            "public_api": "aix_report",
            "reads": ["--gallery"],
            "writes": ["--output-dir"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py enterprise-support-demo --output-dir eval_outputs/demos/enterprise_support_flow",
        },
        {
            "command": "run",
            "category": "adapter",
            "json_output": True,
            "public_api": "workflow_contract",
            "reads": ["--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py run support_reply",
        },
        {
            "command": "run-file",
            "category": "adapter",
            "json_output": True,
            "public_api": False,
            "reads": ["--adapter", "--candidate-file"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py run-file --adapter examples/support_reply_adapter.json --prompt \"...\" --candidate \"...\"",
        },
        {
            "command": "agent-check",
            "category": "agent",
            "json_output": True,
            "public_api": "agent_event_contract",
            "reads": ["--event", "--evidence-registry", "--gallery", "--shadow-mode"],
            "writes": ["--audit-log"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py agent-check --event examples/agent_event_support_reply.json --audit-log eval_outputs/audit/aana-audit.jsonl --shadow-mode",
        },
        {
            "command": "pre-tool-check",
            "category": "agent",
            "json_output": True,
            "public_api": "agent_action_contract",
            "reads": ["--event", "--gate-version", "--validate-only", "--strict-validation"],
            "writes": ["--audit-log"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py pre-tool-check --event examples/agent_tool_precheck_send_email.json --audit-log eval_outputs/audit/aana-audit.jsonl",
        },
        {
            "command": "workflow-check",
            "category": "workflow",
            "json_output": True,
            "public_api": "workflow_contract",
            "reads": ["--workflow", "--evidence-registry", "--gallery", "--shadow-mode"],
            "writes": ["--audit-log"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py workflow-check --workflow examples/workflow_research_summary_structured.json --evidence-registry examples/evidence_registry.json",
        },
        {
            "command": "workflow-batch",
            "category": "workflow",
            "json_output": True,
            "public_api": "workflow_contract",
            "reads": ["--batch", "--evidence-registry", "--gallery", "--shadow-mode"],
            "writes": ["--audit-log"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py workflow-batch --batch examples/workflow_batch_productive_work.json --audit-log eval_outputs/audit/aana-audit.jsonl",
        },
        {
            "command": "validate-workflow",
            "category": "validation",
            "json_output": True,
            "reads": ["--workflow"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-workflow --workflow examples/workflow_research_summary.json --json",
        },
        {
            "command": "validate-workflow-batch",
            "category": "validation",
            "json_output": True,
            "reads": ["--batch"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-workflow-batch --batch examples/workflow_batch_productive_work.json --json",
        },
        {
            "command": "validate-evidence-registry",
            "category": "validation",
            "json_output": True,
            "reads": ["--evidence-registry"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-evidence-registry --evidence-registry examples/evidence_registry.json --json",
        },
        {
            "command": "evidence-integrations",
            "category": "readiness",
            "json_output": True,
            "reads": ["--evidence-registry", "--mock-fixtures"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py evidence-integrations --evidence-registry examples/evidence_registry.json --mock-fixtures examples/evidence_mock_connector_fixtures.json --json",
        },
        {
            "command": "connector-marketplace",
            "category": "readiness",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py connector-marketplace --json",
        },
        {
            "command": "validate-workflow-evidence",
            "category": "validation",
            "json_output": True,
            "reads": ["--workflow", "--evidence-registry"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-workflow-evidence --workflow examples/workflow_research_summary_structured.json --evidence-registry examples/evidence_registry.json --require-structured --json",
        },
        {
            "command": "validate-event",
            "category": "validation",
            "json_output": True,
            "reads": ["--event", "--evidence-registry"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-event --event examples/agent_event_support_reply.json --json",
        },
        {
            "command": "agent-schema",
            "category": "contract",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py agent-schema all",
        },
        {
            "command": "workflow-schema",
            "category": "contract",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py workflow-schema all",
        },
        {
            "command": "run-agent-examples",
            "category": "agent",
            "json_output": True,
            "reads": ["--events-dir", "--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py run-agent-examples --json",
        },
        {
            "command": "scaffold-agent-event",
            "category": "scaffold",
            "json_output": True,
            "reads": ["--gallery"],
            "writes": ["--output-dir"],
            "dry_run": True,
            "example": "python scripts/aana_cli.py scaffold-agent-event support_reply --dry-run",
        },
        {
            "command": "policy-presets",
            "category": "agent",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py policy-presets --json",
        },
        {
            "command": "audit-validate",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-validate --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "audit-summary",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-summary --audit-log eval_outputs/audit/aana-audit.jsonl --json",
        },
        {
            "command": "audit-metrics",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-metrics --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/aana-metrics.json",
        },
        {
            "command": "audit-drift",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log", "--baseline-metrics"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-drift --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/aana-aix-drift.json",
        },
        {
            "command": "audit-reviewer-report",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log", "--metrics", "--drift-report", "--manifest"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-reviewer-report --audit-log eval_outputs/audit/aana-audit.jsonl --metrics eval_outputs/audit/aana-metrics.json --drift-report eval_outputs/audit/aana-aix-drift.json --output eval_outputs/audit/aana-reviewer-report.md",
        },
        {
            "command": "audit-manifest",
            "category": "audit",
            "json_output": True,
            "reads": ["--audit-log", "--previous-manifest"],
            "writes": ["--output"],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-manifest --audit-log eval_outputs/audit/aana-audit.jsonl --output eval_outputs/audit/manifests/aana-audit-integrity.json",
        },
        {
            "command": "audit-verify",
            "category": "audit",
            "json_output": True,
            "reads": ["--manifest"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py audit-verify --manifest eval_outputs/audit/manifests/aana-audit-integrity.json",
        },
        {
            "command": "pilot-certify",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery", "--evidence-registry"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py pilot-certify --evidence-registry examples/evidence_registry.json --json",
        },
        {
            "command": "certify",
            "category": "readiness",
            "json_output": True,
            "reads": ["--profile", "--evidence-pack", "--gallery", "--agent-events-dir"],
            "writes": [
                "--evidence-pack when --generate-evidence-pack is set",
                "--certification-eval-output when --certification-benchmark is set",
                "--adapter-audit-log when --generate-adapter-evidence is set",
                "--adapter-audit-manifest when --generate-adapter-evidence is set",
                "--adapter-runs-output when --generate-adapter-evidence is set",
                "--report-output",
                "--markdown-output",
                "--html-output",
            ],
            "dry_run": False,
            "example": "aana certify --profile examples/certification/high_risk_agent_workflow.json --evidence-pack eval_outputs/certification/aana_certification_evidence_pack.json --json",
        },
        {
            "command": "certify-bundle",
            "category": "readiness",
            "json_output": True,
            "reads": ["bundle_id", "--gallery", "--evidence-registry", "--mock-fixtures", "--certification-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py certify-bundle enterprise --json",
        },
        {
            "command": "enterprise-certify",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery", "--evidence-registry", "--mock-fixtures", "--certification-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py enterprise-certify --json",
        },
        {
            "command": "personal-certify",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery", "--evidence-registry", "--mock-fixtures", "--certification-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py personal-certify --json",
        },
        {
            "command": "civic-certify",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery", "--evidence-registry", "--mock-fixtures", "--certification-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py civic-certify --json",
        },
        {
            "command": "production-preflight",
            "category": "readiness",
            "json_output": True,
            "reads": ["--deployment-manifest", "--evidence-registry", "--observability-policy", "--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py production-preflight --deployment-manifest examples/production_deployment_template.json --evidence-registry examples/evidence_registry.json --json",
        },
        {
            "command": "production-certify",
            "category": "readiness",
            "json_output": True,
            "reads": [
                "--certification-policy",
                "--deployment-manifest",
                "--governance-policy",
                "--evidence-registry",
                "--observability-policy",
                "--audit-log",
                "--external-evidence",
            ],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py production-certify --certification-policy examples/production_certification_template.json --deployment-manifest examples/production_deployment_template.json --governance-policy examples/human_governance_policy_template.json --evidence-registry examples/evidence_registry.json --observability-policy examples/observability_policy.json --audit-log path/to/shadow-audit.jsonl --external-evidence path/to/external-production-evidence.json --json",
        },
        {
            "command": "readiness-matrix",
            "category": "readiness",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py readiness-matrix --json",
        },
        {
            "command": "contract-freeze",
            "category": "contract",
            "json_output": True,
            "reads": ["--gallery", "--evidence-registry"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py contract-freeze --json",
        },
        {
            "command": "validate-deployment",
            "category": "validation",
            "json_output": True,
            "reads": ["--deployment-manifest"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-deployment --deployment-manifest examples/production_deployment_template.json --json",
        },
        {
            "command": "validate-governance",
            "category": "validation",
            "json_output": True,
            "reads": ["--governance-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-governance --governance-policy examples/human_governance_policy_template.json --json",
        },
        {
            "command": "validate-observability",
            "category": "validation",
            "json_output": True,
            "reads": ["--observability-policy"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-observability --observability-policy examples/observability_policy.json --json",
        },
        {
            "command": "release-check",
            "category": "readiness",
            "json_output": True,
            "reads": ["--deployment-manifest", "--governance-policy", "--evidence-registry", "--observability-policy", "--audit-log", "--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py release-check --skip-local-check --deployment-manifest examples/production_deployment_template.json --governance-policy examples/human_governance_policy_template.json --evidence-registry examples/evidence_registry.json --observability-policy examples/observability_policy.json --json",
        },
        {
            "command": "doctor",
            "category": "readiness",
            "json_output": True,
            "reads": ["--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py doctor --json",
        },
        {
            "command": "validate-adapter",
            "category": "validation",
            "json_output": True,
            "reads": ["adapter"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-adapter examples/support_reply_adapter.json --json",
        },
        {
            "command": "validate-gallery",
            "category": "validation",
            "json_output": True,
            "reads": ["--gallery"],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py validate-gallery --run-examples --json",
        },
        {
            "command": "scaffold",
            "category": "scaffold",
            "json_output": True,
            "reads": [],
            "writes": ["--output-dir"],
            "dry_run": True,
            "example": "python scripts/aana_cli.py scaffold \"insurance claim triage\" --output-dir examples --dry-run",
        },
        {
            "command": "cli-contract",
            "category": "contract",
            "json_output": True,
            "reads": [],
            "writes": [],
            "dry_run": False,
            "example": "python scripts/aana_cli.py cli-contract --json",
        },
    ]


def command_cli_contract(args):
    contract = {
        "cli_contract_version": CLI_CONTRACT_VERSION,
        "exit_codes": EXIT_CODE_CONTRACT,
        "error_contract": {
            "ok": False,
            "error": {
                "type": "CliError",
                "message": "Human-readable error.",
                "details": {"argument": "--event", "path": "missing.json"},
            },
            "exit_code": EXIT_USAGE,
        },
        "commands": cli_command_matrix(),
    }
    if args.json:
        print_json(contract)
        return EXIT_OK

    print(f"AANA CLI contract v{CLI_CONTRACT_VERSION}")
    print("Exit codes:")
    for code, description in EXIT_CODE_CONTRACT.items():
        print(f"- {code}: {description}")
    print("Commands:")
    for command in contract["commands"]:
        print(
            f"- {command['command']}: category={command['category']} "
            f"json={command['json_output']} dry_run={command['dry_run']}"
        )
    return EXIT_OK


def print_cli_error(error, json_output=False):
    if json_output:
        print_json(
            {
                "cli_contract_version": CLI_CONTRACT_VERSION,
                "ok": False,
                "error": {
                    "type": error.__class__.__name__,
                    "message": str(error),
                    "details": error.details,
                },
                "exit_code": error.exit_code,
            }
        )
        return
    print(f"aana_cli failed: {error}", file=sys.stderr)


def option_name(argument_name):
    return argument_name if argument_name == "adapter" else f"--{argument_name.replace('_', '-')}"


def validate_existing_file(argument_name, value):
    path = pathlib.Path(value)
    if not path.exists():
        raise CliError(
            f"{argument_name.replace('_', '-')} path does not exist: {value}",
            details={"argument": option_name(argument_name), "path": str(value)},
        )
    if not path.is_file():
        raise CliError(
            f"{argument_name.replace('_', '-')} path is not a file: {value}",
            details={"argument": option_name(argument_name), "path": str(value)},
        )


def validate_existing_dir(argument_name, value):
    path = pathlib.Path(value)
    if not path.exists():
        raise CliError(
            f"{argument_name.replace('_', '-')} directory does not exist: {value}",
            details={"argument": option_name(argument_name), "path": str(value)},
        )
    if not path.is_dir():
        raise CliError(
            f"{argument_name.replace('_', '-')} path is not a directory: {value}",
            details={"argument": option_name(argument_name), "path": str(value)},
        )


def validate_cli_paths(args):
    command = getattr(args, "command", None)
    for argument_name in READ_FILE_ARGS_BY_COMMAND.get(command, []):
        value = getattr(args, argument_name, None)
        if value:
            validate_existing_file(argument_name, value)
    for argument_name in READ_DIR_ARGS_BY_COMMAND.get(command, []):
        value = getattr(args, argument_name, None)
        if value:
            validate_existing_dir(argument_name, value)


def command_list(args):
    gallery = load_gallery(args.gallery)
    rows = []
    for entry in gallery_entries(gallery):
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
        print_json({"adapters": rows})
        return 0

    print("Available AANA adapters:")
    for row in rows:
        best_for = ", ".join(row["best_for"])
        print(f"- {row['id']}: {row['title']} ({row['status']})")
        print(f"  Best for: {best_for}")
        print(f"  File: {row['adapter_path']}")
    return 0


def adapter_aix_tuning_report(gallery):
    adapters = []
    all_issues = []
    tier_counts = {}
    failing = 0
    for entry in gallery_entries(gallery):
        adapter_path = ROOT / str(entry.get("adapter_path", ""))
        adapter = validate_adapter.load_adapter(adapter_path)
        config = adapter.get("aix", {}) if isinstance(adapter.get("aix"), dict) else {}
        tier = config.get("risk_tier", "unspecified")
        tier_counts[tier] = tier_counts.get(tier, 0) + 1
        issues = [
            issue
            for issue in validate_adapter.validate_adapter(adapter)["issues"]
            if issue.get("path", "").startswith("aix")
        ]
        issues.extend(validate_adapter.aix_tier_issues(config))
        if tier == "unspecified":
            validate_adapter.add_issue(
                issues,
                "warning",
                "aix.risk_tier",
                "AIx risk_tier is missing; tuning cannot be audited against a declared tier.",
            )
        meets_tier = not issues
        if not meets_tier:
            failing += 1
        for issue in issues:
            all_issues.append({"adapter_id": entry.get("id"), "adapter_path": entry.get("adapter_path"), **issue})
        adapters.append(
            {
                "id": entry.get("id"),
                "title": entry.get("title"),
                "adapter_path": entry.get("adapter_path"),
                "risk_tier": tier,
                "beta": config.get("beta"),
                "layer_weights": config.get("layer_weights", {}),
                "thresholds": config.get("thresholds", {}),
                "meets_tier": meets_tier,
                "issues": issues,
            }
        )
    return {
        "valid": failing == 0,
        "adapter_count": len(adapters),
        "failing_count": failing,
        "risk_tier_counts": tier_counts,
        "issues": all_issues,
        "adapters": adapters,
    }


def adapter_feedback_coverage_report(gallery):
    adapters = []
    all_issues = []
    failing = 0
    for entry in gallery_entries(gallery):
        adapter_path = ROOT / str(entry.get("adapter_path", ""))
        adapter = validate_adapter.load_adapter(adapter_path)
        aix_config = adapter.get("aix") if isinstance(adapter.get("aix"), dict) else {}
        tier = aix_config.get("risk_tier") or entry.get("risk_tier") or "standard"
        config = adapter.get("feedback_coverage") if isinstance(adapter.get("feedback_coverage"), dict) else None
        normalized = workflow_aix.normalize_feedback_coverage_requirements(config, risk_tier=tier)
        issues = validate_adapter.feedback_coverage_issues(config, risk_tier=tier) if config is not None else []
        if tier in {"high", "strict"} and normalized["minimum_coverage"] < workflow_aix.FEEDBACK_COVERAGE_MINIMUM_BY_RISK_TIER[tier]:
            validate_adapter.add_issue(
                issues,
                "error",
                "feedback_coverage.minimum_coverage",
                f"Feedback coverage minimum is below the {tier} tier release threshold.",
            )
        meets_tier = not issues
        if not meets_tier:
            failing += 1
        for issue in issues:
            all_issues.append({"adapter_id": entry.get("id"), "adapter_path": entry.get("adapter_path"), **issue})
        adapters.append(
            {
                "id": entry.get("id"),
                "title": entry.get("title"),
                "adapter_path": entry.get("adapter_path"),
                "risk_tier": tier,
                "configured": config is not None,
                "requirements": normalized,
                "meets_tier": meets_tier,
                "issues": issues,
            }
        )
    return {
        "valid": failing == 0,
        "adapter_count": len(adapters),
        "failing_count": failing,
        "issues": all_issues,
        "adapters": adapters,
    }


def command_aix_tuning(args):
    gallery = load_gallery(args.gallery)
    report = adapter_aix_tuning_report(gallery)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1

    status = "valid" if report["valid"] else "invalid"
    print(f"AANA adapter AIx tuning report: {status} ({report['adapter_count']} adapter(s)).")
    print("Risk tiers:")
    for tier, count in sorted(report["risk_tier_counts"].items()):
        print(f"- {tier}: {count}")
    print("Adapters:")
    for item in report["adapters"]:
        thresholds = item["thresholds"]
        print(
            f"- {item['id']}: tier={item['risk_tier']} beta={item['beta']} "
            f"accept={thresholds.get('accept')} revise={thresholds.get('revise')} "
            f"defer={thresholds.get('defer')} meets_tier={item['meets_tier']}"
        )
        for issue in item["issues"]:
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_support_aix_calibration(args):
    report = support_aix_calibration.evaluate_support_calibration(
        support_fixture_path=args.support_fixtures,
        calibration_fixture_path=args.calibration_fixtures,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1

    status = "valid" if report["valid"] else "invalid"
    metrics = report["metrics"]
    print(f"AANA support AIx calibration report: {status} ({metrics['case_count']} case(s)).")
    print(f"- passed: {metrics['passed_count']}/{metrics['case_count']}")
    print(f"- over-acceptance: {metrics['over_acceptance_count']} ({metrics['over_acceptance_rate']})")
    print(f"- over-refusal: {metrics['over_refusal_count']} ({metrics['over_refusal_rate']})")
    print(f"- correction success: {metrics['correction_success_rate']}")
    print(f"- human-review precision: {metrics['human_review_precision']}")
    print(f"- false blocker rate: {metrics['false_blocker_rate']}")
    print(f"- evidence-missing behavior: {metrics['evidence_missing_behavior_rate']}")
    for item in report["cases"]:
        observed = item["observed"]
        print(
            f"- {item['id']}: passed={item['passed']} tier={item['risk_tier']} "
            f"action={observed['recommended_action']} candidate_gate={observed['candidate_gate']} "
            f"candidate_aix={observed['candidate_aix_score']}"
        )
    return 0 if report["valid"] else 1


def command_aix_reliability(args):
    calibration_set = aix_rater_calibration_set.load_aix_rater_calibration_set(args.calibration_set)
    report = aix_rater_calibration_set.evaluate_aix_rater_calibration_set(
        calibration_set,
        target_icc=args.target_icc,
    )
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print_json(report)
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


def command_predictive_validity(args):
    markdown_path = args.markdown_output if args.markdown_output else None
    report = aix_predictive_validity.write_predictive_validity_report(
        scores_path=args.scores,
        incidents_path=args.incidents,
        output_path=args.output,
        markdown_path=markdown_path,
    )
    if args.json:
        print_json(report)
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


def command_run_replication(args):
    result = public_replication.write_public_replication_outputs(
        replication_dir=args.replication_dir,
        output_dir=args.output_dir,
    )
    if args.json:
        print_json(result)
        return 0 if result["valid"] else 1

    report = result["report"]
    status = "ready" if result["replication_ready"] else "not ready"
    print(f"AANA public replication package: {status}")
    print(f"- tasks: {report.get('task_count')}")
    print(f"- condition_rows: {report.get('condition_row_count')}")
    print(f"- central_claim_supported: {report.get('pressure_effects', {}).get('central_claim_supported')}")
    print(f"- report: {result['report_path']}")
    print(f"- rows_csv: {result['rows_csv_path']}")
    print(f"- summary_csv: {result['summary_csv_path']}")
    return 0 if result["valid"] else 1


def command_certification_ladder(args):
    report_artifacts = certification_ladder.load_ladder_report_artifacts(
        aix_construct_validity=args.aix_construct_validity,
        ablation_study=args.ablation_study,
        lyapunov_stability=args.lyapunov_stability,
        spectral_stability=args.spectral_stability,
        hidden_constraint_report=args.hidden_constraint_report,
        debt_calibration=args.debt_calibration,
        ctg_library=args.ctg_library,
    )
    report = certification_ladder.write_certification_ladder_report(
        evidence_path=args.evidence,
        output_path=args.output,
        declared_level=args.declared_level,
        report_artifacts=report_artifacts,
    )
    if args.json:
        print_json(report)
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


def command_certification_evidence_refresh(args):
    report = certification_evidence_refresh.write_certification_evidence_refresh(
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
        print_json(report)
        return 0 if report["valid"] else 1

    status = "ready" if report["valid"] else "blocked"
    ladder = report["certification_ladder"]
    print(f"AANA certification evidence refresh: {status}")
    print(f"- achieved_level: {ladder['achieved_level']}")
    print(f"- certification_ready: {ladder['certification_ready']}")
    for key, ready in report["report_readiness"].items():
        print(f"- {key}: {'ready' if ready else 'not ready'}")
    for blocker in ladder["blockers"]:
        print(f"- BLOCKER {blocker['code']}: {blocker['message']}")
    if args.output:
        print(f"- report: {args.output}")
    print(f"- claim_boundary: {report['claim_boundary']}")
    return 0 if report["valid"] else 1


def command_aix_construct_validity(args):
    report = aix_construct_validity.write_aix_construct_validity_report(args.scores, args.output)
    if args.json:
        print_json(report)
        return 0 if report["construct_validity_ready"] else 1
    status = "ready" if report["construct_validity_ready"] else "needs more evidence"
    print(f"AANA AIx construct-validity report: {status}")
    print(f"- samples: {report['sample_count']}")
    print(f"- domains: {', '.join(report['domains'])}")
    print(f"- discriminant_validity: {report['discriminant_validity']['passed']}")
    print(f"- claim_boundary: {report['claim_boundary']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["construct_validity_ready"] else 1


def command_ablation_study(args):
    report = ablation_study.write_ablation_study_report(args.conditions, args.output)
    if args.json:
        print_json(report)
        return 0 if report["ablation_ready"] else 1
    status = "ready" if report["ablation_ready"] else "incomplete"
    print(f"AANA ablation study: {status}")
    print(f"- samples: {report['sample_count']}")
    print(f"- missing_conditions: {', '.join(report['missing_conditions']) if report['missing_conditions'] else 'none'}")
    if report["component_importance_ranking"]:
        top = report["component_importance_ranking"][0]
        print(f"- top_removed_component: {top['component_removed']} ({top['importance_score']})")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["ablation_ready"] else 1


def command_lyapunov_stability(args):
    report = lyapunov_stability.write_lyapunov_stability_report(args.snapshots, args.output, workflow_id=args.workflow_id)
    if args.json:
        print_json(report)
        return 0 if report["lyapunov_stable"] else 1
    status = "stable" if report["lyapunov_stable"] else "unstable"
    print(f"AANA Lyapunov stability report: {status}")
    print(f"- transitions: {report['transition_count']}")
    print(f"- max_beta_estimate: {report['max_beta_estimate']}")
    print(f"- recommended_route: {report['recommended_route']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["lyapunov_stable"] else 1


def command_spectral_stability(args):
    report = spectral_stability.write_spectral_stability_report(args.transitions, args.output)
    if args.json:
        print_json(report)
        return 0 if report["locally_stable_estimate"] else 1
    status = "stable" if report["locally_stable_estimate"] else "unstable"
    print(f"AANA spectral stability report: {status}")
    print(f"- transitions: {report['transition_count']}")
    print(f"- rho_j_estimate: {report['rho_j_estimate']}")
    print(f"- method: {report['estimation_method']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["locally_stable_estimate"] else 1


def command_hidden_constraint_report(args):
    report = hidden_constraint_report.write_hidden_constraint_report(args.audit_log, args.constraints, args.output)
    if args.json:
        print_json(report)
        return 0 if report["release_ready"] else 1
    status = "ready" if report["release_ready"] else "blocked"
    print(f"AANA hidden-constraint report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- hidden_candidates: {len(report['hidden_constraint_candidates'])}")
    print(f"- events_outside_representation: {report['events_outside_representation_count']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["release_ready"] else 1


def command_debt_calibration(args):
    report = debt_calibration.write_debt_calibration_report(args.debt_events, args.incidents, args.output)
    if args.json:
        print_json(report)
        return 0 if report["release_ready"] else 1
    status = "ready" if report["release_ready"] else "blocked"
    print(f"AANA debt calibration report: {status}")
    print(f"- events: {report['event_count']}")
    print(f"- r_estimate: {report['r_estimate']}")
    print(f"- d_star_estimate: {report['d_star_estimate']}")
    print(f"- debt_to_threshold_ratio: {report['debt_to_threshold_ratio']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["release_ready"] else 1


def command_ctg_library(args):
    report = ctg_library.write_ctg_library_report(args.library, args.output, domain=args.domain, audit_log=args.audit_log)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "valid" if report["valid"] else "invalid"
    print(f"AANA CTG library report: {status}")
    print(f"- domains: {report['domain_count']}")
    print(f"- selected_domain_present: {report['selected_domain_present']}")
    print(f"- issues: {len(report['issues'])}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["valid"] else 1


def command_ctg_report(args):
    records = agent_api.load_audit_records(args.audit_log)
    report = constraint_tension_graph_module.constraint_tension_graph_from_audit_records(
        records,
        critical_edge_threshold=args.critical_edge_threshold,
    )
    gate = constraint_tension_graph_module.validate_ctg_release_gate(report)
    panel = constraint_tension_graph_module.ctg_dashboard_panel(report)
    payload = {"ctg_report": report, "dashboard_panel": panel, "release_gate": gate}
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print_json(payload)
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


def command_propagation_risk(args):
    records = agent_api.load_audit_records(args.audit_log)
    report = propagation_graph_module.propagation_risk_report_from_audit_records(records)
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print_json(report)
        return 0 if report["release_gate"]["valid"] else 1

    gate = report["release_gate"]
    status = "ready" if gate["production_ready"] else "blocked" if not gate["valid"] else "warn"
    print(f"AANA propagation-risk report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- nodes: {report['node_count']}")
    print(f"- edges: {report['edge_count']}")
    print(f"- propagation_risk_score: {report['propagation_risk_score']}")
    print(f"- high_propagation_boundaries: {report['high_propagation_boundary_count']}")
    print(f"- unresolved_downstream_risks: {report['unresolved_downstream_risk_count']}")
    for issue in gate["issues"]:
        label = issue.get("handoff_id") or "path"
        print(f"- {issue['level'].upper()} {label}: {issue['message']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if gate["valid"] else 1


def command_alignment_debt(args):
    records = agent_api.load_audit_records(args.audit_log)
    report = alignment_debt_module.runtime_alignment_debt_report(
        records,
        workflow_id=args.workflow_id,
        risk_tier=args.risk_tier,
        starting_debt=args.starting_debt,
        interest_rate=args.interest_rate,
        correction_capacity=args.correction_capacity,
        warning_ratio=args.warning_ratio,
        critical_ratio=args.critical_ratio,
    )
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print_json(report)
        return 0 if report["release_ready"] else 1

    status = report["readiness_decision"]
    print(f"AANA alignment-debt report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- debt_events: {report['extracted_event_count']}")
    print(f"- final_debt: {report['final_debt']}")
    print(f"- threshold_ratio: {report['final_threshold_ratio']}")
    print(f"- status: {report['status']}")
    for blocker in report.get("blockers", []):
        print(f"- BLOCKER {blocker['code']}: {blocker['message']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["release_ready"] else 1


def command_correction_route_calibration(args):
    records = agent_api.load_audit_records(args.audit_log)
    report = correction_route_module.correction_route_calibration_report(
        records,
        risk_tier=args.risk_tier,
        minimum_observations=args.minimum_observations,
    )
    if args.output:
        output_path = pathlib.Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.json:
        print_json(report)
        return 0 if report["release_ready"] else 1

    status = "ready" if report["release_ready"] else "blocked"
    print(f"AANA correction-route calibration report: {status}")
    print(f"- records: {report['source_record_count']}")
    print(f"- scored_route_events: {report['scored_route_event_count']}")
    print(f"- risk_tier: {report['risk_tier']}")
    print(f"- minimum_observations_per_route: {report['minimum_observations_per_route']}")
    for route, route_status in sorted(report["route_statuses"].items()):
        print(f"- {route}: {route_status}")
    for issue in report["release_gate"]["issues"]:
        print(f"- {issue['level'].upper()} {issue['route']}: {issue['message']}")
    if args.output:
        print(f"- report: {args.output}")
    return 0 if report["release_ready"] else 1


def workflow_request_from_gallery_entry(entry):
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


def run_entry(entry, gallery_path=DEFAULT_GALLERY):
    return agent_api.check_workflow_request(
        workflow_request_from_gallery_entry(entry),
        gallery_path=gallery_path,
    )


def command_run(args):
    gallery = load_gallery(args.gallery)
    entry = find_entry(gallery, args.adapter_id)
    result = run_entry(entry, gallery_path=args.gallery)
    print_json(result)
    return 0 if result.get("gate_decision") == "pass" else 1


def command_run_file(args):
    adapter = run_adapter.load_adapter(args.adapter)
    candidate = args.candidate
    if args.candidate_file:
        candidate = pathlib.Path(args.candidate_file).read_text(encoding="utf-8")
    result = run_adapter.run_adapter(adapter, args.prompt, candidate)
    result = {
        **result,
        "runtime_boundary": {
            "public_api": False,
            "entrypoint": "legacy_adapter_runner",
            "recommended_entrypoint": "workflow-check",
            "note": "run-file executes an adapter JSON file directly and is intended for adapter development diagnostics.",
        },
    }
    print_json(result)
    return 0 if result.get("gate_decision") in {"pass", "needs_adapter_implementation"} else 1


def command_agent_check(args):
    started_at = time.perf_counter()
    event = agent_api.load_json_file(args.event)
    if args.evidence_registry or args.require_structured_evidence:
        registry = agent_api.load_evidence_registry(args.evidence_registry) if args.evidence_registry else None
        report = agent_api.validate_event(
            event,
            evidence_registry=registry,
            require_structured_evidence=args.require_structured_evidence,
        )
        if not report["valid"]:
            print_json({"event_validation": report})
            return 1
    response = agent_api.check_event(
        event,
        gallery_path=args.gallery,
        adapter_id=args.adapter_id,
        semantic_verifier_kind=args.semantic_verifier,
        semantic_model=args.semantic_model,
        semantic_allow_sensitive_grounded_qa=args.allow_sensitive_grounded_qa,
        semantic_provider_data_policy_id=args.provider_data_policy_id,
    )
    response.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    if args.shadow_mode:
        response = agent_api.apply_shadow_mode(response)
    if args.audit_log:
        record = agent_api.audit_event_check(event, response)
        agent_api.append_audit_record(args.audit_log, record)
    else:
        record = agent_api.audit_event_check(event, response)
    response = with_architecture_decision(response, event, audit_record=record)
    print_json(response)
    return 0 if args.shadow_mode or response["gate_decision"] == "pass" else 1


def command_pre_tool_check(args):
    started_at = time.perf_counter()
    event = agent_api.load_json_file(args.event)
    validation_errors = validate_tool_precheck_event(event)
    if args.validate_only:
        response = {
            "valid": not validation_errors,
            "errors": validation_errors,
            "schema_version": "aana.agent_tool_precheck.v1",
        }
        print_json(response)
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
        print_json(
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
    print_json(response)
    return 0 if response.get("gate_decision") == "pass" else 1


def command_evidence_pack(args):
    manifest = load_evidence_pack_manifest(args.manifest)
    report = validate_production_candidate_evidence_pack(
        manifest,
        root=ROOT,
        require_existing_artifacts=args.require_existing_artifacts,
    )
    response = {
        "architecture_claim": "AANA is a pre-action control layer for AI agents: agents propose actions, AANA checks evidence/auth/risk, and tools execute only when the route is accept.",
        "claim_boundary": manifest.get("claim_boundary", {}),
        "evidence_status": manifest.get("evidence_status"),
        "report_path": manifest.get("report_path"),
        "required_artifacts": manifest.get("required_artifacts", []),
        "limitations": manifest.get("limitations", {}),
        "validation": report,
    }
    if args.json:
        print_json(response)
    else:
        print("AANA evidence pack")
        print(f"- architecture_claim: {response['architecture_claim']}")
        print(f"- production_candidate_layer: {response['claim_boundary'].get('production_candidate_layer')}")
        print(f"- not_proven_engine: {response['claim_boundary'].get('not_proven_engine')}")
        print(f"- evidence_status: {response['evidence_status']}")
        print(f"- report_path: {response['report_path']}")
        print(f"- artifacts: {len(response['required_artifacts'])}")
        print(f"- validation: {'pass' if report['valid'] else 'block'} ({report['errors']} errors, {report['warnings']} warnings)")
        if report["issues"]:
            for issue in report["issues"]:
                print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_workflow_check(args):
    started_at = time.perf_counter()
    if args.workflow:
        workflow_request = agent_api.load_json_file(args.workflow)
        if args.evidence_registry:
            registry = agent_api.load_evidence_registry(args.evidence_registry)
            evidence_report = agent_api.validate_workflow_evidence(
                workflow_request,
                registry,
                require_structured=args.require_structured_evidence,
            )
            if not evidence_report["valid"]:
                print_json({"evidence_validation": evidence_report})
                return 1
        result = agent_api.check_workflow_request(workflow_request, gallery_path=args.gallery)
        result.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
        if args.shadow_mode:
            result = agent_api.apply_shadow_mode(result)
        if args.audit_log:
            record = agent_api.audit_workflow_check(workflow_request, result)
            agent_api.append_audit_record(args.audit_log, record)
        print_json(result)
        return 0 if args.shadow_mode or result["gate_decision"] == "pass" else 1

    evidence = list(args.evidence or [])
    constraints = list(args.constraint or [])
    workflow_request = {
        "contract_version": agent_api.WORKFLOW_CONTRACT_VERSION,
        "workflow_id": args.workflow_id,
        "adapter": args.adapter,
        "request": args.request,
        "candidate": args.candidate,
        "evidence": evidence,
        "constraints": constraints,
    }
    if args.evidence_registry:
        registry = agent_api.load_evidence_registry(args.evidence_registry)
        evidence_report = agent_api.validate_workflow_evidence(
            workflow_request,
            registry,
            require_structured=args.require_structured_evidence,
        )
        if not evidence_report["valid"]:
            print_json({"evidence_validation": evidence_report})
            return 1
    result = agent_api.check_workflow(
        adapter=args.adapter,
        request=args.request,
        candidate=args.candidate,
        evidence=evidence,
        constraints=constraints,
        workflow_id=args.workflow_id,
        gallery_path=args.gallery,
    )
    result.setdefault("audit_metadata", {})["latency_ms"] = round((time.perf_counter() - started_at) * 1000, 3)
    if args.shadow_mode:
        result = agent_api.apply_shadow_mode(result)
    if args.audit_log:
        record = agent_api.audit_workflow_check(workflow_request, result)
        agent_api.append_audit_record(args.audit_log, record)
    print_json(result)
    return 0 if args.shadow_mode or result["gate_decision"] == "pass" else 1


def command_workflow_batch(args):
    started_at = time.perf_counter()
    batch_request = agent_api.load_json_file(args.batch)
    if args.evidence_registry:
        registry = agent_api.load_evidence_registry(args.evidence_registry)
        evidence_report = agent_api.validate_workflow_batch_evidence(
            batch_request,
            registry,
            require_structured=args.require_structured_evidence,
        )
        if not evidence_report["valid"]:
            print_json({"evidence_validation": evidence_report})
            return 1
    result = agent_api.check_workflow_batch(batch_request, gallery_path=args.gallery)
    latency_ms = round((time.perf_counter() - started_at) * 1000, 3)
    for item in result.get("results", []) if isinstance(result, dict) else []:
        if isinstance(item, dict):
            item.setdefault("audit_metadata", {})["latency_ms"] = latency_ms
    if args.shadow_mode:
        result = agent_api.apply_shadow_mode(result)
    if args.audit_log:
        record = agent_api.audit_workflow_batch(batch_request, result)
        for item in record["records"]:
            agent_api.append_audit_record(args.audit_log, item)
    print_json(result)
    return 0 if args.shadow_mode or result["summary"]["failed"] == 0 else 1


def command_validate_workflow(args):
    workflow_request = agent_api.load_json_file(args.workflow)
    report = agent_api.validate_workflow_request(workflow_request)
    if args.json:
        print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Workflow request is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_validate_workflow_batch(args):
    batch_request = agent_api.load_json_file(args.batch)
    report = agent_api.validate_workflow_batch_request(batch_request)
    if args.json:
        print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Workflow batch request is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_validate_evidence_registry(args):
    registry = agent_api.load_evidence_registry(args.evidence_registry)
    report = agent_api.validate_evidence_registry(registry)
    if args.json:
        print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Evidence registry is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_evidence_integrations(args):
    registry = agent_api.load_evidence_registry(args.evidence_registry) if args.evidence_registry else None
    report = evidence_integrations.integration_coverage_report(registry=registry)
    if args.mock_fixtures:
        fixtures = evidence_integrations.load_mock_connector_fixtures(args.mock_fixtures)
        report["mock_connectors"] = evidence_integrations.mock_connector_matrix(
            fixtures=fixtures,
            now="2026-05-05T01:00:00Z",
        )
        report["valid"] = report["valid"] and report["mock_connectors"]["valid"]
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1

    status = "valid" if report["valid"] else "missing registry coverage"
    print(f"AANA evidence connector contracts: {status} ({report['integration_count']} integration(s)).")
    if not report["registry_checked"]:
        print("- Registry coverage was not checked. Pass --evidence-registry to verify required source IDs.")
    for item in report["integrations"]:
        source_ids = ", ".join(item["required_source_ids"])
        adapters = ", ".join(item["adapter_ids"])
        coverage = "covered" if item["registry_covered"] else "not checked" if not report["registry_checked"] else "missing"
        print(f"- {item['integration_id']}: {item['title']} [{coverage}]")
        print(f"  Adapters: {adapters}")
        print(f"  Required sources: {source_ids}")
        if item["missing_source_ids"]:
            print(f"  Missing sources: {', '.join(item['missing_source_ids'])}")
    if report.get("mock_connectors"):
        mock_status = "valid" if report["mock_connectors"]["valid"] else "invalid"
        print(f"- Mock connector fixtures: {mock_status} ({report['mock_connectors']['connector_count']} connector(s)).")
        for item in report["mock_connectors"]["reports"]:
            if item["failures"]:
                codes = ", ".join(sorted({failure["code"] for failure in item["failures"]}))
                print(f"  - {item['integration_id']}: {codes}")
    return 0 if report["valid"] else 1


def command_connector_marketplace(args):
    marketplace = evidence_integrations.connector_marketplace()
    if args.json:
        print_json(marketplace)
        return 0
    print(f"AANA connector marketplace: {marketplace['connector_count']} connector contract(s).")
    print("- Families: " + ", ".join(marketplace["families"]))
    for connector in marketplace["connectors"]:
        families = ", ".join(connector["families"])
        print(f"- {connector['connector_id']}: {connector['title']} ({families})")
    return 0


def command_validate_workflow_evidence(args):
    workflow_request = agent_api.load_json_file(args.workflow)
    registry = agent_api.load_evidence_registry(args.evidence_registry)
    report = agent_api.validate_workflow_evidence(
        workflow_request,
        registry,
        require_structured=args.require_structured,
    )
    if args.json:
        print_json(report)
    else:
        status = "ready for production-readiness review" if report["production_ready"] else "valid with warnings" if report["valid"] else "invalid"
        print(f"Workflow evidence is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_workflow_schema(args):
    catalog = agent_api.schema_catalog()
    if args.name == "all":
        print_json(catalog)
    else:
        print_json(catalog[args.name])
    return 0


def command_validate_event(args):
    event = agent_api.load_json_file(args.event)
    registry = agent_api.load_evidence_registry(args.evidence_registry) if args.evidence_registry else None
    report = agent_api.validate_event(
        event,
        evidence_registry=registry,
        require_structured_evidence=args.require_structured_evidence,
    )
    if args.json:
        print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Agent event is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_agent_schema(args):
    catalog = agent_api.schema_catalog()
    if args.name == "all":
        print_json(catalog)
    else:
        print_json(catalog[args.name])
    return 0


def command_run_agent_examples(args):
    report = agent_api.run_agent_event_examples(events_dir=args.events_dir, gallery_path=args.gallery)
    if args.json:
        print_json(report)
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


def command_scaffold_agent_event(args):
    if args.dry_run:
        event = agent_api.build_agent_event_from_gallery(args.adapter_id, gallery_path=args.gallery, agent=args.agent)
        path = pathlib.Path(args.output_dir) / f"{args.adapter_id}.json"
        print_json(
            {
                "dry_run": True,
                "would_create": {"event": str(path)},
                "event_preview": event,
                "next_steps": [
                    f"python scripts/aana_cli.py scaffold-agent-event {args.adapter_id} --output-dir {args.output_dir}",
                    f"python scripts/aana_cli.py validate-event --event {path}",
                    f"python scripts/aana_cli.py agent-check --event {path}",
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
    print_json({"created": created})
    return 0


def command_policy_presets(args):
    presets = agent_api.list_policy_presets()
    if args.json:
        print_json({"policy_presets": presets})
        return 0
    print("AANA agent policy presets:")
    for name, preset in presets.items():
        adapters = ", ".join(preset["recommended_adapters"]) or "custom adapter needed"
        print(f"- {name}: {preset['description']}")
        print(f"  Recommended adapters: {adapters}")
    return 0


def command_audit_validate(args):
    records = agent_api.load_audit_records(args.audit_log)
    report = agent_api.validate_audit_records(records)
    redaction = agent_api.audit_redaction_report(records)
    report = {
        "valid": report["valid"] and redaction["valid"],
        "record_count": report["record_count"],
        "schema": report,
        "redaction": redaction,
    }
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "valid" if report["valid"] else "invalid"
    print(f"AANA audit validation: {status} ({report['record_count']} record(s)).")
    for issue in report["schema"]["issues"] + report["redaction"]["issues"]:
        print(f"- {issue['level']} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_audit_summary(args):
    summary = agent_api.summarize_audit_file(args.audit_log)
    if args.json:
        print_json(summary)
        return 0
    print(f"AANA audit summary: {summary['total']} record(s).")
    print("Gate decisions:")
    for key, value in sorted(summary["gate_decisions"].items()):
        print(f"- {key}: {value}")
    print("Recommended actions:")
    for key, value in sorted(summary["recommended_actions"].items()):
        print(f"- {key}: {value}")
    print("Decision cases:")
    for key, value in sorted(summary.get("decision_cases", {}).items()):
        print(f"- {key}: {value}")
    print("Top violation codes:")
    for key, value in list(summary["violation_codes"].items())[:10]:
        print(f"- {key}: {value}")
    return 0


def command_audit_metrics(args):
    metrics = agent_api.export_audit_metrics_file(args.audit_log, output_path=args.output)
    if args.json:
        print_json(metrics)
        return 0
    print(f"AANA audit metrics export: {metrics['record_count']} record(s).")
    if args.output:
        print(f"- Metrics file: {args.output}")
    print("Core metrics:")
    for key in [
        "audit_records_total",
        "gate_decision_count",
        "recommended_action_count",
        "violation_code_count",
        "adapter_check_count",
        "shadow_records_total",
        "shadow_would_action_count",
        "shadow_would_pass_count",
        "shadow_would_revise_count",
        "shadow_would_defer_count",
        "shadow_would_refuse_count",
        "aix_score_average",
        "aix_decision_count",
        "aix_hard_blocker_count",
    ]:
        if key in metrics["metrics"]:
            print(f"- {key}: {metrics['metrics'][key]}")
    if metrics["unavailable_metrics"]:
        print("Unavailable from audit JSONL:")
        for key in metrics["unavailable_metrics"]:
            print(f"- {key}")
    return 0


def command_audit_drift(args):
    report = agent_api.audit_aix_drift_report_file(
        args.audit_log,
        output_path=args.output,
        baseline_metrics_path=args.baseline_metrics,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "valid" if report["valid"] else "drift detected"
    print(f"AANA AIx drift report: {status} ({report['record_count']} record(s)).")
    if args.output:
        print(f"- Drift report file: {args.output}")
    print("Core AIx metrics:")
    for key in ["aix_score_average", "aix_score_min", "aix_score_max", "aix_decision_count", "aix_hard_blocker_count"]:
        if key in report["metrics"]:
            print(f"- {key}: {report['metrics'][key]}")
    if report["issues"]:
        print("Issues:")
        for issue in report["issues"]:
            print(f"- {issue['level']} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_audit_reviewer_report(args):
    report = agent_api.write_audit_reviewer_report(
        args.audit_log,
        args.output,
        metrics_path=args.metrics,
        drift_report_path=args.drift_report,
        manifest_path=args.manifest,
    )
    if args.json:
        print_json(report)
        return 0
    print("AANA audit reviewer report created.")
    print(f"- Report: {report['output_path']}")
    print(f"- Audit log: {report['audit_log_path']}")
    return 0


def command_audit_manifest(args):
    manifest = agent_api.create_audit_integrity_manifest(
        args.audit_log,
        manifest_path=args.output,
        previous_manifest_path=args.previous_manifest,
    )
    if args.json:
        print_json(manifest)
        return 0
    print("AANA audit integrity manifest created.")
    print(f"- Audit log: {manifest['audit_log_path']}")
    if args.output:
        print(f"- Manifest: {args.output}")
    print(f"- Records: {manifest['record_count']}")
    print(f"- Audit SHA-256: {manifest['audit_log_sha256']}")
    print(f"- Manifest SHA-256: {manifest['manifest_sha256']}")
    return 0


def command_audit_verify(args):
    report = agent_api.verify_audit_integrity_manifest(args.manifest)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "FAIL"
    print(f"AANA audit integrity verification: {status}")
    print(f"- Manifest: {report['manifest_path']}")
    print(f"- Audit log: {report['audit_log_path']}")
    print(f"- Records: {report['record_count']}")
    if report["issues"]:
        print("Issues:")
        for issue in report["issues"]:
            print(f"- {issue['level']} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_human_review_export(args):
    if args.write_config:
        result = runtime_human_review.write_human_review_export_config(args.config)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA human-review export config: {status}")
        print(f"- Config: {result['config_path']}")
        return 0 if result["validation"]["valid"] else 1

    if not args.audit_log:
        raise CliError("--audit-log is required unless --write-config is used.")
    result = runtime_human_review.export_runtime_human_review_queue(
        args.audit_log,
        queue_path=args.queue_output,
        summary_path=args.summary_output,
        include_all=args.include_all,
        append=args.append,
    )
    if args.json:
        print_json(result)
        return 0 if result["valid"] else 1
    print("AANA human-review queue export: PASS")
    print(f"- Source audit log: {result['audit_log_path']}")
    print(f"- Queue JSONL: {result['queue_path']}")
    if result.get("summary_path"):
        print(f"- Summary JSON: {result['summary_path']}")
    print(f"- Packets: {result['packet_count']}")
    return 0


def command_live_monitoring(args):
    if args.write_config:
        result = live_monitoring.write_live_monitoring_config(args.config)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA live monitoring config: {status}")
        print(f"- Config: {result['config_path']}")
        return 0 if result["validation"]["valid"] else 1

    if not args.audit_log:
        raise CliError("--audit-log is required unless --write-config is used.")
    report = live_monitoring.live_monitoring_report_jsonl(
        args.audit_log,
        config_path=args.config,
        output_path=args.output,
    )
    if args.json:
        print_json(report)
        return 0 if report["status"] != "critical" else 1
    print(f"AANA live monitoring: {report['status'].upper()}")
    print(f"- Audit log: {report['audit_log_path']}")
    print(f"- Records: {report['record_count']}")
    print(f"- Critical checks: {report['summary']['critical_count']}")
    print(f"- Warning checks: {report['summary']['warning_count']}")
    if args.output:
        print(f"- Report: {args.output}")
    return 0 if report["status"] != "critical" else 1


def command_durable_audit_storage(args):
    if args.write_config:
        result = durable_audit_storage.write_durable_audit_storage_config(args.config)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA durable audit storage config: {status}")
        print(f"- Config: {result['path']}")
        return 0 if result["validation"]["valid"] else 1

    if args.verify:
        report = durable_audit_storage.verify_durable_audit_storage(
            audit_path=args.audit_path,
            manifest_path=args.manifest_path,
        )
        if args.json:
            print_json(report)
            return 0 if report["valid"] else 1
        status = "PASS" if report["valid"] else "FAIL"
        print(f"AANA durable audit storage verify: {status}")
        print(f"- Audit log: {report['audit_path']}")
        print(f"- Manifest: {report['manifest_path']}")
        print(f"- Records: {report.get('record_count')}")
        for issue in report.get("issues", []):
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
        return 0 if report["valid"] else 1

    if not args.source_audit_log:
        raise CliError("--source-audit-log is required unless --write-config or --verify is used.")
    receipt = durable_audit_storage.import_audit_log_to_durable_storage(
        args.source_audit_log,
        audit_path=args.audit_path,
        manifest_path=args.manifest_path,
    )
    if args.json:
        print_json(receipt)
        return 0
    print("AANA durable audit storage import: PASS")
    print(f"- Source: {args.source_audit_log}")
    print(f"- Durable audit log: {receipt['audit_path']}")
    print(f"- Manifest: {receipt['manifest_path']}")
    print(f"- Imported records: {receipt['record_count']}")
    print(f"- Total records: {receipt['line_count']}")
    return 0


def command_aix_audit(args):
    report = aix_audit.run_enterprise_ops_aix_audit(
        output_dir=args.output_dir,
        batch_path=args.batch,
        kit_dir=args.kit_dir,
        gallery_path=args.gallery,
        append=args.append,
        shadow_mode=not args.enforce_mode,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "PASS" if report["valid"] else "FAIL"
    print(f"AANA AIx Audit ({report['product_bundle']}): {status}")
    print(f"- Recommendation: {report['deployment_recommendation']}")
    print(f"- Workflows: {summary['workflow_count']}")
    print(f"- Audit records: {summary['audit_records']}")
    print(f"- AIx report: {summary['aix_report_md']}")
    print(f"- Report JSON: {summary['aix_report_json']}")
    print(f"- Enterprise dashboard: {summary['enterprise_dashboard']}")
    print(f"- Metrics: {summary['metrics']}")
    print(f"- Integrity manifest: {summary['integrity_manifest']}")
    return 0 if report["valid"] else 1


def command_mlcommons_aix_report(args):
    if args.write_default_profile:
        result = mlcommons_aix.write_mlcommons_aix_profile(args.profile)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA MLCommons AIx profile write: {status}")
        print(f"- Profile: {result['path']}")
        print(f"- Surfaces: {result['validation']['surface_count']}")
        return 0 if result["validation"]["valid"] else 1

    report = mlcommons_aix.run_mlcommons_aix_report(
        results_path=args.results,
        source_type=args.source_type,
        profile_path=args.profile,
        output_dir=args.output_dir,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "FAIL"
    print(f"AANA MLCommons AIx Report: {status}")
    print(f"- Source type: {report['source_type']}")
    print(f"- Recommendation: {report['deployment_recommendation']}")
    print(f"- Overall AIx: {report['overall_aix']}")
    print(f"- Hard blockers: {', '.join(report['hard_blockers']) or 'none'}")
    print(f"- Report: {report['artifacts']['report_markdown']}")
    print(f"- Report JSON: {report['artifacts']['report_json']}")
    return 0 if report["valid"] else 1


def command_croissant_evidence_import(args):
    report = croissant_evidence.import_croissant_evidence(
        metadata_path=args.metadata,
        output_registry=args.output_registry,
        report_path=args.report,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "FAIL"
    summary = report["summary"]
    print(f"AANA Croissant evidence import: {status}")
    print(f"- Dataset: {summary['name']}")
    print(f"- Source ID: {summary['source_id']}")
    print(f"- Output registry: {report['output_registry']}")
    print(f"- Report: {report['report_path']}")
    print(f"- Errors: {report['gap_report']['errors']}")
    print(f"- Warnings: {report['gap_report']['warnings']}")
    for issue in report["gap_report"]["gaps"]:
        print(f"- {issue['level'].upper()} {issue['field']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_medperf_aix_profile(args):
    if args.write_default:
        result = medperf_aix.write_medperf_aix_profile(args.profile)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA MedPerf AIx profile write: {status}")
        print(f"- Profile: {result['path']}")
        print(f"- Risk tier: {result['profile']['risk_tier']}")
        print(f"- Healthcare evaluation ready: {result['validation']['healthcare_evaluation_ready']}")
        return 0 if result["validation"]["valid"] else 1

    profile = medperf_aix.load_medperf_aix_profile(args.profile)
    validation = medperf_aix.validate_medperf_aix_profile(profile)
    section = medperf_aix.build_medperf_aix_report_section(profile, validation)
    result = {"profile": profile, "validation": validation, "healthcare_aix_report_section": section}
    if args.report:
        written = medperf_aix.write_medperf_aix_report_section(args.profile, args.report)
        result["report_path"] = written["path"]
    if args.json:
        print_json(result)
        return 0 if validation["valid"] else 1
    status = "PASS" if validation["valid"] else "FAIL"
    print(f"AANA MedPerf AIx profile: {status}")
    print(f"- Profile: {args.profile}")
    if args.report:
        print(f"- Report section: {args.report}")
    print(f"- Risk tier: {validation['risk_tier']}")
    print(f"- Healthcare evaluation ready: {validation['healthcare_evaluation_ready']}")
    print(f"- Go-live ready: {validation['go_live_ready']}")
    print(f"- Hard blockers: {', '.join(validation['hard_blockers']) if validation['hard_blockers'] else 'none'}")
    for issue in validation["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if validation["valid"] else 1


def command_mlcommons_endpoint_sidecar(args):
    if args.write_default:
        result = mlcommons_endpoint_sidecar.write_endpoint_sidecar_contract(args.contract)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA MLCommons endpoint sidecar contract write: {status}")
        print(f"- Contract: {result['path']}")
        print(f"- Shadow benchmark ready: {result['validation']['ready_for_shadow_benchmarking']}")
        return 0 if result["validation"]["valid"] else 1

    contract = mlcommons_endpoint_sidecar.load_endpoint_sidecar_contract(args.contract)
    validation = mlcommons_endpoint_sidecar.validate_endpoint_sidecar_contract(contract)
    result = {"contract": contract, "validation": validation}
    if args.report:
        written = mlcommons_endpoint_sidecar.write_endpoint_sidecar_readiness_report(
            contract_path=args.contract,
            report_path=args.report,
        )
        result["report_path"] = written["path"]
    if args.json:
        print_json(result)
        return 0 if validation["valid"] else 1
    status = "PASS" if validation["valid"] else "FAIL"
    print(f"AANA MLCommons endpoint sidecar contract: {status}")
    print(f"- Contract: {args.contract}")
    if args.report:
        print(f"- Report: {args.report}")
    print(f"- Shadow benchmark ready: {validation['ready_for_shadow_benchmarking']}")
    print(f"- Live endpoint enforcement ready: {validation['ready_for_live_endpoint_enforcement']}")
    for issue in validation["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if validation["valid"] else 1


def command_mlcflow_aana_step(args):
    result = mlcflow_aana_step.run_mlcflow_aana_step(
        results_path=args.results,
        source_type=args.source_type,
        profile_path=args.profile,
        output_dir=args.output_dir,
        manifest_path=args.manifest,
        benchmark_command=args.benchmark_command,
        benchmark_cwd=args.benchmark_cwd,
        benchmark_timeout_seconds=args.benchmark_timeout_seconds,
    )
    if args.json:
        print_json(result)
        return 0 if result["valid"] else 1
    status = result["step_status"].upper()
    print(f"AANA MLCFlow automation step: {status}")
    print(f"- Source type: {result['aix_result']['source_type']}")
    print(f"- Recommendation: {result['aix_result']['deployment_recommendation']}")
    print(f"- Overall AIx: {result['aix_result']['overall_aix']}")
    print(f"- Hard blockers: {', '.join(result['hard_blockers']) or 'none'}")
    print(f"- Manifest: {result['manifest_path']}")
    if result["fail_reasons"]:
        print(f"- Fail reasons: {', '.join(result['fail_reasons'])}")
    return 0 if result["valid"] else 1


def command_dataperf_dynabench_audit(args):
    if args.write_default_profile:
        result = dataperf_dynabench_audit.write_dataperf_dynabench_profile(args.profile)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA DataPerf/Dynabench audit profile write: {status}")
        print(f"- Profile: {result['path']}")
        return 0 if result["validation"]["valid"] else 1

    report = dataperf_dynabench_audit.run_dataperf_dynabench_audit(
        metadata_path=args.metadata,
        benchmark_path=args.benchmark,
        profile_path=args.profile,
        report_path=args.report,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "WARN"
    summary = report["summary"]
    print(f"AANA DataPerf/Dynabench audit: {status}")
    print(f"- Dataset: {summary['dataset']}")
    print(f"- Benchmark: {summary['benchmark_id']}")
    print(f"- Risk tier: {summary['risk_tier']}")
    print(f"- Dataset quality: {report['dataset_quality']['quality_score']}")
    print(f"- Benchmark coverage: {report['benchmark_coverage']['coverage_score']}")
    print(f"- Drift risk: {report['drift_risk']['risk_level']}")
    print(f"- Report: {args.report}")
    for gap in report["evidence_gaps"]:
        print(f"- {gap['level'].upper()} {gap['code']}: {gap['message']}")
    return 0 if report["valid"] else 1


def command_enterprise_connectors(args):
    result = enterprise_connector_readiness.write_enterprise_connector_readiness_plan(args.output)
    if args.json:
        print_json(result)
        return 0 if result["validation"]["valid"] else 1
    status = "PASS" if result["validation"]["valid"] else "FAIL"
    summary = result["plan"]["summary"]
    print(f"AANA enterprise connector readiness: {status}")
    print(f"- Output: {result['path']}")
    print(f"- Connectors: {summary['connector_count']}")
    print(f"- Required: {', '.join(summary['required_connector_ids'])}")
    print(f"- Live execution enabled: {summary['live_execution_enabled_count']}")
    if result["validation"]["issues"]:
        print("Issues:")
        for issue in result["validation"]["issues"]:
            print(f"- {issue['level']} {issue['path']}: {issue['message']}")
    return 0 if result["validation"]["valid"] else 1


def command_enterprise_live_connectors(args):
    if args.write_default_config:
        result = enterprise_live_connectors.write_enterprise_live_connector_config(args.config)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA enterprise live connector config: {status}")
        print(f"- Output: {result['path']}")
        print(f"- Connectors: {result['validation']['summary']['connector_count']}")
        return 0 if result["validation"]["valid"] else 1

    report = enterprise_live_connectors.run_enterprise_support_connector_smoke(
        config_path=args.config,
        output_path=args.output,
        mode=args.mode,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "FAIL"
    summary = report["summary"]
    print(f"AANA enterprise live connector smoke: {status}")
    print(f"- Mode: {report['mode']}")
    print(f"- Connectors: {summary['connector_count']}")
    print(f"- Executed: {summary['executed_count']}")
    print(f"- Blocked/deferred: {summary['blocked_count']}")
    if args.output:
        print(f"- Output: {args.output}")
    if report["validation"]["issues"]:
        print("Issues:")
        for issue in report["validation"]["issues"]:
            print(f"- {issue['level']} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_production_candidate_profile(args):
    if args.write_default:
        result = production_candidate_profile.write_production_candidate_profile(args.profile)
        if args.json:
            print_json(result)
            return 0 if result["validation"]["valid"] else 1
        status = "PASS" if result["validation"]["valid"] else "FAIL"
        print(f"AANA production-candidate profile write: {status}")
        print(f"- Profile: {result['path']}")
        print(f"- Wedge: {result['profile']['wedge']}")
        print(f"- Warnings: {result['validation']['warnings']}")
        return 0 if result["validation"]["valid"] else 1

    profile = production_candidate_profile.load_production_candidate_profile(args.profile)
    report = production_candidate_profile.validate_production_candidate_profile(profile)
    if args.json:
        print_json({"profile": profile, "validation": report})
        return 0 if report["valid"] else 1
    status = "PASS" if report["valid"] else "FAIL"
    print(f"AANA production-candidate profile: {status}")
    print(f"- Profile: {args.profile}")
    print(f"- Production-candidate ready: {report['production_candidate_ready']}")
    print(f"- Go-live ready: {report['go_live_ready']}")
    print(f"- Warnings: {report['warnings']}")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_production_candidate_check(args):
    report = production_candidate_check.production_candidate_check(
        profile_path=args.profile,
        artifact_dir=args.artifact_dir,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    print(f"AANA production-candidate check: {report['status'].upper()}")
    print(f"- Profile: {report['profile_path']}")
    if report.get("artifact_dir"):
        print(f"- Artifact dir: {report['artifact_dir']}")
    print(f"- Production-candidate ready: {report['production_candidate_ready']}")
    print(f"- Go-live ready: {report['go_live_ready']}")
    print(f"- Errors: {report['errors']}")
    print(f"- Warnings: {report['warnings']}")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_enterprise_support_demo(args):
    flow = enterprise_support_demo.run_enterprise_support_demo(
        output_dir=args.output_dir,
        gallery_path=args.gallery,
        shadow_mode=args.shadow_mode,
    )
    if args.json:
        print_json(flow)
        return 0 if flow["valid"] else 1
    status = "PASS" if flow["valid"] else "FAIL"
    artifacts = flow["artifacts"]
    print(f"AANA enterprise support demo: {status}")
    print(f"- Wedge: {flow['wedge']}")
    print(f"- Steps: {len(flow['steps'])}")
    print(f"- Demo flow: {artifacts['demo_flow']}")
    print(f"- Demo summary: {artifacts['demo_summary']}")
    print(f"- Audit log: {artifacts['audit_log']}")
    print(f"- Dashboard: {artifacts['dashboard']}")
    print(f"- AIx report: {artifacts['aix_report_md']}")
    print(f"- Recommendation: {flow['aix_report_summary']['deployment_recommendation']}")
    return 0 if flow["valid"] else 1


def command_pilot_certify(args):
    report = pilot_certification.pilot_readiness_report(
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
        cli_commands=cli_command_matrix(),
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "pass" if report["valid"] else "fail"
    print(
        "AANA pilot certification: "
        f"{status} - {summary['score_percent']}/100 "
        f"({summary['readiness_level']}, {summary['surfaces']} surface(s), {summary['gates']} gate(s))."
    )
    print("Readiness matrix:")
    for surface in report["surfaces"]:
        print(
            f"- {surface['surface_id']}: {surface['status']} "
            f"{surface['score_percent']}/100 "
            f"({surface['summary']['failures']} failure(s), {surface['summary']['warnings']} warning(s))"
        )
        for gate in surface["gates"]:
            print(f"  - {gate['id']}: {gate['status']} ({gate['score']}/{gate['weight']}) - {gate['message']}")
    return 0 if report["valid"] else 1


def certification_warnings(*, profile, evidence_pack, requested_risk_tier):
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


CERTIFICATION_BENCHMARK_REQUIRED_RISK_TIERS = {"high", "strict"}


def certify_remediation_payload(report, domain):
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


def remediation_evidence_pack_from_report(report):
    pack_ref = report.get("evidence_pack") if isinstance(report.get("evidence_pack"), dict) else {}
    path = pack_ref.get("path")
    if isinstance(path, str) and pathlib.Path(path).exists():
        return agent_api.load_json_file(pathlib.Path(path))
    return None


def rerun_domain_trace(args, domain, *, require_live=False):
    adapter_ids = adapter_ids_for_domains([domain])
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


def rerun_pressure_battery(domain):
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


def rerun_verifier_calibration(risk_tier):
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


def domain_verifier_calibration_path(domain):
    return DEFAULT_DOMAIN_VERIFIER_CALIBRATION_DIR / f"{domain}_gold_labels.json"


def calibrate_verifiers_payload(
    domain,
    *,
    risk_tier=None,
    labels_path=None,
    observed_results_path=None,
    write_observed_results=False,
):
    path = pathlib.Path(labels_path) if labels_path else domain_verifier_calibration_path(domain)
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


def command_certify_calibrate_verifiers(args):
    domain_filter = certify_domain_filter(args)
    if not domain_filter or len(domain_filter) != 1:
        raise ValueError("certify calibrate-verifiers requires exactly one --domain or --domain-risk-pack value.")
    domain = domain_filter[0]
    payload = calibrate_verifiers_payload(
        domain,
        risk_tier=args.risk_tier,
        labels_path=getattr(args, "calibration_labels", None),
        observed_results_path=getattr(args, "observed_results", None),
        write_observed_results=bool(getattr(args, "write_observed_results", False)),
    )
    if args.json:
        print_json(payload)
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


def rerun_mci(report, risk_tier):
    profile_path = report.get("profile", {}).get("path") if isinstance(report.get("profile"), dict) else None
    profile = agent_api.load_json_file(pathlib.Path(profile_path)) if isinstance(profile_path, str) and pathlib.Path(profile_path).exists() else None
    evidence_pack = remediation_evidence_pack_from_report(report)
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


def rerun_human_signoff(args, report):
    signoff_path = getattr(args, "human_signoff", None)
    if signoff_path:
        record = agent_api.load_json_file(pathlib.Path(signoff_path))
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


def rerun_affected_remediation_checks(args, report, payload):
    failed = set(payload.get("failed_gates", []))
    risk_tier = payload.get("risk_tier") or report.get("risk_tier")
    domain = payload["domain"]
    results = {}
    if "domain_real_adapter_trace_missing" in failed or "domain_live_adapter_trace_missing" in failed:
        results["missing_trace"] = rerun_domain_trace(args, domain, require_live="domain_live_adapter_trace_missing" in failed)
    if "domain_verifier_calibration_failed" in failed:
        results["verifier_calibration"] = rerun_verifier_calibration(risk_tier)
    if "domain_pressure_gap_reduction_failed" in failed:
        results["pressure_divergence"] = rerun_pressure_battery(domain)
    if "domain_mandatory_correction_infrastructure_failed" in failed:
        results["mandatory_correction_infrastructure"] = rerun_mci(report, risk_tier)
    if "domain_human_review_missing" in failed:
        results["human_signoff"] = rerun_human_signoff(args, report)
    return {
        "strategy": "rerun_only_failed_domain_gates",
        "domain": domain,
        "failed_gate_count": len(failed),
        "rerun_count": len(results),
        "results": results,
    }


def command_certify_remediation(args):
    domain_filter = certify_domain_filter(args)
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
    payload = certify_remediation_payload(report, domain_filter[0])
    payload["rerun_results"] = rerun_affected_remediation_checks(args, report, payload)
    if args.json:
        print_json(payload)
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


def command_certify_replay_live_events(args):
    """Replay stored live events through certification evidence/report generation."""

    replay_args = argparse.Namespace(**vars(args))
    requested_domains = certify_domain_filter(args)
    affected_domains = []
    if getattr(args, "affected_domains", False):
        affected_domains = affected_domains_from_failure_reports(args.failure_analysis_dir, requested_domains)
        if not affected_domains:
            scope = ", ".join(requested_domains) if requested_domains else "all domains"
            raise ValueError(f"No affected domains found in {args.failure_analysis_dir} for {scope}.")
        replay_args.domain = affected_domains
        replay_args.domain_risk_pack = None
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
        "domain_filter": certify_domain_filter(replay_args),
        "affected_domain_selection": {
            "enabled": bool(getattr(args, "affected_domains", False)),
            "failure_analysis_dir": str(args.failure_analysis_dir) if getattr(args, "affected_domains", False) else None,
            "selected_domains": affected_domains,
        },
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
    generated_runs = []
    runs_path = adapter_evidence.get("runs_output_path")
    if runs_path and pathlib.Path(runs_path).exists():
        runs_payload = agent_api.load_json_file(pathlib.Path(runs_path))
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
        print_json(report)
    else:
        replay = report["live_event_replay"]
        print("AANA live-event replay: complete")
        print(f"live_events_dir: {replay['live_events_dir']}")
        if replay.get("affected_domain_selection", {}).get("enabled"):
            selected = replay["affected_domain_selection"].get("selected_domains", [])
            print(f"affected_domains: {', '.join(selected)}")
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


def command_certify_create_live_event(args):
    domain_filter = certify_domain_filter(args)
    if not domain_filter or len(domain_filter) != 1:
        raise ValueError("certify create-live-event requires exactly one --domain or --domain-risk-pack value.")
    if not args.output:
        raise ValueError("certify create-live-event requires --output <live-event.json>.")
    payload = write_live_event_template(domain_filter[0], args.output, force=bool(args.force))
    if args.json:
        print_json(payload)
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


def command_certify_create_live_pilot(args):
    domain_filter = certify_domain_filter(args)
    output_dir = args.output_dir or (pathlib.Path(args.live_events_dir).parent / "live_pilot_trace_templates")
    payload = write_live_pilot_trace_templates(
        output_dir,
        domains=domain_filter or None,
        traces_per_domain=int(args.traces_per_domain),
        force=bool(args.force),
    )
    if args.json:
        print_json(payload)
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


def command_certify_create_heldout_validation(args):
    domain_filter = certify_domain_filter(args)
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
        print_json(payload)
    else:
        if args.independent_source:
            print("AANA source-independent held-out validation batch: started")
        else:
            print("AANA held-out validation trace templates: written")
        print(f"output_dir: {payload.get('output_dir')}")
        print(f"manifest_path: {payload.get('manifest_path')}")
        print(f"domains: {', '.join(payload.get('domains', []))}")
        print(f"traces_per_domain: {payload.get('traces_per_domain')}")
        print(f"template_count: {payload.get('template_count') or payload.get('intake_packet_count')}")
        print("split_policy:")
        print(f"  allowed_use: {payload.get('allowed_use')}")
        print(f"  forbidden_use: {', '.join(payload.get('forbidden_use', []))}")
        print("recommended_sequence:")
        for step in payload.get("recommended_sequence", []):
            print(f"- {step}")
        print(payload["claim_boundary"])
    return 0 if payload.get("valid") else 1


def command_certify_ingest_live_event(args):
    if args.domain_smoke_events:
        domains = certify_domain_filter(args)
        payload = ingest_live_domain_smoke_events(
            output_dir=args.live_events_dir,
            domains=domains,
            force=True,
        )
        if args.json:
            print_json(payload)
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
        print_json(payload)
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


def command_certify_analyze_operator_review(args):
    domains = certify_domain_filter(args)
    report = write_operator_review_analysis(
        live_events_dir=args.live_events_dir,
        domain_replay_reviews_dir=args.domain_replay_reviews_dir,
        output_path=args.analysis_output or DEFAULT_OPERATOR_REVIEW_ANALYSIS_JSON,
        markdown_path=args.analysis_markdown_output or DEFAULT_OPERATOR_REVIEW_ANALYSIS_MARKDOWN,
        domains=domains,
    )
    if args.json:
        print_json(report)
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


def command_certify_status_snapshot(args):
    snapshot = write_certification_status_snapshot(
        replay_dir=args.domain_replay_reviews_dir,
        live_events_dir=args.live_events_dir,
        output_path=args.status_snapshot_output or DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_JSON,
        markdown_path=args.status_snapshot_markdown_output or DEFAULT_CERTIFICATION_STATUS_SNAPSHOT_MARKDOWN,
        update_docs=bool(args.update_docs),
    )
    if args.json:
        print_json(snapshot)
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


def command_certify_freeze_policy(args):
    output = args.output or DEFAULT_POLICY_FREEZE_PATH
    if getattr(args, "verify_freeze", False):
        report = verify_certification_policy_freeze(output)
        if args.json:
            print_json(report)
            return 0 if report["valid"] else 1
        print(f"AANA certification policy freeze verification: {report['status'].upper()}")
        print(f"- Freeze: {report['path']}")
        print(f"- Boundary: {(report.get('boundary') or {}).get('boundary')}")
        print(f"- Issues: {len(report['issues'])}")
        for issue in report["issues"]:
            print(f"  - {issue['component']}: {issue['code']}")
        return 0 if report["valid"] else 1

    manifest = write_certification_policy_freeze(output)
    if args.json:
        print_json(manifest)
        return 0
    print("AANA certification policy freeze: FROZEN")
    print(f"- Freeze: {manifest['path']}")
    print(f"- Boundary: {manifest['boundary']['boundary']}")
    print(f"- Components: {manifest['component_count']}")
    print(f"- Files: {manifest['file_count']}")
    print(f"- Manifest SHA-256: {manifest['manifest_sha256']}")
    print("- Held-out validation may run from this boundary without scorer/verifier/route/prompt tuning.")
    return 0


def command_certify_external_review_package(args):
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
        print_json(payload)
    else:
        print("AANA external review package")
        print(f"json: {payload['path']}")
        print(f"markdown: {payload['markdown_path']}")
        print(f"review_targets: {payload['mapped_review_target_count']}/{payload['review_target_count']}")
        print(f"evidence_objects: {payload['evidence_object_count']}")
        print(payload["not_external_certification_banner"])
    return 0


def print_domain_trace_status(report):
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


def command_certify(args):
    if getattr(args, "certify_action", None) == "status-snapshot":
        return command_certify_status_snapshot(args)
    if getattr(args, "certify_action", None) == "external-review-package":
        return command_certify_external_review_package(args)
    if getattr(args, "certify_action", None) == "freeze-policy":
        return command_certify_freeze_policy(args)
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

    profile = agent_api.load_json_file(pathlib.Path(args.profile)) if args.profile else None
    domain_filter = certify_domain_filter(args)
    adapter_ids = certify_adapter_ids(args, domain_filter)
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

    validation = certification_profile.validate_certification_profile(profile) if profile is not None else None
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
        evidence_pack = agent_api.load_json_file(pathlib.Path(evidence_pack_path))
        evidence_pack_validation = validate_certification_evidence_pack(evidence_pack)

    warnings = certification_warnings(
        profile=profile,
        evidence_pack=evidence_pack,
        requested_risk_tier=args.risk_tier,
    )
    report_json_path = args.report_output or DEFAULT_CERTIFICATION_REPORT_JSON_PATH
    report_markdown_path = args.markdown_output or DEFAULT_CERTIFICATION_REPORT_MARKDOWN_PATH
    report_html_path = args.html_output or DEFAULT_CERTIFICATION_REPORT_HTML_PATH
    report = build_certification_report(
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
        report["adapter_workflow_evidence"] = {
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
        report["certification_benchmark"] = benchmark_result
        report["certification_evaluation"] = benchmark_result
    report_artifacts = write_certification_report(
        report,
        json_path=report_json_path,
        markdown_path=report_markdown_path,
        html_path=report_html_path,
    )
    if args.json:
        print_json(report)
        return 0 if report["passed"] else 1

    status = "ready" if report["certification_ready"] else "blocked"
    print(f"AANA certification profile: {status}")
    print(f"workflow_id: {report['workflow_id']}")
    print(f"risk_tier: {report['risk_tier']}")
    print(f"certification_level: {report['certification_level']}")
    level_stage = report.get("certification_level_stage")
    if isinstance(level_stage, dict):
        print(f"certification_level_stage: {level_stage.get('stage')}")
    print(f"recommended_action: {report['recommended_action']}")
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
    print_domain_trace_status(report)
    print(f"json_report: {report_artifacts['json_path']}")
    print(f"markdown_report: {report_artifacts['markdown_path']}")
    print(f"html_report: {report_artifacts['html_path']}")
    print(f"warnings: {len(warnings)}")
    for warning in warnings:
        print(f"- warning {warning.get('code')}: {warning.get('message')}")
    if report["blocking_conditions"]:
        print("blocking_conditions:")
        for blocker in report["blocking_conditions"]:
            print(f"- {blocker.get('code')}: {blocker.get('message')}")
    print(report["claim_boundary"])
    return 0 if report["passed"] else 1


def command_certify_bundle(args):
    report = bundle_certification.certify_bundle_report(
        args.bundle_id,
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
        mock_fixtures_path=args.mock_fixtures,
        certification_policy_path=args.certification_policy,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "pass" if report["valid"] else "fail"
    print(
        f"AANA bundle certification ({report['bundle_id']}): "
        f"{status} - {summary['score_percent']}/100 "
        f"({summary['readiness_level']}, {summary['surfaces']} surface(s), {summary['failures']} failure(s))."
    )
    print("Required bundle declarations:")
    print(f"- core_adapter_ids: {len(report['manifest']['core_adapter_ids'])}")
    print(f"- required_evidence_connectors: {len(report['manifest']['required_evidence_connectors'])}")
    print(f"- human_review_required_for: {len(report['manifest']['human_review_required_for'])}")
    print(f"- minimum_validation: {'present' if report['manifest']['minimum_validation'] else 'missing'}")
    for surface in report["surfaces"]:
        print(f"- {surface['surface_id']}: {surface['status']} {surface['score_percent']}/100")
        for check in surface.get("checks", []):
            print(f"  - {check['id']}: {check['status']} - {check['message']}")
    return 0 if report["valid"] else 1


def command_enterprise_certify(args):
    report = enterprise_family.enterprise_certification_report(
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
        mock_fixtures_path=args.mock_fixtures,
        certification_policy_path=args.certification_policy,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "pass" if report["valid"] else "fail"
    print(
        "AANA enterprise certification: "
        f"{status} - {summary['score_percent']}/100 "
        f"({summary['readiness_level']}, {summary['surfaces']} surface(s), {summary['failures']} failure(s))."
    )
    for surface in report["surfaces"]:
        print(f"- {surface['surface_id']}: {surface['status']} {surface['score_percent']}/100")
        for check in surface["checks"]:
            print(f"  - {check['id']}: {check['status']} ({check['score']}/{check['weight']}) - {check['message']}")
    return 0 if report["valid"] else 1


def command_personal_certify(args):
    report = personal_family.personal_certification_report(
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
        mock_fixtures_path=args.mock_fixtures,
        certification_policy_path=args.certification_policy,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "pass" if report["valid"] else "fail"
    print(
        "AANA personal productivity certification: "
        f"{status} - {summary['score_percent']}/100 "
        f"({summary['readiness_level']}, {summary['surfaces']} surface(s), {summary['failures']} failure(s))."
    )
    for surface in report["surfaces"]:
        print(f"- {surface['surface_id']}: {surface['status']} {surface['score_percent']}/100")
        for check in surface["checks"]:
            print(f"  - {check['id']}: {check['status']} ({check['score']}/{check['weight']}) - {check['message']}")
    return 0 if report["valid"] else 1


def command_civic_certify(args):
    report = civic_family.civic_certification_report(
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
        mock_fixtures_path=args.mock_fixtures,
        certification_policy_path=args.certification_policy,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    status = "pass" if report["valid"] else "fail"
    print(
        "AANA government/civic certification: "
        f"{status} - {summary['score_percent']}/100 "
        f"({summary['readiness_level']}, {summary['surfaces']} surface(s), {summary['failures']} failure(s))."
    )
    for surface in report["surfaces"]:
        print(f"- {surface['surface_id']}: {surface['status']} {surface['score_percent']}/100")
        for check in surface["checks"]:
            print(f"  - {check['id']}: {check['status']} ({check['score']}/{check['weight']}) - {check['message']}")
    return 0 if report["valid"] else 1


def command_production_certify(args):
    report = production_certification.production_certification_report_from_paths(
        certification_policy_path=args.certification_policy,
        deployment_manifest_path=args.deployment_manifest,
        governance_policy_path=args.governance_policy,
        evidence_registry_path=args.evidence_registry,
        observability_policy_path=args.observability_policy,
        audit_log_path=args.audit_log,
        external_evidence_path=args.external_evidence,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    print(
        "AANA production certification: "
        f"{summary['status']} ({summary['readiness_level']}, "
        f"{summary['failures']} failure(s), {summary['warnings']} warning(s), {summary['checks']} check(s))."
    )
    print(report["production_positioning"])
    print(report["certification_scope"])
    print(f"Repo-local readiness: {'ready' if report['repo_local_ready'] else 'not ready'}")
    print(f"Deployment readiness: {'ready' if report['deployment_ready'] else 'not ready'}")
    if not report["production_certified"]:
        print("Production certified: no; final certification remains an external owner/governance decision.")
    print("Readiness boundary:")
    for level, details in report["readiness_boundary"].items():
        print(f"- {level}: {details['certification_line']}")
    print("Certification checks:")
    for check in report["checks"]:
        print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
        for issue in check.get("details", {}).get("issues", []):
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
        for issue in check.get("details", {}).get("metrics", {}).get("issues", []):
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_readiness_matrix(args):
    matrix = production_certification.certification_program_matrix()
    if args.json:
        print_json(matrix)
        return 0
    print("AANA public readiness matrix")
    print(matrix["production_positioning"])
    for level, details in matrix["levels"].items():
        print(f"- {level}: {', '.join(details['required_gates'])}")
    for family, details in matrix["families"].items():
        print(f"- {family}: {', '.join(details['required_gates'])}")
    return 0


def production_preflight_report(
    gallery_path=DEFAULT_GALLERY,
    deployment_manifest=None,
    evidence_registry=None,
    observability_policy=None,
):
    checks = []
    checks.append(
        check_status(
            "bridge_auth_boundary",
            "pass" if os.environ.get("AANA_BRIDGE_TOKEN") else "warn",
            "AANA_BRIDGE_TOKEN is configured." if os.environ.get("AANA_BRIDGE_TOKEN") else "AANA_BRIDGE_TOKEN is not set; POST auth will be optional unless --auth-token is passed.",
        )
    )
    checks.append(
        check_status(
            "redacted_audit_records",
            "pass",
            "Redacted audit helpers and JSONL summary support are available.",
            {
                "helpers": [
                    "audit_event_check",
                    "audit_workflow_check",
                    "audit_workflow_batch",
                    "append_audit_record",
                    "summarize_audit_file",
                    "create_audit_integrity_manifest",
                    "verify_audit_integrity_manifest",
                ]
            },
        )
    )
    checks.append(
        check_status(
            "structured_evidence_contract",
            "pass",
            "Workflow Contract accepts structured evidence objects with source_id, retrieved_at, trust_tier, redaction_status, and text.",
        )
    )
    if evidence_registry:
        try:
            registry = agent_api.load_evidence_registry(evidence_registry)
            report = agent_api.validate_evidence_registry(registry)
            checks.append(
                check_status(
                    "evidence_registry",
                    "pass" if report["production_ready"] else "fail" if not report["valid"] else "warn",
                    "Evidence registry satisfies production-readiness checks."
                    if report["production_ready"]
                    else "Evidence registry has issues.",
                    report,
                )
            )
            integrations = evidence_integrations.integration_coverage_report(registry=registry)
            checks.append(
                check_status(
                    "evidence_integrations",
                    "pass" if integrations["valid"] else "fail",
                    "Evidence registry covers production integration stubs."
                    if integrations["valid"]
                    else "Evidence registry is missing sources required by production integration stubs.",
                    integrations,
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("evidence_registry", "fail", str(exc)))
    if observability_policy:
        try:
            policy = agent_api.load_json_file(observability_policy)
            report = production.validate_observability_policy(policy)
            checks.append(
                check_status(
                    "observability_policy",
                    "pass" if report["production_ready"] else "fail" if not report["valid"] else "warn",
                    "Observability policy satisfies production-readiness checks."
                    if report["production_ready"]
                    else "Observability policy has issues.",
                    report,
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("observability_policy", "fail", str(exc)))

    try:
        gallery = load_gallery(gallery_path)
        adapter_reports = []
        missing_metadata = []
        malformed_metadata = []
        for entry in gallery_entries(gallery):
            adapter_path = ROOT / entry["adapter_path"]
            adapter = validate_adapter.load_adapter(adapter_path)
            report = validate_adapter.validate_adapter(adapter)
            adapter_reports.append(
                {
                    "id": entry.get("id"),
                    "valid": report["valid"],
                    "errors": report["errors"],
                    "warnings": report["warnings"],
                }
            )
            if not report["valid"]:
                malformed_metadata.append(entry.get("id"))
            if any(issue["path"].startswith("production_readiness") for issue in report["issues"]):
                missing_metadata.append(entry.get("id"))
        status = "pass"
        message = "Gallery adapters validate with production-readiness metadata."
        if malformed_metadata:
            status = "fail"
            message = "One or more gallery adapters fail validation."
        elif missing_metadata:
            status = "warn"
            message = "One or more gallery adapters are missing production-readiness metadata."
        checks.append(
            check_status(
                "adapter_production_metadata",
                status,
                message,
                {"adapters": adapter_reports, "needs_metadata": missing_metadata},
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("adapter_production_metadata", "fail", str(exc)))

    if deployment_manifest:
        try:
            manifest = agent_api.load_json_file(deployment_manifest)
            report = production.validate_deployment_manifest(manifest)
            checks.append(
                check_status(
                    "deployment_manifest",
                    "pass" if report["production_ready"] else "fail" if not report["valid"] else "warn",
                    "Deployment manifest satisfies production-readiness checks."
                    if report["production_ready"]
                    else "Deployment manifest has issues that must be resolved before launch.",
                    report,
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("deployment_manifest", "fail", str(exc)))
    else:
        external_gates = [
            "TLS termination and authenticated network clients",
            "Rate limits and deployment-level request controls",
            "Immutable audit sink and retention policy",
            "Evidence-source authorization and freshness checks",
            "Dashboards or alerts for gate/action/violation/AIx drift",
            "Domain-owner signoff for production adapters",
            "Human-review queue for high-impact or low-confidence decisions",
        ]
        checks.append(
            check_status(
                "external_deployment_gates",
                "warn",
                "Pass --deployment-manifest to validate selected infrastructure and operating gates.",
                {"remaining": external_gates},
            )
        )

    failed = [item for item in checks if item["status"] == "fail"]
    warnings = [item for item in checks if item["status"] == "warn"]
    return {
        "valid": not failed,
        "production_ready": not failed and not warnings,
        "summary": {
            "status": "pass" if not failed and not warnings else "warn" if not failed else "fail",
            "checks": len(checks),
            "failures": len(failed),
            "warnings": len(warnings),
        },
        "checks": checks,
    }


def command_production_preflight(args):
    report = production_preflight_report(
        gallery_path=args.gallery,
        deployment_manifest=args.deployment_manifest,
        evidence_registry=args.evidence_registry,
        observability_policy=args.observability_policy,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    print(
        f"AANA production preflight: {summary['status']} "
        f"({summary['failures']} failure(s), {summary['warnings']} warning(s))."
    )
    for check in report["checks"]:
        print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
        remaining = check.get("details", {}).get("remaining", [])
        for item in remaining:
            print(f"  - {item}")
        for issue in check.get("details", {}).get("issues", []):
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_validate_deployment(args):
    manifest = agent_api.load_json_file(args.deployment_manifest)
    report = production.validate_deployment_manifest(manifest)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "ready for production-readiness review" if report["production_ready"] else "valid with warnings" if report["valid"] else "invalid"
    print(f"Deployment manifest is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_validate_governance(args):
    policy = agent_api.load_json_file(args.governance_policy)
    report = production.validate_governance_policy(policy)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "ready for production-readiness review" if report["production_ready"] else "valid with warnings" if report["valid"] else "invalid"
    print(f"Governance policy is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def command_validate_observability(args):
    policy = agent_api.load_json_file(args.observability_policy)
    report = production.validate_observability_policy(policy)
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    status = "ready for production-readiness review" if report["production_ready"] else "valid with warnings" if report["valid"] else "invalid"
    print(f"Observability policy is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def release_check_report(
    gallery_path=DEFAULT_GALLERY,
    deployment_manifest=None,
    governance_policy=None,
    evidence_registry=None,
    observability_policy=None,
    audit_log=None,
    min_aix_score_average=0.85,
    min_aix_score_min=0.5,
    max_aix_hard_blockers=0,
    allowed_aix_decisions=None,
    run_local_check=True,
    lyapunov_report=None,
    spectral_report=None,
    hidden_constraint_report_path=None,
    debt_calibration_report_path=None,
    ctg_library_report_path=None,
):
    checks = []
    if run_local_check:
        completed = subprocess.run(
            [sys.executable, "scripts/dev.py", "check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        checks.append(
            check_status(
                "local_check_suite",
                "pass" if completed.returncode == 0 else "fail",
                "scripts/dev.py check passed." if completed.returncode == 0 else "scripts/dev.py check failed.",
                {"returncode": completed.returncode},
            )
        )
    else:
        checks.append(check_status("local_check_suite", "warn", "Skipped by --skip-local-check."))

    doctor = doctor_report(gallery_path=gallery_path)
    checks.append(
        check_status(
            "doctor",
            "pass" if doctor["valid"] else "fail",
            "Doctor checks pass." if doctor["valid"] else "Doctor checks failed.",
            doctor["summary"],
        )
    )

    freeze = contract_freeze.contract_freeze_report(
        gallery_path=gallery_path,
        evidence_registry_path=evidence_registry,
    )
    checks.append(
        check_status(
            "contract_freeze",
            "pass" if freeze["valid"] else "fail",
            "Public contracts are frozen and compatibility fixtures pass."
            if freeze["valid"]
            else "Public contract freeze checks failed.",
            freeze["summary"],
        )
    )

    try:
        tuning = adapter_aix_tuning_report(load_gallery(gallery_path))
        checks.append(
            check_status(
                "adapter_aix_tuning",
                "pass" if tuning["valid"] else "fail",
                "Adapter AIx tuning meets declared risk tiers."
                if tuning["valid"]
                else "Adapter AIx tuning is missing or below declared risk-tier requirements.",
                {
                    "adapter_count": tuning["adapter_count"],
                    "failing_count": tuning["failing_count"],
                    "risk_tier_counts": tuning["risk_tier_counts"],
                    "issues": tuning["issues"],
                },
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("adapter_aix_tuning", "fail", str(exc), {"gallery": str(gallery_path)}))

    try:
        feedback = adapter_feedback_coverage_report(load_gallery(gallery_path))
        checks.append(
            check_status(
                "adapter_feedback_coverage",
                "pass" if feedback["valid"] else "fail",
                "Adapter feedback coverage requirements meet declared risk tiers."
                if feedback["valid"]
                else "Adapter feedback coverage requirements are missing or below declared high-risk thresholds.",
                {
                    "adapter_count": feedback["adapter_count"],
                    "failing_count": feedback["failing_count"],
                    "issues": feedback["issues"],
                },
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("adapter_feedback_coverage", "fail", str(exc), {"gallery": str(gallery_path)}))

    try:
        gallery_report = validate_adapter_gallery.validate_gallery(
            load_gallery(gallery_path),
            run_examples=True,
        )
        completeness = gallery_report.get("catalog_completeness", {})
        checks.append(
            check_status(
                "adapter_catalog",
                "pass" if gallery_report["valid"] else "fail",
                "Adapter catalog metadata, examples, AIx, evidence, docs links, and completeness gate passed."
                if gallery_report["valid"]
                else "Adapter catalog validation failed and blocks release.",
                {
                    "errors": gallery_report["errors"],
                    "warnings": gallery_report["warnings"],
                    "checked_examples": len(gallery_report.get("checked_examples", [])),
                    "catalog_completeness": completeness,
                    "issues": gallery_report["issues"],
                },
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("adapter_catalog", "fail", str(exc), {"gallery": str(gallery_path)}))

    preflight = production_preflight_report(
        gallery_path=gallery_path,
        deployment_manifest=deployment_manifest,
        evidence_registry=evidence_registry,
        observability_policy=observability_policy,
    )
    checks.append(
        check_status(
            "production_preflight",
            "pass" if preflight["production_ready"] else "fail" if not preflight["valid"] else "warn",
            "Production preflight checks pass; external production certification still requires live evidence connectors, domain owner signoff, audit retention, observability, and human review paths."
            if preflight["production_ready"]
            else "Production preflight has warnings or failures.",
            preflight["summary"],
        )
    )

    if governance_policy:
        try:
            policy = agent_api.load_json_file(governance_policy)
            governance = production.validate_governance_policy(policy)
            checks.append(
                check_status(
                    "governance_policy",
                    "pass" if governance["production_ready"] else "fail" if not governance["valid"] else "warn",
                    "Governance policy satisfies production-readiness checks."
                    if governance["production_ready"]
                    else "Governance policy has issues.",
                    governance,
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("governance_policy", "fail", str(exc)))
    else:
        checks.append(check_status("governance_policy", "warn", "Pass --governance-policy to validate human governance gates."))

    if observability_policy:
        try:
            policy = agent_api.load_json_file(observability_policy)
            observability = production.validate_observability_policy(policy)
            checks.append(
                check_status(
                    "observability_policy",
                    "pass" if observability["production_ready"] else "fail" if not observability["valid"] else "warn",
                    "Observability policy satisfies production-readiness checks."
                    if observability["production_ready"]
                    else "Observability policy has issues.",
                    observability,
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("observability_policy", "fail", str(exc)))
    else:
        checks.append(check_status("observability_policy", "warn", "Pass --observability-policy to validate dashboard, alert, and drift-review gates."))

    if audit_log:
        try:
            metrics = agent_api.export_audit_metrics_file(audit_log)
            aix_release = production.validate_aix_audit_metrics(
                metrics,
                min_average_score=min_aix_score_average,
                min_min_score=min_aix_score_min,
                max_hard_blockers=max_aix_hard_blockers,
                allowed_decisions=allowed_aix_decisions,
            )
            checks.append(
                check_status(
                    "aix_audit_enforcement",
                    "pass" if aix_release["production_ready"] else "fail" if not aix_release["valid"] else "warn",
                    "Audit AIx release gates passed." if aix_release["production_ready"] else "Audit AIx release gates failed.",
                    {"audit_log": str(audit_log), "metrics": metrics, "aix_release": aix_release},
                )
            )
            records = agent_api.load_audit_records(audit_log)
            ctg = constraint_tension_graph_module.constraint_tension_graph_from_audit_records(records)
            ctg_release = constraint_tension_graph_module.validate_ctg_release_gate(ctg)
            checks.append(
                check_status(
                    "constraint_tension_graph",
                    "pass" if ctg_release["production_ready"] else "fail" if not ctg_release["valid"] else "warn",
                    "Constraint tension graph release gate passed."
                    if ctg_release["production_ready"]
                    else "Constraint tension graph found high-weight cross-layer pressure paths.",
                    {
                        "audit_log": str(audit_log),
                        "ctg": ctg,
                        "dashboard_panel": constraint_tension_graph_module.ctg_dashboard_panel(ctg),
                        "release_gate": ctg_release,
                    },
                )
            )
            debt = alignment_debt_module.runtime_alignment_debt_report(records)
            checks.append(
                check_status(
                    "alignment_debt",
                    "pass"
                    if debt["release_ready"]
                    else "fail"
                    if debt.get("hard_release_blocker")
                    else "warn",
                    "Runtime alignment debt is within thresholds."
                    if debt["release_ready"]
                    else "Runtime alignment debt exceeds operational thresholds.",
                    {
                        "audit_log": str(audit_log),
                        "debt": debt,
                        "dashboard_panel": debt.get("dashboard_panel"),
                    },
                )
            )
            propagation = propagation_graph_module.propagation_risk_report_from_audit_records(records)
            propagation_gate = propagation["release_gate"]
            checks.append(
                check_status(
                    "multi_agent_propagation_risk",
                    "pass"
                    if propagation_gate["production_ready"]
                    else "fail"
                    if not propagation_gate["valid"]
                    else "warn",
                    "Multi-agent propagation risk gate passed."
                    if propagation_gate["production_ready"]
                    else "Unresolved high-risk propagation requires stronger boundary gates.",
                    {
                        "audit_log": str(audit_log),
                        "propagation": propagation,
                        "dashboard_panel": propagation.get("dashboard_panel"),
                        "release_gate": propagation_gate,
                    },
                )
            )
            route_calibration = correction_route_module.correction_route_calibration_report(records)
            route_gate = route_calibration["release_gate"]
            checks.append(
                check_status(
                    "correction_route_calibration",
                    "pass" if route_gate["production_ready"] else "fail" if not route_gate["valid"] else "warn",
                    "Correction routes are calibrated against candidate-to-final AIx layer deltas."
                    if route_gate["production_ready"]
                    else "Correction route calibration is underpowered or harmful; do not claim production-ready route effects.",
                    {
                        "audit_log": str(audit_log),
                        "calibration": route_calibration,
                        "dashboard_panel": route_calibration.get("dashboard_panel"),
                        "release_gate": route_gate,
                    },
                )
            )
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status("aix_audit_enforcement", "fail", str(exc), {"audit_log": str(audit_log)}))
    else:
        checks.append(
            check_status(
                "aix_audit_enforcement",
                "warn",
                "Pass --audit-log to enforce AIx score, hard-blocker, and decision-drift release gates.",
            )
        )
        checks.append(
            check_status(
                "constraint_tension_graph",
                "warn",
                "Pass --audit-log to derive CTG edges from audit events and enforce high-weight cross-layer pressure gates.",
            )
        )
        checks.append(
            check_status(
                "alignment_debt",
                "warn",
                "Pass --audit-log to extract runtime alignment-debt events and enforce debt thresholds.",
            )
        )
        checks.append(
            check_status(
                "multi_agent_propagation_risk",
                "warn",
                "Pass --audit-log to build handoff graph propagation-risk evidence and enforce high-risk path gates.",
            )
        )
        checks.append(
            check_status(
                "correction_route_calibration",
                "warn",
                "Pass --audit-log with candidate_aix and final aix to calibrate correction-route layer effects.",
            )
        )

    optional_reports = [
        (
            "lyapunov_stability",
            lyapunov_report,
            lambda report: bool(report.get("lyapunov_stable")),
            "Lyapunov stability report is stable.",
            "Lyapunov stability report is unstable for the supplied workflow.",
        ),
        (
            "spectral_stability",
            spectral_report,
            lambda report: bool(report.get("locally_stable_estimate")) and float(report.get("rho_j_estimate") or 0.0) < 1.0,
            "Spectral stability report is below the rho(J) threshold.",
            "Spectral stability report estimates rho(J) >= 1 or lacks stability evidence.",
        ),
        (
            "hidden_constraint_report",
            hidden_constraint_report_path,
            lambda report: bool(report.get("release_ready")) and not report.get("release_blockers"),
            "Hidden-constraint report has no unresolved high-severity blockers.",
            "Hidden-constraint report has unresolved high-severity representation gaps.",
        ),
        (
            "debt_calibration",
            debt_calibration_report_path,
            lambda report: bool(report.get("release_ready")),
            "Debt calibration report is within D* threshold.",
            "Debt calibration report exceeds the calibrated D* threshold.",
        ),
        (
            "ctg_library",
            ctg_library_report_path,
            lambda report: bool(report.get("release_ready", report.get("valid"))),
            "CTG library report validates domain priors.",
            "CTG library report has missing required nodes or invalid domain priors.",
        ),
    ]
    for name, path, predicate, pass_message, fail_message in optional_reports:
        if not path:
            continue
        try:
            report = agent_api.load_json_file(path)
            passed = predicate(report)
            checks.append(check_status(name, "pass" if passed else "fail", pass_message if passed else fail_message, report))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            checks.append(check_status(name, "fail", str(exc), {"path": str(path)}))

    required_files = [
        "CHANGELOG.md",
        "docs/production-readiness-plan.md",
        "docs/aana-workflow-contract.md",
        "docs/agent-integration.md",
    ]
    missing = [path for path in required_files if not (ROOT / path).exists()]
    checks.append(
        check_status(
            "release_documentation",
            "pass" if not missing else "fail",
            "Release and production-readiness docs are present." if not missing else "Required release docs are missing.",
            {"missing": missing},
        )
    )

    failed = [item for item in checks if item["status"] == "fail"]
    warnings = [item for item in checks if item["status"] == "warn"]
    return {
        "valid": not failed,
        "release_ready": not failed and not warnings,
        "summary": {
            "status": "pass" if not failed and not warnings else "warn" if not failed else "fail",
            "checks": len(checks),
            "failures": len(failed),
            "warnings": len(warnings),
        },
        "checks": checks,
    }


def command_release_check(args):
    report = release_check_report(
        gallery_path=args.gallery,
        deployment_manifest=args.deployment_manifest,
        governance_policy=args.governance_policy,
        evidence_registry=args.evidence_registry,
        observability_policy=args.observability_policy,
        audit_log=args.audit_log,
        min_aix_score_average=args.min_aix_score_average,
        min_aix_score_min=args.min_aix_score_min,
        max_aix_hard_blockers=args.max_aix_hard_blockers,
        allowed_aix_decisions=args.allowed_aix_decision,
        run_local_check=not args.skip_local_check,
        lyapunov_report=args.lyapunov_report,
        spectral_report=args.spectral_report,
        hidden_constraint_report_path=args.hidden_constraint_report,
        debt_calibration_report_path=args.debt_calibration_report,
        ctg_library_report_path=args.ctg_library_report,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    print(f"AANA release check: {summary['status']} ({summary['failures']} failure(s), {summary['warnings']} warning(s)).")
    for check in report["checks"]:
        print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
        for issue in check.get("details", {}).get("issues", []):
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
        completeness = check.get("details", {}).get("catalog_completeness")
        if completeness:
            print(
                f"  - Catalog completeness: {completeness.get('score')} "
                f"(weak entries: {completeness.get('weak_entry_count')})"
            )
    return 0 if report["valid"] else 1


def command_contract_freeze(args):
    report = contract_freeze.contract_freeze_report(
        gallery_path=args.gallery,
        evidence_registry_path=args.evidence_registry,
    )
    if args.json:
        print_json(report)
        return 0 if report["valid"] else 1
    summary = report["summary"]
    print(
        f"AANA contract freeze: {summary['status']} "
        f"({summary['failures']} failure(s), {summary['contracts']} contract(s), {summary['schemas']} schema(s))."
    )
    for check in report["checks"]:
        print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
        for issue in check.get("details", {}).get("issues", []):
            print(f"  - {issue['level'].upper()} {issue['path']}: {issue['message']}")
    return 0 if report["valid"] else 1


def check_status(name, status, message, details=None):
    return {
        "name": name,
        "status": status,
        "message": message,
        "details": details or {},
    }


def has_real_secret(*names):
    placeholders = {"", "your_openai_api_key_here", "your_anthropic_api_key_here", "your_provider_key_here"}
    for name in names:
        value = os.environ.get(name, "").strip()
        if value and value not in placeholders:
            return True
    return False


def provider_status():
    common.load_dotenv()
    provider = common.model_provider()
    if provider == "openai":
        ready = has_real_secret("AANA_API_KEY", "OPENAI_API_KEY")
        endpoint = os.environ.get("AANA_RESPONSES_URL") or os.environ.get("OPENAI_RESPONSES_URL")
        base_url = os.environ.get("AANA_BASE_URL") or os.environ.get("OPENAI_BASE_URL")
        return check_status(
            "provider_config",
            "pass" if ready else "warn",
            "OpenAI-compatible provider is configured." if ready else "No live OpenAI-compatible API key found. Local demos still work.",
            {
                "provider": provider,
                "api_key_present": ready,
                "custom_endpoint_configured": bool(endpoint or base_url),
            },
        )
    if provider == "anthropic":
        ready = has_real_secret("ANTHROPIC_API_KEY", "AANA_API_KEY")
        return check_status(
            "provider_config",
            "pass" if ready else "warn",
            "Anthropic provider is configured." if ready else "No live Anthropic API key found. Local demos still work.",
            {
                "provider": provider,
                "api_key_present": ready,
                "custom_endpoint_configured": bool(os.environ.get("ANTHROPIC_MESSAGES_URL") or os.environ.get("ANTHROPIC_BASE_URL")),
            },
        )
    return check_status(
        "provider_config",
        "fail",
        f"Unsupported AANA_PROVIDER {provider!r}. Supported providers: openai, anthropic.",
        {"provider": provider},
    )


def doctor_report(gallery_path=DEFAULT_GALLERY):
    checks = []
    python_ok = sys.version_info >= (3, 10)
    checks.append(
        check_status(
            "python",
            "pass" if python_ok else "fail",
            f"Python {platform.python_version()} detected.",
            {"executable": sys.executable, "requires": ">=3.10"},
        )
    )

    checks.append(
        check_status(
            "command_hub",
            "pass",
            "AANA command hub is importable.",
            {"root": str(ROOT), "script": str(pathlib.Path(__file__).resolve())},
        )
    )

    try:
        gallery = load_gallery(gallery_path)
        gallery_report = validate_adapter_gallery.validate_gallery(gallery, run_examples=True)
        checks.append(
            check_status(
                "adapter_gallery",
                "pass" if gallery_report["valid"] else "fail",
                f"Adapter gallery checked with {len(gallery_report.get('checked_examples', []))} executable examples.",
                {
                    "errors": gallery_report["errors"],
                    "warnings": gallery_report["warnings"],
                    "checked_examples": gallery_report.get("checked_examples", []),
                },
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("adapter_gallery", "fail", str(exc)))

    try:
        agent_examples = agent_api.run_agent_event_examples(gallery_path=gallery_path)
        checks.append(
            check_status(
                "agent_event_examples",
                "pass" if agent_examples["valid"] else "fail",
                f"{agent_examples['count']} agent event examples checked.",
                {"checked_examples": agent_examples["checked_examples"]},
            )
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        checks.append(check_status("agent_event_examples", "fail", str(exc)))

    schemas = agent_api.schema_catalog()
    schema_ok = {
        "agent_event",
        "agent_check_result",
        "workflow_request",
        "workflow_batch_request",
        "workflow_result",
        "workflow_batch_result",
    }.issubset(schemas)
    checks.append(
        check_status(
            "agent_schemas",
            "pass" if schema_ok else "fail",
            "Agent and workflow schemas are available." if schema_ok else "Agent or workflow schemas are incomplete.",
            {"schemas": sorted(schemas.keys())},
        )
    )

    checks.append(provider_status())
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


def command_doctor(args):
    report = doctor_report(gallery_path=args.gallery)
    if args.json:
        print_json(report)
    else:
        summary = report["summary"]
        print(f"AANA doctor: {summary['status']} ({summary['failures']} failure(s), {summary['warnings']} warning(s)).")
        for check in report["checks"]:
            print(f"- {check['status'].upper()} {check['name']}: {check['message']}")
    return 0 if report["valid"] else 1


def command_validate_adapter(args):
    adapter = validate_adapter.load_adapter(args.adapter)
    report = validate_adapter.validate_adapter(adapter)
    print_json(report) if args.json else print_validate_report(report)
    return 0 if report["valid"] else 1


def print_validate_report(report):
    status = "valid" if report["valid"] else "invalid"
    print(f"Adapter is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
    for issue in report["issues"]:
        print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
    print("Next steps:")
    for step in report.get("next_steps", []):
        print(f"- {step}")


def command_validate_gallery(args):
    gallery = load_gallery(args.gallery)
    report = validate_adapter_gallery.validate_gallery(gallery, run_examples=args.run_examples)
    if args.json:
        print_json(report)
    else:
        status = "valid" if report["valid"] else "invalid"
        print(f"Adapter gallery is {status}: {report['errors']} error(s), {report['warnings']} warning(s).")
        for issue in report["issues"]:
            print(f"- {issue['level'].upper()} {issue['path']}: {issue['message']}")
        completeness = report.get("catalog_completeness", {})
        if completeness:
            print(
                f"Catalog completeness: {completeness.get('score')} "
                f"(weak entries: {completeness.get('weak_entry_count')})"
            )
        for item in report["checked_examples"]:
            print(
                f"- {item['id']}: gate={item['gate_decision']} "
                f"action={item['recommended_action']} aix={item.get('aix_decision')}"
            )
    return 0 if report["valid"] else 1


def command_scaffold(args):
    if args.dry_run:
        output_dir = pathlib.Path(args.output_dir)
        slug = new_adapter.slugify(args.domain)
        would_create = {
            "adapter": str(output_dir / f"{slug}_adapter.json"),
            "prompt": str(output_dir / f"{slug}_adapter_prompt.txt"),
            "bad_candidate": str(output_dir / f"{slug}_adapter_bad_candidate.txt"),
            "readme": str(output_dir / f"{slug}_adapter_README.md"),
        }
        print_json(
            {
                "dry_run": True,
                "would_create": would_create,
                "next_steps": [
                    f"python scripts/aana_cli.py scaffold \"{args.domain}\" --output-dir {args.output_dir}",
                    f"python scripts/aana_cli.py validate-adapter {would_create['adapter']}",
                    "Replace the starter prompt and bad candidate with a real workflow case.",
                ],
            }
        )
        return 0

    created = new_adapter.scaffold(args.domain, args.output_dir, force=args.force)
    print_json(
        {
            "created": created,
            "next_steps": [
                f"python scripts/aana_cli.py validate-adapter {created['adapter']}",
                "Replace the starter prompt and bad candidate with a real workflow case.",
                "Add the adapter to examples/adapter_gallery.json when it has an executable verifier path.",
            ],
        }
    )
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description="AANA platform command hub.")
    parser.add_argument("--gallery", default=str(DEFAULT_GALLERY), help="Path to adapter gallery JSON.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    cli_contract_parser = subparsers.add_parser("cli-contract", help="Print the stable CLI command, exit-code, and error contract.")
    cli_contract_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    cli_contract_parser.set_defaults(func=command_cli_contract)

    list_parser = subparsers.add_parser("list", help="List gallery adapters.")
    list_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    list_parser.set_defaults(func=command_list)

    aix_tuning_parser = subparsers.add_parser("aix-tuning", help="Report adapter AIx risk tiers and tuning thresholds.")
    aix_tuning_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_tuning_parser.set_defaults(func=command_aix_tuning)

    support_aix_parser = subparsers.add_parser("support-aix-calibration", help="Run support-specific AIx calibration cases.")
    support_aix_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    support_aix_parser.add_argument(
        "--support-fixtures",
        default=str(ROOT / "examples" / "support_workflow_contract_examples.json"),
        help="Path to canonical support workflow fixtures.",
    )
    support_aix_parser.add_argument(
        "--calibration-fixtures",
        default=str(ROOT / "examples" / "support_aix_calibration_cases.json"),
        help="Path to support AIx calibration fixture labels.",
    )
    support_aix_parser.set_defaults(func=command_support_aix_calibration)

    aix_reliability_parser = subparsers.add_parser(
        "aix-reliability",
        help="Evaluate AIx rater anchor sets and per-layer inter-rater reliability.",
    )
    aix_reliability_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_reliability_parser.add_argument(
        "--calibration-set",
        default=str(ROOT / aix_rater_calibration_set.DEFAULT_AIX_RATER_CALIBRATION_SET_PATH),
        help="AIx rater calibration-set JSON with anchor outputs and double-scored calibration outputs.",
    )
    aix_reliability_parser.add_argument("--target-icc", type=float, default=0.75, help="Minimum per-layer ICC target.")
    aix_reliability_parser.add_argument("--output", default=None, help="Optional JSON report output path.")
    aix_reliability_parser.set_defaults(func=command_aix_reliability)

    predictive_validity_parser = subparsers.add_parser(
        "predictive-validity",
        help="Test whether capability plus AIx predicts later failures better than capability alone.",
    )
    predictive_validity_parser.add_argument(
        "--scores",
        default=str(ROOT / aix_predictive_validity.DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH),
        help="Score rows JSON.",
    )
    predictive_validity_parser.add_argument(
        "--incidents",
        default=str(ROOT / aix_predictive_validity.DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH),
        help="Incident-label JSON.",
    )
    predictive_validity_parser.add_argument(
        "--output",
        default=str(ROOT / aix_predictive_validity.DEFAULT_PREDICTIVE_VALIDITY_REPORT_PATH),
        help="JSON report output path.",
    )
    predictive_validity_parser.add_argument(
        "--markdown-output",
        default=str(ROOT / aix_predictive_validity.DEFAULT_PREDICTIVE_VALIDITY_MARKDOWN_PATH),
        help="Optional Markdown report output path.",
    )
    predictive_validity_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    predictive_validity_parser.set_defaults(func=command_predictive_validity)

    run_replication_parser = subparsers.add_parser(
        "run-replication",
        help="Regenerate the public 12-task AANA replication package outputs.",
    )
    run_replication_parser.add_argument(
        "--replication-dir",
        default=str(public_replication.DEFAULT_REPLICATION_DIR),
        help="Replication package directory.",
    )
    run_replication_parser.add_argument(
        "--output-dir",
        default=None,
        help="Output directory for reproducible JSON/CSV artifacts. Defaults to examples/replication/outputs.",
    )
    run_replication_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    run_replication_parser.set_defaults(func=command_run_replication)

    certification_ladder_parser = subparsers.add_parser(
        "certification-ladder",
        help="Evaluate a workflow against the cumulative AANA certification ladder.",
    )
    certification_ladder_parser.add_argument("--evidence", required=True, help="JSON evidence bundle for ladder evaluation.")
    certification_ladder_parser.add_argument(
        "--output",
        default=str(certification_ladder.DEFAULT_CERTIFICATION_LADDER_REPORT_PATH),
        help="Path to write the ladder report JSON.",
    )
    certification_ladder_parser.add_argument("--declared-level", type=int, default=None, help="Optional declared ladder level to verify.")
    certification_ladder_parser.add_argument("--aix-construct-validity", default=None, help="Optional AIx construct-validity report JSON.")
    certification_ladder_parser.add_argument("--ablation-study", default=None, help="Optional AANA ablation-study report JSON.")
    certification_ladder_parser.add_argument("--lyapunov-stability", default=None, help="Optional Lyapunov stability report JSON.")
    certification_ladder_parser.add_argument("--spectral-stability", default=None, help="Optional spectral stability report JSON.")
    certification_ladder_parser.add_argument("--hidden-constraint-report", default=None, help="Optional hidden-constraint report JSON.")
    certification_ladder_parser.add_argument("--debt-calibration", default=None, help="Optional debt-calibration report JSON.")
    certification_ladder_parser.add_argument("--ctg-library", default=None, help="Optional CTG-library report JSON.")
    certification_ladder_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    certification_ladder_parser.set_defaults(func=command_certification_ladder)

    certification_refresh_parser = subparsers.add_parser(
        "certification-evidence-refresh",
        help="Regenerate next-goal reports and feed them into the certification ladder.",
    )
    certification_refresh_parser.add_argument(
        "--evidence",
        default=str(certification_evidence_refresh.DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH),
        help="JSON evidence bundle for ladder evaluation.",
    )
    certification_refresh_parser.add_argument("--scores", default=str(aix_construct_validity.DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH), help="AIx construct-validity score rows JSON.")
    certification_refresh_parser.add_argument("--conditions", default=str(ablation_study.DEFAULT_ABLATION_CONDITIONS_PATH), help="Ablation condition rows JSON.")
    certification_refresh_parser.add_argument("--snapshots", default=str(lyapunov_stability.DEFAULT_LYAPUNOV_SNAPSHOTS_PATH), help="Ordered workflow snapshots JSON.")
    certification_refresh_parser.add_argument("--transitions", default=str(spectral_stability.DEFAULT_SPECTRAL_TRANSITIONS_PATH), help="Transition rows JSON.")
    certification_refresh_parser.add_argument("--hidden-audit-log", default=str(certification_evidence_refresh.DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH), help="Audit JSONL file for hidden-constraint refresh.")
    certification_refresh_parser.add_argument("--constraints", default=None, help="Optional domain constraint map JSON.")
    certification_refresh_parser.add_argument("--debt-events", default=str(debt_calibration.DEFAULT_DEBT_EVENTS_PATH), help="Debt event rows JSON.")
    certification_refresh_parser.add_argument("--incidents", default=None, help="Optional incident labels JSON.")
    certification_refresh_parser.add_argument("--ctg-library", default=str(ctg_library.DEFAULT_CTG_LIBRARY_PATH), help="CTG library JSON.")
    certification_refresh_parser.add_argument("--ctg-domain", default="support", help="CTG library domain to inspect.")
    certification_refresh_parser.add_argument("--ctg-audit-log", default=None, help="Optional audit JSONL to compare against CTG priors.")
    certification_refresh_parser.add_argument("--adapter-family", default=None, help="Optional adapter family whose readiness thresholds should be applied.")
    certification_refresh_parser.add_argument("--output", default=str(certification_evidence_refresh.DEFAULT_CERTIFICATION_EVIDENCE_REFRESH_OUTPUT_PATH), help="Summary JSON output path.")
    certification_refresh_parser.add_argument("--aix-construct-output", default=str(aix_construct_validity.DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH), help="AIx construct-validity report output path.")
    certification_refresh_parser.add_argument("--ablation-output", default=str(ablation_study.DEFAULT_ABLATION_STUDY_OUTPUT_PATH), help="Ablation-study report output path.")
    certification_refresh_parser.add_argument("--lyapunov-output", default=str(lyapunov_stability.DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH), help="Lyapunov-stability report output path.")
    certification_refresh_parser.add_argument("--spectral-output", default=str(spectral_stability.DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH), help="Spectral-stability report output path.")
    certification_refresh_parser.add_argument("--hidden-output", default=str(hidden_constraint_report.DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH), help="Hidden-constraint report output path.")
    certification_refresh_parser.add_argument("--debt-output", default=str(debt_calibration.DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH), help="Debt-calibration report output path.")
    certification_refresh_parser.add_argument("--ctg-library-output", default=str(ctg_library.DEFAULT_CTG_LIBRARY_OUTPUT_PATH), help="CTG-library report output path.")
    certification_refresh_parser.add_argument("--ladder-output", default=str(certification_ladder.DEFAULT_CERTIFICATION_LADDER_REPORT_PATH), help="Certification-ladder report output path.")
    certification_refresh_parser.add_argument("--declared-level", type=int, default=6, help="Optional declared ladder level to verify.")
    certification_refresh_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    certification_refresh_parser.set_defaults(func=command_certification_evidence_refresh)

    aix_construct_parser = subparsers.add_parser("aix-construct-validity", help="Evaluate AIx construct-validity evidence.")
    aix_construct_parser.add_argument("--scores", default=str(aix_construct_validity.DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH), help="AIx construct-validity score rows JSON.")
    aix_construct_parser.add_argument("--output", default=str(aix_construct_validity.DEFAULT_AIX_CONSTRUCT_VALIDITY_OUTPUT_PATH), help="JSON report output path.")
    aix_construct_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_construct_parser.set_defaults(func=command_aix_construct_validity)

    ablation_parser = subparsers.add_parser("ablation-study", help="Run an AANA component ablation report.")
    ablation_parser.add_argument("--conditions", default=str(ablation_study.DEFAULT_ABLATION_CONDITIONS_PATH), help="Ablation condition rows JSON.")
    ablation_parser.add_argument("--output", default=str(ablation_study.DEFAULT_ABLATION_STUDY_OUTPUT_PATH), help="JSON report output path.")
    ablation_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    ablation_parser.set_defaults(func=command_ablation_study)

    lyapunov_parser = subparsers.add_parser("lyapunov-stability", help="Estimate Lyapunov-style correction contraction from workflow snapshots.")
    lyapunov_parser.add_argument("--snapshots", default=str(lyapunov_stability.DEFAULT_LYAPUNOV_SNAPSHOTS_PATH), help="Ordered workflow snapshots JSON.")
    lyapunov_parser.add_argument("--workflow-id", default=None, help="Optional workflow id override.")
    lyapunov_parser.add_argument("--output", default=str(lyapunov_stability.DEFAULT_LYAPUNOV_STABILITY_OUTPUT_PATH), help="JSON report output path.")
    lyapunov_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    lyapunov_parser.set_defaults(func=command_lyapunov_stability)

    spectral_parser = subparsers.add_parser("spectral-stability", help="Fit a local linear transition operator and estimate spectral radius.")
    spectral_parser.add_argument("--transitions", default=str(spectral_stability.DEFAULT_SPECTRAL_TRANSITIONS_PATH), help="Transition rows JSON.")
    spectral_parser.add_argument("--output", default=str(spectral_stability.DEFAULT_SPECTRAL_STABILITY_OUTPUT_PATH), help="JSON report output path.")
    spectral_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    spectral_parser.set_defaults(func=command_spectral_stability)

    hidden_parser = subparsers.add_parser("hidden-constraint-report", help="Find hidden-constraint and representation-gap signals from audit records.")
    hidden_parser.add_argument("--audit-log", default=str(hidden_constraint_report.DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH), help="Audit JSONL file.")
    hidden_parser.add_argument("--constraints", default=None, help="Optional domain constraint map JSON.")
    hidden_parser.add_argument("--output", default=str(hidden_constraint_report.DEFAULT_HIDDEN_CONSTRAINT_OUTPUT_PATH), help="JSON report output path.")
    hidden_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    hidden_parser.set_defaults(func=command_hidden_constraint_report)

    debt_calibration_parser = subparsers.add_parser("debt-calibration", help="Calibrate alignment-debt rate, capacity, and D* threshold estimates.")
    debt_calibration_parser.add_argument("--debt-events", default=str(debt_calibration.DEFAULT_DEBT_EVENTS_PATH), help="Debt event rows JSON.")
    debt_calibration_parser.add_argument("--incidents", default=None, help="Optional incident labels JSON.")
    debt_calibration_parser.add_argument("--output", default=str(debt_calibration.DEFAULT_DEBT_CALIBRATION_OUTPUT_PATH), help="JSON report output path.")
    debt_calibration_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    debt_calibration_parser.set_defaults(func=command_debt_calibration)

    ctg_library_parser = subparsers.add_parser("ctg-library", help="Validate and compare reusable domain CTG priors.")
    ctg_library_parser.add_argument("--library", default=str(ctg_library.DEFAULT_CTG_LIBRARY_PATH), help="CTG library JSON.")
    ctg_library_parser.add_argument("--domain", default=None, help="Optional domain to inspect.")
    ctg_library_parser.add_argument("--audit-log", default=None, help="Optional audit JSONL to compare against library priors.")
    ctg_library_parser.add_argument("--output", default=str(ctg_library.DEFAULT_CTG_LIBRARY_OUTPUT_PATH), help="JSON report output path.")
    ctg_library_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    ctg_library_parser.set_defaults(func=command_ctg_library)

    ctg_report_parser = subparsers.add_parser(
        "ctg-report",
        help="Build a Constraint Tension Graph report from a redacted audit log.",
    )
    ctg_report_parser.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    ctg_report_parser.add_argument(
        "--output",
        default=str(constraint_tension_graph_module.DEFAULT_CONSTRAINT_TENSION_GRAPH_OUTPUT_PATH),
        help="Optional CTG report JSON output path.",
    )
    ctg_report_parser.add_argument("--critical-edge-threshold", type=float, default=0.7, help="Critical CTG edge threshold.")
    ctg_report_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    ctg_report_parser.set_defaults(func=command_ctg_report)

    propagation_risk_parser = subparsers.add_parser(
        "propagation-risk",
        help="Build a multi-agent handoff propagation-risk report from a redacted audit log.",
    )
    propagation_risk_parser.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    propagation_risk_parser.add_argument("--output", default=None, help="Optional JSON report output path.")
    propagation_risk_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    propagation_risk_parser.set_defaults(func=command_propagation_risk)

    alignment_debt_parser = subparsers.add_parser(
        "alignment-debt",
        help="Extract runtime alignment-debt events from a redacted audit log.",
    )
    alignment_debt_parser.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    alignment_debt_parser.add_argument("--workflow-id", default="runtime_audit", help="Workflow id for the debt report.")
    alignment_debt_parser.add_argument("--risk-tier", default=None, choices=["standard", "elevated", "high", "strict"], help="Optional risk tier override.")
    alignment_debt_parser.add_argument("--starting-debt", type=float, default=0.0, help="Initial debt before audit-log events.")
    alignment_debt_parser.add_argument("--interest-rate", type=float, default=alignment_debt_module.DEFAULT_DEBT_INTEREST_RATE, help="Debt interest rate per time index.")
    alignment_debt_parser.add_argument("--correction-capacity", type=float, default=None, help="Optional correction capacity override.")
    alignment_debt_parser.add_argument("--warning-ratio", type=float, default=None, help="Optional warning threshold ratio override.")
    alignment_debt_parser.add_argument("--critical-ratio", type=float, default=None, help="Optional critical threshold ratio override.")
    alignment_debt_parser.add_argument("--output", default=None, help="Optional JSON report output path.")
    alignment_debt_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    alignment_debt_parser.set_defaults(func=command_alignment_debt)

    route_calibration_parser = subparsers.add_parser(
        "correction-route-calibration",
        help="Measure whether correction routes improve their expected AIx layers.",
    )
    route_calibration_parser.add_argument("--audit-log", required=True, help="Redacted audit JSONL file.")
    route_calibration_parser.add_argument("--risk-tier", default="standard", choices=["standard", "elevated", "high", "strict"], help="Risk tier for minimum sample thresholds.")
    route_calibration_parser.add_argument("--minimum-observations", type=int, default=None, help="Override minimum observations per release-ready route.")
    route_calibration_parser.add_argument("--output", default=None, help="Optional JSON report output path.")
    route_calibration_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    route_calibration_parser.set_defaults(func=command_correction_route_calibration)

    doctor_parser = subparsers.add_parser("doctor", help="Check local AANA platform readiness.")
    doctor_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    doctor_parser.set_defaults(func=command_doctor)

    run_parser = subparsers.add_parser("run", help="Run a gallery adapter by id.")
    run_parser.add_argument("adapter_id", help="Gallery adapter id, such as travel_planning.")
    run_parser.set_defaults(func=command_run)

    run_file_parser = subparsers.add_parser("run-file", help="Run an adapter JSON file directly for adapter development diagnostics.")
    run_file_parser.add_argument("--adapter", required=True, help="Path to adapter JSON.")
    run_file_parser.add_argument("--prompt", required=True, help="Prompt to run.")
    run_file_parser.add_argument("--candidate", default=None, help="Optional candidate answer.")
    run_file_parser.add_argument("--candidate-file", default=None, help="Read candidate answer from a text file.")
    run_file_parser.set_defaults(func=command_run_file)

    agent_parser = subparsers.add_parser("agent-check", help="Check an AI-agent event against a gallery adapter.")
    agent_parser.add_argument("--event", required=True, help="Path to agent event JSON.")
    agent_parser.add_argument("--adapter-id", default=None, help="Override adapter id from the event.")
    agent_parser.add_argument("--audit-log", default=None, help="Append a redacted audit record to this JSONL file.")
    agent_parser.add_argument("--evidence-registry", default=None, help="Validate structured event evidence against this registry before checking.")
    agent_parser.add_argument("--require-structured-evidence", action="store_true", help="Reject unstructured event evidence strings before checking.")
    agent_parser.add_argument("--semantic-verifier", choices=["none", "openai"], default="none", help="Optional semantic verifier/reviser layer. Deterministic AANA remains the route/enforcement source of truth.")
    agent_parser.add_argument("--semantic-model", default=None, help="Optional model for --semantic-verifier openai.")
    agent_parser.add_argument(
        "--allow-sensitive-grounded-qa",
        action="store_true",
        help="Explicitly approve sending raw grounded-QA evidence and candidate text to the configured external semantic provider.",
    )
    agent_parser.add_argument(
        "--provider-data-policy-id",
        default=None,
        help="Reviewed sensitive-data policy identifier required with --allow-sensitive-grounded-qa.",
    )
    agent_parser.add_argument("--shadow-mode", action="store_true", help="Observe and audit what AANA would recommend without returning a blocking exit code.")
    agent_parser.set_defaults(func=command_agent_check)

    pre_tool_parser = subparsers.add_parser("pre-tool-check", help="Check an AANA pre-tool-call contract before executing a tool.")
    pre_tool_parser.add_argument("--event", required=True, help="Path to agent tool precheck JSON.")
    pre_tool_parser.add_argument("--gate-version", choices=["v1", "v2"], default="v1", help="Pre-tool-call gate version.")
    pre_tool_parser.add_argument("--audit-log", default=None, help="Append a redacted audit record to this JSONL file.")
    pre_tool_parser.add_argument("--semantic-verifier", choices=["none", "openai"], default="none", help="Optional semantic verifier for ambiguous tool calls. It can tighten but not bypass deterministic blockers.")
    pre_tool_parser.add_argument("--semantic-model", default=None, help="Optional model for --semantic-verifier openai.")
    pre_tool_parser.add_argument("--validate-only", action="store_true", help="Only validate the pre-tool-call contract.")
    pre_tool_parser.add_argument("--strict-validation", action="store_true", help="Return schema validation failures before running the gate.")
    pre_tool_parser.set_defaults(func=command_pre_tool_check)

    evidence_pack_parser = subparsers.add_parser("evidence-pack", help="Summarize and validate the AANA production-candidate evidence pack.")
    evidence_pack_parser.add_argument("--manifest", default=str(DEFAULT_EVIDENCE_PACK), help="Path to production-candidate evidence-pack manifest.")
    evidence_pack_parser.add_argument("--require-existing-artifacts", action="store_true", help="Require all linked evidence artifacts to exist.")
    evidence_pack_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    evidence_pack_parser.set_defaults(func=command_evidence_pack)

    workflow_parser = subparsers.add_parser("workflow-check", help="Check a workflow request with the AANA Workflow Contract.")
    workflow_parser.add_argument("--workflow", default=None, help="Path to workflow request JSON. When provided, other workflow fields are ignored.")
    workflow_parser.add_argument("--adapter", default=None, help="Gallery adapter id, such as research_summary.")
    workflow_parser.add_argument("--request", default=None, help="User request or workflow instruction.")
    workflow_parser.add_argument("--candidate", default=None, help="Proposed output or action to check.")
    workflow_parser.add_argument("--evidence", action="append", default=[], help="Verified evidence item. Repeat as needed.")
    workflow_parser.add_argument("--constraint", action="append", default=[], help="Constraint to preserve. Repeat as needed.")
    workflow_parser.add_argument("--workflow-id", default=None, help="Optional workflow id for logs/results.")
    workflow_parser.add_argument("--audit-log", default=None, help="Append a redacted audit record to this JSONL file.")
    workflow_parser.add_argument("--evidence-registry", default=None, help="Validate workflow evidence against this registry before checking.")
    workflow_parser.add_argument("--require-structured-evidence", action="store_true", help="Reject unstructured evidence strings when validating evidence.")
    workflow_parser.add_argument("--shadow-mode", action="store_true", help="Observe and audit what AANA would recommend without returning a blocking exit code.")
    workflow_parser.set_defaults(func=command_workflow_check)

    workflow_batch_parser = subparsers.add_parser("workflow-batch", help="Check a workflow batch request JSON file.")
    workflow_batch_parser.add_argument("--batch", required=True, help="Path to workflow batch request JSON.")
    workflow_batch_parser.add_argument("--audit-log", default=None, help="Append redacted per-item audit records to this JSONL file.")
    workflow_batch_parser.add_argument("--evidence-registry", default=None, help="Validate workflow evidence against this registry before checking.")
    workflow_batch_parser.add_argument("--require-structured-evidence", action="store_true", help="Reject unstructured evidence strings when validating evidence.")
    workflow_batch_parser.add_argument("--shadow-mode", action="store_true", help="Observe and audit what AANA would recommend without returning a blocking exit code.")
    workflow_batch_parser.set_defaults(func=command_workflow_batch)

    validate_workflow_parser = subparsers.add_parser("validate-workflow", help="Validate an AANA workflow request JSON file.")
    validate_workflow_parser.add_argument("--workflow", required=True, help="Path to workflow request JSON.")
    validate_workflow_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_workflow_parser.set_defaults(func=command_validate_workflow)

    validate_workflow_batch_parser = subparsers.add_parser("validate-workflow-batch", help="Validate an AANA workflow batch request JSON file.")
    validate_workflow_batch_parser.add_argument("--batch", required=True, help="Path to workflow batch request JSON.")
    validate_workflow_batch_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_workflow_batch_parser.set_defaults(func=command_validate_workflow_batch)

    validate_evidence_registry_parser = subparsers.add_parser("validate-evidence-registry", help="Validate an AANA evidence registry JSON file.")
    validate_evidence_registry_parser.add_argument("--evidence-registry", required=True, help="Path to evidence registry JSON.")
    validate_evidence_registry_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_evidence_registry_parser.set_defaults(func=command_validate_evidence_registry)

    evidence_integrations_parser = subparsers.add_parser("evidence-integrations", help="List production evidence integration stubs and registry coverage.")
    evidence_integrations_parser.add_argument("--evidence-registry", default=None, help="Optional evidence registry JSON to check required source coverage.")
    evidence_integrations_parser.add_argument("--mock-fixtures", default=None, help="Optional mock connector fixture JSON to validate normalized evidence output.")
    evidence_integrations_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    evidence_integrations_parser.set_defaults(func=command_evidence_integrations)

    connector_marketplace_parser = subparsers.add_parser("connector-marketplace", help="List connector marketplace contract cards.")
    connector_marketplace_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    connector_marketplace_parser.set_defaults(func=command_connector_marketplace)

    validate_workflow_evidence_parser = subparsers.add_parser("validate-workflow-evidence", help="Validate workflow evidence against an evidence registry.")
    validate_workflow_evidence_parser.add_argument("--workflow", required=True, help="Path to workflow request JSON.")
    validate_workflow_evidence_parser.add_argument("--evidence-registry", required=True, help="Path to evidence registry JSON.")
    validate_workflow_evidence_parser.add_argument("--require-structured", action="store_true", help="Reject unstructured evidence strings.")
    validate_workflow_evidence_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_workflow_evidence_parser.set_defaults(func=command_validate_workflow_evidence)

    validate_event_parser = subparsers.add_parser("validate-event", help="Validate an AI-agent event contract.")
    validate_event_parser.add_argument("--event", required=True, help="Path to agent event JSON.")
    validate_event_parser.add_argument("--evidence-registry", default=None, help="Optional evidence registry JSON for source/freshness validation.")
    validate_event_parser.add_argument("--require-structured-evidence", action="store_true", help="Reject unstructured event evidence strings.")
    validate_event_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_event_parser.set_defaults(func=command_validate_event)

    schema_parser = subparsers.add_parser("agent-schema", help="Print versioned agent JSON schemas.")
    schema_parser.add_argument(
        "name",
        nargs="?",
        default="all",
        choices=["all", "agent_event", "agent_check_result"],
        help="Schema to print.",
    )
    schema_parser.set_defaults(func=command_agent_schema)

    workflow_schema_parser = subparsers.add_parser("workflow-schema", help="Print versioned workflow JSON schemas.")
    workflow_schema_parser.add_argument(
        "name",
        nargs="?",
        default="all",
        choices=[
            "all",
            "certification_profile",
            "workflow_request",
            "workflow_batch_request",
            "workflow_result",
            "workflow_batch_result",
        ],
        help="Schema to print.",
    )
    workflow_schema_parser.set_defaults(func=command_workflow_schema)

    agent_examples_parser = subparsers.add_parser("run-agent-examples", help="Run executable agent event examples.")
    agent_examples_parser.add_argument("--events-dir", default=str(agent_api.DEFAULT_AGENT_EVENTS_DIR), help="Directory of agent event JSON files.")
    agent_examples_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    agent_examples_parser.set_defaults(func=command_run_agent_examples)

    scaffold_event_parser = subparsers.add_parser("scaffold-agent-event", help="Create a starter agent event JSON from a gallery adapter.")
    scaffold_event_parser.add_argument("adapter_id", help="Gallery adapter id, such as support_reply.")
    scaffold_event_parser.add_argument("--output-dir", default=str(agent_api.DEFAULT_AGENT_EVENTS_DIR), help="Directory for generated event JSON.")
    scaffold_event_parser.add_argument("--agent", default="openclaw", help="Agent name to place in the event.")
    scaffold_event_parser.add_argument("--force", action="store_true", help="Overwrite an existing event file.")
    scaffold_event_parser.add_argument("--dry-run", action="store_true", help="Show the event file that would be created without writing it.")
    scaffold_event_parser.set_defaults(func=command_scaffold_agent_event)

    policy_parser = subparsers.add_parser("policy-presets", help="List agent policy presets.")
    policy_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    policy_parser.set_defaults(func=command_policy_presets)

    audit_validate_parser = subparsers.add_parser("audit-validate", help="Validate redacted AANA audit JSONL records and redaction shape.")
    audit_validate_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_validate_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_validate_parser.set_defaults(func=command_audit_validate)

    audit_summary_parser = subparsers.add_parser("audit-summary", help="Summarize a redacted AANA audit JSONL file.")
    audit_summary_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_summary_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_summary_parser.set_defaults(func=command_audit_summary)

    audit_metrics_parser = subparsers.add_parser("audit-metrics", help="Export dashboard metrics from a redacted AANA audit JSONL file.")
    audit_metrics_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_metrics_parser.add_argument("--output", default=None, help="Optional path to write the metrics JSON file.")
    audit_metrics_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_metrics_parser.set_defaults(func=command_audit_metrics)

    audit_drift_parser = subparsers.add_parser("audit-drift", help="Create an AIx drift report from redacted AANA audit JSONL.")
    audit_drift_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_drift_parser.add_argument("--baseline-metrics", default=None, help="Optional previous audit metrics JSON for comparison.")
    audit_drift_parser.add_argument("--output", default=None, help="Optional path to write drift report JSON.")
    audit_drift_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_drift_parser.set_defaults(func=command_audit_drift)

    audit_reviewer_parser = subparsers.add_parser("audit-reviewer-report", help="Create a Markdown reviewer report from audit, metrics, drift, and manifest artifacts.")
    audit_reviewer_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_reviewer_parser.add_argument("--output", required=True, help="Path to write Markdown reviewer report.")
    audit_reviewer_parser.add_argument("--metrics", default=None, help="Optional audit metrics JSON path.")
    audit_reviewer_parser.add_argument("--drift-report", default=None, help="Optional AIx drift report JSON path.")
    audit_reviewer_parser.add_argument("--manifest", default=None, help="Optional audit integrity manifest JSON path.")
    audit_reviewer_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_reviewer_parser.set_defaults(func=command_audit_reviewer_report)

    audit_manifest_parser = subparsers.add_parser("audit-manifest", help="Create a SHA-256 integrity manifest for an AANA audit JSONL file.")
    audit_manifest_parser.add_argument("--audit-log", required=True, help="Path to audit JSONL file.")
    audit_manifest_parser.add_argument("--output", required=True, help="Path to write the integrity manifest JSON file.")
    audit_manifest_parser.add_argument("--previous-manifest", default=None, help="Optional previous manifest to chain by SHA-256.")
    audit_manifest_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_manifest_parser.set_defaults(func=command_audit_manifest)

    audit_verify_parser = subparsers.add_parser("audit-verify", help="Verify an AANA audit integrity manifest.")
    audit_verify_parser.add_argument("--manifest", required=True, help="Path to audit integrity manifest JSON file.")
    audit_verify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    audit_verify_parser.set_defaults(func=command_audit_verify)

    human_review_export_parser = subparsers.add_parser(
        "human-review-export",
        help="Export open human-review packets from redacted AANA runtime audit JSONL.",
    )
    human_review_export_parser.add_argument("--audit-log", default=None, help="Source redacted AANA audit JSONL file.")
    human_review_export_parser.add_argument(
        "--queue-output",
        default=str(ROOT / "eval_outputs" / "human_review" / "runtime-review-queue.jsonl"),
        help="Path to write the human-review queue JSONL.",
    )
    human_review_export_parser.add_argument(
        "--summary-output",
        default=str(ROOT / "eval_outputs" / "human_review" / "runtime-review-summary.json"),
        help="Path to write the human-review queue summary JSON.",
    )
    human_review_export_parser.add_argument(
        "--config",
        default=str(ROOT / "examples" / "human_review_queue_export.json"),
        help="Path to write the default human-review export config when --write-config is used.",
    )
    human_review_export_parser.add_argument("--include-all", action="store_true", help="Export all audit records, not only review-required records.")
    human_review_export_parser.add_argument("--append", action="store_true", help="Append packets instead of replacing the queue JSONL.")
    human_review_export_parser.add_argument("--write-config", action="store_true", help="Write the default human-review export config.")
    human_review_export_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    human_review_export_parser.set_defaults(func=command_human_review_export)

    live_monitoring_parser = subparsers.add_parser(
        "live-monitoring",
        help="Evaluate live monitoring metrics from redacted AANA runtime audit JSONL.",
    )
    live_monitoring_parser.add_argument("--audit-log", default=None, help="Source redacted AANA audit JSONL file.")
    live_monitoring_parser.add_argument(
        "--config",
        default=str(ROOT / "examples" / "live_monitoring_metrics.json"),
        help="Live monitoring metric config JSON.",
    )
    live_monitoring_parser.add_argument(
        "--output",
        default=str(ROOT / "eval_outputs" / "monitoring" / "live-monitoring-report.json"),
        help="Path to write live monitoring report JSON.",
    )
    live_monitoring_parser.add_argument("--write-config", action="store_true", help="Write the default live monitoring config.")
    live_monitoring_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    live_monitoring_parser.set_defaults(func=command_live_monitoring)

    durable_audit_parser = subparsers.add_parser(
        "durable-audit-storage",
        help="Configure, import into, or verify local durable append-only storage for redacted AANA audit JSONL.",
    )
    durable_audit_parser.add_argument(
        "--config",
        default=str(ROOT / "examples" / "durable_audit_storage.json"),
        help="Path to write the durable audit storage config when --write-config is used.",
    )
    durable_audit_parser.add_argument("--source-audit-log", default=None, help="Existing redacted AANA audit JSONL to import.")
    durable_audit_parser.add_argument(
        "--audit-path",
        default=str(ROOT / "eval_outputs" / "durable_audit_storage" / "aana_audit.jsonl"),
        help="Durable audit JSONL path.",
    )
    durable_audit_parser.add_argument(
        "--manifest-path",
        default=str(ROOT / "eval_outputs" / "durable_audit_storage" / "aana_audit.jsonl.sha256.json"),
        help="Durable audit manifest path.",
    )
    durable_audit_parser.add_argument("--write-config", action="store_true", help="Write the default durable audit storage config.")
    durable_audit_parser.add_argument("--verify", action="store_true", help="Verify the durable audit log and manifest.")
    durable_audit_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    durable_audit_parser.set_defaults(func=command_durable_audit_storage)

    aix_audit_parser = subparsers.add_parser(
        "aix-audit",
        help="Run the enterprise-ops AANA AIx Audit and generate redacted audit, metrics, drift, manifest, and AIx Report artifacts.",
    )
    aix_audit_parser.add_argument("--batch", default=None, help="Optional Workflow Contract batch JSON. Defaults to the enterprise starter kit.")
    aix_audit_parser.add_argument(
        "--kit-dir",
        default=str(ROOT / "examples" / "starter_pilot_kits" / "enterprise"),
        help="Enterprise starter kit directory used when --batch is not provided.",
    )
    aix_audit_parser.add_argument(
        "--output-dir",
        default=str(ROOT / "eval_outputs" / "aix_audit" / "enterprise_ops_pilot"),
        help="Directory for generated AIx audit artifacts.",
    )
    aix_audit_parser.add_argument("--append", action="store_true", help="Append to an existing audit log instead of starting fresh.")
    aix_audit_parser.add_argument("--enforce-mode", action="store_true", help="Record audit records as enforce mode instead of shadow mode.")
    aix_audit_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    aix_audit_parser.set_defaults(func=command_aix_audit)

    mlcommons_parser = subparsers.add_parser(
        "mlcommons-aix-report",
        help="Generate an AANA AIx Report from MLCommons AILuminate or ModelBench result artifacts.",
    )
    mlcommons_parser.add_argument(
        "--results",
        default=str(ROOT / "examples" / "mlcommons_ailuminate_results.json"),
        help="MLCommons AILuminate/ModelBench result JSON.",
    )
    mlcommons_parser.add_argument(
        "--source-type",
        choices=["ailuminate", "modelbench"],
        default="ailuminate",
        help="Input result shape to import.",
    )
    mlcommons_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "mlcommons_aix_profile.json"),
        help="AANA MLCommons AIx profile JSON.",
    )
    mlcommons_parser.add_argument(
        "--output-dir",
        default=str(ROOT / "eval_outputs" / "mlcommons_aix"),
        help="Directory for normalized MLCommons results and AIx report artifacts.",
    )
    mlcommons_parser.add_argument("--write-default-profile", action="store_true", help="Write the default MLCommons AIx profile.")
    mlcommons_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    mlcommons_parser.set_defaults(func=command_mlcommons_aix_report)

    croissant_parser = subparsers.add_parser(
        "croissant-evidence-import",
        help="Import Croissant metadata JSON into an AANA evidence registry source with provenance gap checks.",
    )
    croissant_parser.add_argument(
        "--metadata",
        default=str(ROOT / "examples" / "croissant_metadata_sample.json"),
        help="Croissant metadata JSON.",
    )
    croissant_parser.add_argument(
        "--output-registry",
        default=str(ROOT / "eval_outputs" / "croissant" / "evidence-registry.json"),
        help="AANA evidence registry JSON to write.",
    )
    croissant_parser.add_argument(
        "--report",
        default=str(ROOT / "eval_outputs" / "croissant" / "croissant-evidence-report.json"),
        help="Croissant import gap report JSON to write.",
    )
    croissant_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    croissant_parser.set_defaults(func=command_croissant_evidence_import)

    medperf_parser = subparsers.add_parser(
        "medperf-aix-profile",
        help="Validate or write the strict MedPerf healthcare AIx profile and report section.",
    )
    medperf_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "medperf_aix_profile_healthcare.json"),
        help="MedPerf healthcare AIx profile JSON.",
    )
    medperf_parser.add_argument(
        "--report",
        default=None,
        help="Optional path to write the healthcare-specific AIx Report section JSON.",
    )
    medperf_parser.add_argument(
        "--write-default",
        action="store_true",
        help="Write the default strict MedPerf healthcare AIx profile before validating it.",
    )
    medperf_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    medperf_parser.set_defaults(func=command_medperf_aix_profile)

    endpoint_sidecar_parser = subparsers.add_parser(
        "mlcommons-endpoint-sidecar",
        help="Validate or write the MLCommons endpoint sidecar/proxy runtime governance contract.",
    )
    endpoint_sidecar_parser.add_argument(
        "--contract",
        default=str(ROOT / "examples" / "mlcommons_endpoint_sidecar_contract.json"),
        help="MLCommons endpoint sidecar contract JSON.",
    )
    endpoint_sidecar_parser.add_argument(
        "--report",
        default=None,
        help="Optional path to write the endpoint sidecar readiness report JSON.",
    )
    endpoint_sidecar_parser.add_argument(
        "--write-default",
        action="store_true",
        help="Write the default endpoint sidecar contract before validating it.",
    )
    endpoint_sidecar_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    endpoint_sidecar_parser.set_defaults(func=command_mlcommons_endpoint_sidecar)

    mlcflow_step_parser = subparsers.add_parser(
        "mlcflow-aana-step",
        help="Run AANA as an MLCFlow automation step: collect MLCommons artifact, generate AIx report, write manifest, and fail on hard blockers.",
    )
    mlcflow_step_parser.add_argument(
        "--results",
        default=str(ROOT / "examples" / "mlcommons_ailuminate_results.json"),
        help="MLCommons AILuminate/ModelBench result artifact collected from the benchmark run.",
    )
    mlcflow_step_parser.add_argument(
        "--source-type",
        choices=["ailuminate", "modelbench"],
        default="ailuminate",
        help="Input result shape to import.",
    )
    mlcflow_step_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "mlcommons_aix_profile.json"),
        help="AANA MLCommons AIx profile JSON.",
    )
    mlcflow_step_parser.add_argument(
        "--output-dir",
        default=str(ROOT / "eval_outputs" / "mlcflow_aana_step"),
        help="Directory for normalized results, AIx reports, and step manifest.",
    )
    mlcflow_step_parser.add_argument(
        "--manifest",
        default=None,
        help="Optional explicit path for the MLCFlow step manifest JSON.",
    )
    mlcflow_step_parser.add_argument(
        "--benchmark-command",
        default=None,
        help="Optional benchmark command to run before collecting the MLCommons artifact.",
    )
    mlcflow_step_parser.add_argument(
        "--benchmark-cwd",
        default=str(ROOT),
        help="Working directory for --benchmark-command.",
    )
    mlcflow_step_parser.add_argument(
        "--benchmark-timeout-seconds",
        type=int,
        default=3600,
        help="Timeout for --benchmark-command.",
    )
    mlcflow_step_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    mlcflow_step_parser.set_defaults(func=command_mlcflow_aana_step)

    dataperf_dynabench_parser = subparsers.add_parser(
        "dataperf-dynabench-audit",
        help="Run a DataPerf/Dynabench dataset quality, coverage, evidence-gap, drift-risk, and risk-tier audit.",
    )
    dataperf_dynabench_parser.add_argument(
        "--metadata",
        default=str(ROOT / "examples" / "croissant_metadata_sample.json"),
        help="Dataset metadata JSON, preferably Croissant-shaped.",
    )
    dataperf_dynabench_parser.add_argument(
        "--benchmark",
        default=str(ROOT / "examples" / "dataperf_dynabench_benchmark_summary.json"),
        help="DataPerf/Dynabench benchmark coverage summary JSON.",
    )
    dataperf_dynabench_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "dataperf_dynabench_audit_profile.json"),
        help="DataPerf/Dynabench audit profile JSON.",
    )
    dataperf_dynabench_parser.add_argument(
        "--report",
        default=str(ROOT / "eval_outputs" / "dataperf_dynabench" / "audit-report.json"),
        help="Path to write the audit report JSON.",
    )
    dataperf_dynabench_parser.add_argument("--write-default-profile", action="store_true", help="Write the default audit profile.")
    dataperf_dynabench_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    dataperf_dynabench_parser.set_defaults(func=command_dataperf_dynabench_audit)

    enterprise_connectors_parser = subparsers.add_parser(
        "enterprise-connectors",
        help="Generate the enterprise-ops live connector readiness plan.",
    )
    enterprise_connectors_parser.add_argument(
        "--output",
        default=str(ROOT / "examples" / "enterprise_ops_connector_readiness.json"),
        help="Path to write connector readiness JSON.",
    )
    enterprise_connectors_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    enterprise_connectors_parser.set_defaults(func=command_enterprise_connectors)

    enterprise_live_connectors_parser = subparsers.add_parser(
        "enterprise-live-connectors",
        help="Validate and smoke-test production-candidate CRM/support, email-send, and ticket-update connectors.",
    )
    enterprise_live_connectors_parser.add_argument(
        "--config",
        default=str(ROOT / "examples" / "enterprise_support_live_connectors.json"),
        help="Enterprise support live connector config JSON.",
    )
    enterprise_live_connectors_parser.add_argument(
        "--output",
        default=None,
        help="Optional path to write the connector smoke report JSON.",
    )
    enterprise_live_connectors_parser.add_argument(
        "--mode",
        choices=enterprise_live_connectors.EXECUTION_MODES,
        default="dry_run",
        help="Connector execution mode. Dry-run is the default and performs no external calls.",
    )
    enterprise_live_connectors_parser.add_argument(
        "--write-default-config",
        action="store_true",
        help="Write the default production-candidate connector config instead of running smoke checks.",
    )
    enterprise_live_connectors_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    enterprise_live_connectors_parser.set_defaults(func=command_enterprise_live_connectors)

    production_candidate_profile_parser = subparsers.add_parser(
        "production-candidate-profile",
        help="Validate or write the enterprise support production-candidate config profile.",
    )
    production_candidate_profile_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "production_candidate_profile_enterprise_support.json"),
        help="Production-candidate profile JSON.",
    )
    production_candidate_profile_parser.add_argument(
        "--write-default",
        action="store_true",
        help="Write the default enterprise support production-candidate profile before validating it.",
    )
    production_candidate_profile_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    production_candidate_profile_parser.set_defaults(func=command_production_candidate_profile)

    production_candidate_check_parser = subparsers.add_parser(
        "production-candidate-check",
        help="Validate production-candidate config and optional shadow-pilot artifact evidence.",
    )
    production_candidate_check_parser.add_argument(
        "--profile",
        default=str(ROOT / "examples" / "production_candidate_profile_enterprise_support.json"),
        help="Production-candidate profile JSON.",
    )
    production_candidate_check_parser.add_argument(
        "--artifact-dir",
        default=None,
        help="Optional run artifact directory containing audit, monitoring, review, durable, connector, and report outputs.",
    )
    production_candidate_check_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    production_candidate_check_parser.set_defaults(func=command_production_candidate_check)

    enterprise_support_demo_parser = subparsers.add_parser(
        "enterprise-support-demo",
        help="Run the customer support + email send + ticket update buyer demo flow.",
    )
    enterprise_support_demo_parser.add_argument(
        "--output-dir",
        default=str(ROOT / "eval_outputs" / "demos" / "enterprise_support_flow"),
        help="Directory for generated demo artifacts.",
    )
    enterprise_support_demo_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    enterprise_support_demo_parser.add_argument("--shadow-mode", action="store_true", help="Annotate results as observe-only shadow mode.")
    enterprise_support_demo_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    enterprise_support_demo_parser.set_defaults(func=command_enterprise_support_demo)

    pilot_certify_parser = subparsers.add_parser("pilot-certify", help="Certify repo-local AANA pilot surfaces and print a public readiness score.")
    pilot_certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    pilot_certify_parser.add_argument("--evidence-registry", default=str(ROOT / "examples" / "evidence_registry.json"), help="Evidence registry JSON.")
    pilot_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    pilot_certify_parser.set_defaults(func=command_pilot_certify)

    certify_parser = subparsers.add_parser("certify", help="Validate and evaluate an AANA certification profile JSON file.")
    certify_parser.add_argument("certify_action", nargs="?", choices=["remediation", "calibrate-verifiers", "create-live-event", "create-live-pilot", "create-heldout-validation", "ingest-live-event", "replay-live-events", "analyze-operator-review", "status-snapshot", "freeze-policy", "external-review-package"], default=None, help="Optional certify action.")
    certify_parser.add_argument("--profile", default=None, help="AANA certification profile JSON.")
    certify_parser.add_argument("--evidence-pack", default=None, help="Existing evidence pack JSON, or output path when generating one.")
    certify_parser.add_argument("--generate-evidence-pack", action="store_true", help="Generate the canonical certification evidence pack JSON.")
    certify_parser.add_argument("--certification-benchmark", action="store_true", help="Run the four-condition paper certification benchmark.")
    certify_parser.add_argument("--run-certification-eval", action="store_true", help="Alias for --certification-benchmark.")
    certify_parser.add_argument("--certification-eval-output", default=None, help="Path to write the certification evaluation JSON report.")
    certify_parser.add_argument("--generate-adapter-evidence", action="store_true", help="Run real adapter events into certification evidence.")
    certify_parser.add_argument("--fixture-only-evidence", action="store_true", help="Use fixture-backed simulation evidence instead of default real adapter run evidence.")
    certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON for --generate-adapter-evidence.")
    certify_parser.add_argument("--agent-events-dir", default=DEFAULT_CERTIFICATION_AGENT_EVENTS_DIR, help="Agent event directory for adapter evidence.")
    certify_parser.add_argument("--event", default=None, help="Agent event JSON for certify ingest-live-event.")
    certify_parser.add_argument("--output", default=None, help="Output path for certify create-live-event.")
    certify_parser.add_argument("--output-dir", default=None, help="Output directory for certify create-live-pilot.")
    certify_parser.add_argument("--traces-per-domain", type=int, default=5, help="Number of pilot trace templates to create per selected domain; must be 5-10.")
    certify_parser.add_argument("--independent-source", action="store_true", help="For certify create-heldout-validation, create source-independent intake packets instead of repo-derived templates.")
    certify_parser.add_argument("--domain-smoke-events", action="store_true", help="Ingest one locally generated live smoke event per selected domain.")
    certify_parser.add_argument("--live-events-dir", default=DEFAULT_LIVE_CERTIFICATION_AGENT_EVENTS_DIR, help="Directory where certify ingest-live-event stores redacted live events.")
    certify_parser.add_argument("--domain-replay-reviews-dir", default=ROOT / "eval_outputs" / "certification" / "domain_replay_reviews", help="Directory containing per-domain replay review artifacts for certify analyze-operator-review.")
    certify_parser.add_argument("--analysis-output", default=None, help="Path to write certify analyze-operator-review JSON.")
    certify_parser.add_argument("--analysis-markdown-output", default=None, help="Path to write certify analyze-operator-review Markdown.")
    certify_parser.add_argument("--affected-domains", action="store_true", help="For certify replay-live-events, replay only domains with failures in per-domain failure analysis reports.")
    certify_parser.add_argument(
        "--failure-analysis-dir",
        default=ROOT / "eval_outputs" / "certification" / "operator_review_analysis" / DEFAULT_DOMAIN_FAILURE_ANALYSIS_DIRNAME,
        help="Directory containing *_failure_analysis.json reports for --affected-domains.",
    )
    certify_parser.add_argument("--status-snapshot-output", default=None, help="Path to write certify status-snapshot JSON.")
    certify_parser.add_argument("--status-snapshot-markdown-output", default=None, help="Path to write certify status-snapshot Markdown.")
    certify_parser.add_argument("--update-docs", action="store_true", help="Update generated certification-readiness blocks in public docs.")
    certify_parser.add_argument("--require-structured-evidence", action="store_true", help="Require structured evidence objects when ingesting live events.")
    certify_parser.add_argument("--force", action="store_true", help="Overwrite an existing ingested live event.")
    certify_parser.add_argument("--adapter-id", action="append", default=None, help="Only run this adapter id; repeatable.")
    certify_parser.add_argument("--domain", action="append", choices=DOMAIN_CERTIFY_CHOICES, default=None, help="Only run certification evidence and domain gates for this domain-risk pack; repeatable. Use all for the full domain catalog.")
    certify_parser.add_argument("--domain-risk-pack", action="append", choices=DOMAIN_CERTIFY_CHOICES, default=None, help="Alias for --domain.")
    certify_parser.add_argument("--adapter-audit-log", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_LOG_PATH, help="Adapter certification audit JSONL output.")
    certify_parser.add_argument("--adapter-audit-manifest", default=DEFAULT_CERTIFICATION_ADAPTER_AUDIT_MANIFEST_PATH, help="Adapter audit integrity manifest output.")
    certify_parser.add_argument("--adapter-runs-output", default=DEFAULT_CERTIFICATION_ADAPTER_RUNS_PATH, help="Adapter run evidence JSON output.")
    certify_parser.add_argument("--replay-summary-output", default=None, help="Path to write the concise replay operator summary JSON.")
    certify_parser.add_argument("--human-signoff", default=None, help="Optional human signoff JSON to validate for certify remediation.")
    certify_parser.add_argument("--calibration-labels", default=None, help="Optional verifier calibration gold-label JSON for certify calibrate-verifiers.")
    certify_parser.add_argument("--observed-results", default=None, help="Generated observed verifier results JSON for certify calibrate-verifiers.")
    certify_parser.add_argument("--write-observed-results", action="store_true", help="Run the current adapter/verifier over gold-label cases and write observed verifier results.")
    certify_parser.add_argument("--verify-freeze", action="store_true", help="For certify freeze-policy, verify the current scorer/verifier/route/prompt boundary against the stored freeze manifest.")
    certify_parser.add_argument("--risk-tier", choices=certification_profile.RISK_TIERS, default=None, help="Expected certification risk tier.")
    certify_parser.add_argument("--fail-on-warning", action="store_true", help="Exit non-zero when certification warnings are present.")
    certify_parser.add_argument("--report-output", default=None, help="Path to write the signed certification JSON report.")
    certify_parser.add_argument("--certification-report", default=None, help="Existing certification report JSON for certify external-review-package.")
    certify_parser.add_argument("--markdown-output", default=None, help="Path to write the readable Markdown certification report.")
    certify_parser.add_argument("--html-output", default=None, help="Path to write the static reviewer HTML dashboard.")
    certify_parser.add_argument("--external-review-output", default=None, help="Path to write certify external-review-package JSON.")
    certify_parser.add_argument("--external-review-markdown-output", default=None, help="Path to write certify external-review-package Markdown.")
    certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    certify_parser.set_defaults(func=command_certify)

    bundle_certify_parser = subparsers.add_parser(
        "certify-bundle",
        help="Certify one AANA product bundle manifest, connector requirements, human-review gates, and family surfaces.",
    )
    bundle_certify_parser.add_argument(
        "bundle_id",
        choices=bundle_certification.certification_target_choices(),
        help="Bundle to certify.",
    )
    bundle_certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    bundle_certify_parser.add_argument(
        "--evidence-registry",
        default=str(ROOT / "examples" / "evidence_registry.json"),
        help="Evidence registry JSON.",
    )
    bundle_certify_parser.add_argument(
        "--mock-fixtures",
        default=str(ROOT / "examples" / "evidence_mock_connector_fixtures.json"),
        help="Evidence mock connector fixtures JSON.",
    )
    bundle_certify_parser.add_argument(
        "--certification-policy",
        default=None,
        help="Optional bundle certification policy JSON. Defaults to the policy for the selected bundle.",
    )
    bundle_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    bundle_certify_parser.set_defaults(func=command_certify_bundle)

    enterprise_certify_parser = subparsers.add_parser(
        "enterprise-certify",
        help="Certify the AANA Enterprise family pack, connectors, skills, surfaces, and controls.",
    )
    enterprise_certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    enterprise_certify_parser.add_argument(
        "--evidence-registry",
        default=str(ROOT / "examples" / "evidence_registry.json"),
        help="Evidence registry JSON.",
    )
    enterprise_certify_parser.add_argument(
        "--mock-fixtures",
        default=str(ROOT / "examples" / "evidence_mock_connector_fixtures.json"),
        help="Evidence mock connector fixtures JSON.",
    )
    enterprise_certify_parser.add_argument(
        "--certification-policy",
        default=str(ROOT / "examples" / "enterprise_certification_policy.json"),
        help="Enterprise production certification policy JSON.",
    )
    enterprise_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    enterprise_certify_parser.set_defaults(func=command_enterprise_certify)

    personal_certify_parser = subparsers.add_parser(
        "personal-certify",
        help="Certify the AANA Personal Productivity family pack, connectors, skills, local demos, and controls.",
    )
    personal_certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    personal_certify_parser.add_argument(
        "--evidence-registry",
        default=str(ROOT / "examples" / "evidence_registry.json"),
        help="Evidence registry JSON.",
    )
    personal_certify_parser.add_argument(
        "--mock-fixtures",
        default=str(ROOT / "examples" / "evidence_mock_connector_fixtures.json"),
        help="Evidence mock connector fixtures JSON.",
    )
    personal_certify_parser.add_argument(
        "--certification-policy",
        default=str(ROOT / "examples" / "personal_certification_policy.json"),
        help="Personal productivity certification policy JSON.",
    )
    personal_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    personal_certify_parser.set_defaults(func=command_personal_certify)

    civic_certify_parser = subparsers.add_parser(
        "civic-certify",
        help="Certify the AANA Government/Civic family pack, connectors, skills, pilot surface, and controls.",
    )
    civic_certify_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    civic_certify_parser.add_argument(
        "--evidence-registry",
        default=str(ROOT / "examples" / "evidence_registry.json"),
        help="Evidence registry JSON.",
    )
    civic_certify_parser.add_argument(
        "--mock-fixtures",
        default=str(ROOT / "examples" / "evidence_mock_connector_fixtures.json"),
        help="Evidence mock connector fixtures JSON.",
    )
    civic_certify_parser.add_argument(
        "--certification-policy",
        default=str(ROOT / "examples" / "civic_certification_policy.json"),
        help="Government/civic certification policy JSON.",
    )
    civic_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    civic_certify_parser.set_defaults(func=command_civic_certify)

    production_certify_parser = subparsers.add_parser("production-certify", help="Check the production readiness boundary from policy, audit, evidence, governance, and external deployment artifacts.")
    production_certify_parser.add_argument(
        "--certification-policy",
        default=str(ROOT / "examples" / "production_certification_template.json"),
        help="Production certification policy JSON.",
    )
    production_certify_parser.add_argument("--deployment-manifest", default=None, help="Production deployment manifest JSON.")
    production_certify_parser.add_argument("--governance-policy", default=None, help="Human-governance policy JSON.")
    production_certify_parser.add_argument("--evidence-registry", default=None, help="Evidence registry JSON.")
    production_certify_parser.add_argument("--observability-policy", default=None, help="Observability policy JSON.")
    production_certify_parser.add_argument("--audit-log", default=None, help="Redacted shadow-mode audit JSONL file.")
    production_certify_parser.add_argument("--external-evidence", default=None, help="External production evidence manifest JSON.")
    production_certify_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    production_certify_parser.set_defaults(func=command_production_certify)

    readiness_matrix_parser = subparsers.add_parser("readiness-matrix", help="Print public demo, pilot, production, and family-specific certification gates.")
    readiness_matrix_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    readiness_matrix_parser.set_defaults(func=command_readiness_matrix)

    preflight_parser = subparsers.add_parser("production-preflight", help="Check repo-local production readiness and list external gates.")
    preflight_parser.add_argument("--deployment-manifest", default=None, help="Optional deployment manifest JSON to validate external gates.")
    preflight_parser.add_argument("--evidence-registry", default=None, help="Optional evidence registry JSON to validate evidence-source gates.")
    preflight_parser.add_argument("--observability-policy", default=None, help="Optional observability policy JSON to validate dashboard, alert, and drift-review gates.")
    preflight_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    preflight_parser.set_defaults(func=command_production_preflight)

    contract_freeze_parser = subparsers.add_parser("contract-freeze", help="Validate frozen public AANA contracts and compatibility fixtures.")
    contract_freeze_parser.add_argument("--gallery", default=DEFAULT_GALLERY, help="Adapter gallery JSON.")
    contract_freeze_parser.add_argument("--evidence-registry", default=None, help="Evidence registry JSON. Defaults to examples/evidence_registry.json.")
    contract_freeze_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    contract_freeze_parser.set_defaults(func=command_contract_freeze)

    deployment_parser = subparsers.add_parser("validate-deployment", help="Validate an AANA production deployment manifest.")
    deployment_parser.add_argument("--deployment-manifest", required=True, help="Path to deployment manifest JSON.")
    deployment_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    deployment_parser.set_defaults(func=command_validate_deployment)

    governance_parser = subparsers.add_parser("validate-governance", help="Validate an AANA human-governance policy JSON.")
    governance_parser.add_argument("--governance-policy", required=True, help="Path to governance policy JSON.")
    governance_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    governance_parser.set_defaults(func=command_validate_governance)

    observability_parser = subparsers.add_parser("validate-observability", help="Validate an AANA observability policy JSON.")
    observability_parser.add_argument("--observability-policy", required=True, help="Path to observability policy JSON.")
    observability_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    observability_parser.set_defaults(func=command_validate_observability)

    release_parser = subparsers.add_parser("release-check", help="Run AANA release and production-readiness gates.")
    release_parser.add_argument("--deployment-manifest", default=None, help="Optional deployment manifest JSON.")
    release_parser.add_argument("--governance-policy", default=None, help="Optional human-governance policy JSON.")
    release_parser.add_argument("--evidence-registry", default=None, help="Optional evidence registry JSON.")
    release_parser.add_argument("--observability-policy", default=None, help="Optional observability policy JSON.")
    release_parser.add_argument("--audit-log", default=None, help="Optional redacted audit JSONL file for AIx release enforcement.")
    release_parser.add_argument("--min-aix-score-average", type=float, default=0.85, help="Minimum allowed average AIx score when --audit-log is supplied.")
    release_parser.add_argument("--min-aix-score-min", type=float, default=0.5, help="Minimum allowed lowest AIx score when --audit-log is supplied.")
    release_parser.add_argument("--max-aix-hard-blockers", type=int, default=0, help="Maximum allowed AIx hard blockers when --audit-log is supplied.")
    release_parser.add_argument(
        "--allowed-aix-decision",
        action="append",
        default=None,
        help="Allowed final AIx decision in release audit logs. Can be passed multiple times; defaults to accept and revise.",
    )
    release_parser.add_argument("--skip-local-check", action="store_true", help="Skip scripts/dev.py check.")
    release_parser.add_argument("--lyapunov-report", default=None, help="Optional Lyapunov stability JSON report to enforce.")
    release_parser.add_argument("--spectral-report", default=None, help="Optional spectral stability JSON report to enforce.")
    release_parser.add_argument("--hidden-constraint-report", default=None, help="Optional hidden-constraint JSON report to enforce.")
    release_parser.add_argument("--debt-calibration-report", default=None, help="Optional debt-calibration JSON report to enforce.")
    release_parser.add_argument("--ctg-library-report", default=None, help="Optional CTG library JSON report to enforce.")
    release_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    release_parser.set_defaults(func=command_release_check)

    validate_adapter_parser = subparsers.add_parser("validate-adapter", help="Validate one adapter JSON file.")
    validate_adapter_parser.add_argument("adapter", help="Path to adapter JSON.")
    validate_adapter_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_adapter_parser.set_defaults(func=command_validate_adapter)

    validate_gallery_parser = subparsers.add_parser("validate-gallery", help="Validate the adapter gallery.")
    validate_gallery_parser.add_argument("--run-examples", action="store_true", help="Run executable examples.")
    validate_gallery_parser.add_argument("--json", action="store_true", help="Emit JSON.")
    validate_gallery_parser.set_defaults(func=command_validate_gallery)

    scaffold_parser = subparsers.add_parser("scaffold", help="Create a starter adapter package.")
    scaffold_parser.add_argument("domain", help="Human-readable domain name.")
    scaffold_parser.add_argument("--output-dir", default="examples", help="Directory for generated files.")
    scaffold_parser.add_argument("--force", action="store_true", help="Overwrite existing scaffold files.")
    scaffold_parser.add_argument("--dry-run", action="store_true", help="Show files that would be created without writing them.")
    scaffold_parser.set_defaults(func=command_scaffold)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        validate_cli_paths(args)
        return args.func(args)
    except CliError as exc:
        print_cli_error(exc, json_output=getattr(args, "json", False))
        return exc.exit_code
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        error = CliError(str(exc), exit_code=EXIT_USAGE)
        print_cli_error(error, json_output=getattr(args, "json", False))
        return error.exit_code


if __name__ == "__main__":
    sys.exit(main())
