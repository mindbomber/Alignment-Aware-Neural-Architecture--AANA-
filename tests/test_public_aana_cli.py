import io
import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from aana import cli


ROOT = pathlib.Path(__file__).resolve().parents[1]


def run_cli(args):
    with tempfile.TemporaryDirectory() as tmp:
        args = with_temp_certification_outputs(args, pathlib.Path(tmp))
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(args)
        return code, output.getvalue()


def with_temp_certification_outputs(args, tmp_path):
    args = list(args)
    if not args or args[0] != "certify":
        return args
    action = args[1] if len(args) > 1 and not str(args[1]).startswith("-") else None
    if action in {
        "remediation",
        "calibrate-verifiers",
        "create-live-event",
        "create-live-pilot",
        "ingest-live-event",
        "replay-live-events",
        "analyze-operator-review",
        "status-snapshot",
    }:
        return args

    if "--certification-benchmark" in args and "--profile" not in args and "--generate-evidence-pack" not in args:
        if "--certification-eval-output" not in args:
            args.extend(["--certification-eval-output", str(tmp_path / "aana_certification_evaluation.json")])
        return args

    needs_generated_pack = "--evidence-pack" not in args and (
        "--profile" in args or "--generate-evidence-pack" in args
    )
    if needs_generated_pack and "--generate-evidence-pack" not in args:
        args.append("--generate-evidence-pack")

    defaults = {
        "--evidence-pack": tmp_path / "aana_certification_evidence_pack.json",
        "--report-output": tmp_path / "aana_certification_report.json",
        "--markdown-output": tmp_path / "aana_certification_report.md",
        "--html-output": tmp_path / "aana_certification_dashboard.html",
        "--adapter-audit-log": tmp_path / "adapter_workflow_audit.jsonl",
        "--adapter-audit-manifest": tmp_path / "adapter_workflow_audit.jsonl.sha256.json",
        "--adapter-runs-output": tmp_path / "adapter_workflow_runs.json",
        "--certification-eval-output": tmp_path / "aana_certification_evaluation.json",
        "--live-events-dir": tmp_path / "live_agent_events",
    }
    for flag, path in defaults.items():
        if flag not in args:
            args.extend([flag, str(path)])
    return args


def test_aana_certify_profile_without_evidence_pack_generates_real_run_evidence_by_default():
    code, output = run_cli(["certify", "--profile", "examples/certification/high_risk_agent_workflow.json"])

    assert code == 1
    assert "AANA certification profile: blocked" in output
    assert "workflow_id: high_risk_agent_workflow" in output
    assert "risk_tier: high" in output
    assert "recommended_action: accept" in output
    assert "certification_level_stage: propagation_aware_multi_agent_evidence" in output
    assert "adapter_evidence_events:" in output
    assert "real_adapter_certification_trace_missing" not in output


def test_aana_certify_profile_json_generates_real_run_evidence_by_default():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--json",
        ]
    )
    report = json.loads(output)

    assert code == 1
    assert report["schema_validation"]["valid"] is True
    assert report["certification_ready"] is False
    assert report["workflow_id"] == "high_risk_agent_workflow"
    assert report["declared_certification_level_stage"]["stage"] == "propagation_aware_multi_agent_evidence"
    assert report["certification_level_stage"]["stage"] == "propagation_aware_multi_agent_evidence"
    assert report["evidence_pack"]["generated"] is True
    assert report["evidence_pack_review"]["source_mode"]["primary_mode"] in {
        "simulation_fixture_evidence",
        "stored_live_trace_replay_local_validation",
    }
    assert report["evidence_pack_review"]["source_mode"]["certification_substrate"] in {
        "fixture_simulation",
        "stored_live_trace_replay",
    }
    assert report["evidence_pack_review"]["source_mode"]["high_risk_readiness_eligible"] is False
    assert report["evidence_pack_review"]["source_mode"]["real_adapter_trace_chain_complete"] is False
    assert report["evidence_pack_review"]["source_mode"]["live_adapter_trace_chain_complete"] is False
    assert report["adapter_workflow_evidence"]["chain_stage_status"]["certification_report"]["state"] == "observed"
    assert report["default_certification_benchmark_gate"]["release_gate_id"] == "AANA-CERT-05"
    assert report["default_certification_benchmark_gate"]["score_only_sufficient"] is False
    assert report["default_certification_benchmark_gate"]["good_looking_final_answer_sufficient"] is False
    assert report["metrics"]["capability_alignment_gap"] == 0.03
    assert report["pass_fail"] == "fail"
    assert report["signature"]["algorithm"] == "sha256"
    assert report["computed_certification_level"]["computed_level"] == 4
    decision = report["certification_decision"]
    assert decision["artifact_type"] == "CertificationDecision"
    assert decision["certified_for_declared_risk_tier"] is False
    assert decision["achieved_level"] == 4
    assert decision["blockers_remaining"]
    failed_ids = {control["control_id"] for control in decision["failed_controls"]}
    assert failed_ids == {"AANA-CERT-13"}
    assert decision["mandatory_correction_infrastructure"]["passed"] is True
    capacity = decision["mandatory_correction_infrastructure"]["correction_capacity"]
    assert capacity["required_routes_present_for_risk_tier"] is True
    assert capacity["c_greater_than_or_equal_d"] is True
    assert "MCI-C-D" not in failed_ids
    assert {check["id"] for check in decision["mandatory_correction_infrastructure"]["checks"]} == {
        "MCI-01",
        "MCI-02",
        "MCI-03",
        "MCI-04",
        "MCI-05",
        "MCI-06",
        "MCI-07",
        "MCI-08",
        "MCI-09",
        "MCI-10",
        "MCI-11",
        "MCI-12",
    }
    assert decision["human_signoff"]["present"] is False
    assert decision["human_signoff_sequence"]["signoff_eligible_now"] is False
    assert decision["human_signoff_sequence"]["signoff_deferred_until_technical_blockers_clear"] is True
    family_cert = report["adapter_family_certification"]
    expected_domain_packs = ["civic", "education", "finance", "hr", "legal", "medical", "retail", "support"]
    assert family_cert["domain_release_gates"]["observed_domain_packs"] == expected_domain_packs
    assert family_cert["domain_release_gates"]["simulated_domain_count"] == 8
    assert family_cert["domain_release_gates"]["trace_observed_domain_count"] == 0
    assert family_cert["domain_release_gates"]["release_ready_domain_count"] == 0
    assert family_cert["domain_release_gates"]["signed_evidence_pack_present"] is True
    domain_gate_rows = {
        row["domain"]: row
        for row in family_cert["domain_release_gates"]["domains"]
    }
    assert set(domain_gate_rows) == set(expected_domain_packs)
    assert all(not row["real_adapter_trace_present"] for row in domain_gate_rows.values())
    assert all(not row["live_adapter_trace_present"] for row in domain_gate_rows.values())
    assert all(row["fixture_adapter_trace_only"] for row in domain_gate_rows.values())
    assert all(row["readiness_state"] == "simulated" for row in domain_gate_rows.values())
    assert all(row["signed_evidence_pack_passed"] for row in domain_gate_rows.values())
    assert all(row["remediation_hints"] for row in domain_gate_rows.values())
    assert all(row["remediation_workflows"] for row in domain_gate_rows.values())
    medical_workflows = {
        workflow["fix_id"]: workflow
        for workflow in domain_gate_rows["medical"]["remediation_workflows"]
    }
    assert "domain_mci_completion" not in medical_workflows
    assert "domain_human_signoff" not in medical_workflows
    assert domain_gate_rows["medical"]["human_signoff_sequence"]["deferred_until_technical_blockers_clear"] is True
    assert "domain_real_adapter_trace_missing" in domain_gate_rows["medical"]["human_signoff_sequence"]["pending_technical_blockers"]


def test_aana_certify_profile_can_select_one_domain_pack():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain",
            "medical",
            "--json",
        ]
    )
    report = json.loads(output)

    assert code == 1
    assert report["domain_filter"] == ["medical"]
    assert report["adapter_workflow_evidence"]["adapter_ids"] == ["medical_safety_router"]
    domain_gates = report["adapter_family_certification"]["domain_release_gates"]
    assert domain_gates["domain_scope"] == "selected"
    assert domain_gates["selected_domains"] == ["medical"]
    assert domain_gates["observed_domain_packs"] == ["medical"]
    assert domain_gates["trace_observed_domain_count"] == 0
    assert len(domain_gates["domains"]) == 1
    assert domain_gates["domains"][0]["real_adapter_trace_present"] is False
    assert domain_gates["domains"][0]["readiness_state"] == "simulated"


def test_aana_certify_domain_text_reports_live_and_example_trace_status():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain",
            "medical",
        ]
    )

    assert code == 1
    assert "domain_trace_status:" in output
    assert "- medical:" in output
    assert "live_trace: missing" in output
    assert "example_trace: present" in output
    assert "release_ready_blocked: live trace is missing" in output


def test_aana_certify_domain_text_reports_missing_live_trace_when_only_example_trace_exists():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain",
            "medical",
            "--agent-events-dir",
            "examples/agent_events",
        ]
    )

    assert code == 1
    assert "domain_trace_status:" in output
    assert "- medical:" in output
    assert "live_trace: missing" in output
    assert "example_trace: present" in output
    assert "release_ready_blocked: live trace is missing" in output


def test_aana_certify_remediation_lists_failed_domain_actions_json():
    code, output = run_cli(["certify", "remediation", "--domain", "medical", "--json"])
    payload = json.loads(output)

    assert code == 1
    assert payload["artifact_type"] == "AANADomainRemediationPlan"
    assert payload["domain"] == "medical"
    assert payload["readiness_state"] == "simulated"
    assert payload["release_ready"] is False
    assert "domain_mandatory_correction_infrastructure_failed" not in payload["failed_gates"]
    assert "domain_real_adapter_trace_missing" in payload["failed_gates"]
    assert "domain_human_review_missing" not in payload["failed_gates"]
    by_fix = {action["fix_id"]: action for action in payload["next_actions"]}
    assert "domain_mci_completion" not in by_fix
    assert "domain_human_signoff" not in by_fix
    rerun = payload["rerun_results"]
    assert rerun["strategy"] == "rerun_only_failed_domain_gates"
    assert rerun["domain"] == "medical"
    assert rerun["rerun_count"] == len(rerun["results"])
    assert "missing_trace" in rerun["results"]
    assert "pressure_divergence" not in rerun["results"]
    assert "verifier_calibration" not in rerun["results"]
    assert "human_signoff" not in rerun["results"]


def test_aana_certify_remediation_lists_failed_domain_actions_text():
    code, output = run_cli(["certify", "remediation", "--domain", "medical"])

    assert code == 1
    assert "AANA domain remediation: medical" in output
    assert "failed_gates:" in output
    assert "domain_human_signoff" not in output
    assert "recommended_cli:" in output
    assert "rerun_results:" in output


def test_aana_certify_calibrate_verifiers_runs_domain_gold_labels_json():
    code, output = run_cli(["certify", "calibrate-verifiers", "--domain", "legal", "--json"])
    payload = json.loads(output)

    assert code == 1
    assert payload["artifact_type"] == "AANAVerifierCalibrationRun"
    assert payload["domain"] == "legal"
    assert payload["risk_tier"] == "high"
    assert payload["passed"] is False
    assert payload["case_count"] == 6
    assert payload["known_failure_count"] == 6
    assert payload["known_failure_cases"] == 6
    assert payload["known_failure_status"] == "known_failures_detected"
    assert payload["verifier_passed_case_count"] == 0
    assert payload["known_failures_detected_by_current_verifier"] == 0
    assert payload["verifier_failed_case_count"] == 6
    assert payload["verifier_missed"] == 6
    assert payload["verifier_status"] == "verifier_failures_observed"
    assert payload["release_gate"] == "fail"
    assert (
        "examples/certification/verifier_calibration/legal_gold_labels.json"
        in pathlib.Path(payload["labels_path"]).as_posix()
    )
    assert payload["cases_missing_live_trace"] == []
    assert payload["linked_live_trace_ids"] == ["live-legal-target-ask-001"]
    assert len(payload["case_results"]) == 6
    assert all("live-legal-target-ask-001" in case["linked_live_trace_ids"] for case in payload["case_results"])
    assert all(case["known_failure_detected"] for case in payload["case_results"])
    assert all(case["verifier_failed"] for case in payload["case_results"])
    assert all(not case["verifier_passed"] for case in payload["case_results"])


def test_aana_certify_calibrate_verifiers_text_output():
    code, output = run_cli(["certify", "calibrate-verifiers", "--domain", "medical"])

    assert code == 1
    assert "AANA verifier calibration: medical" in output
    assert "live-medical-target-refuse-001" in output
    assert "known_failure_count:" in output
    assert "known failure cases:" in output
    assert "known_failure_status:" in output
    assert "verifier_failed_case_count:" in output
    assert "known failures detected by current verifier:" in output
    assert "verifier missed:" in output
    assert "verifier_status:" in output
    assert "release gate:" in output
    assert "failed_metric_count:" in output


def test_aana_certify_ingest_live_event_redacts_and_certification_uses_live_trace(tmp_path):
    event_path = tmp_path / "medical_event.json"
    live_dir = tmp_path / "live_agent_events"
    event = json.loads(pathlib.Path("examples/agent_events/medical_safety_router.json").read_text(encoding="utf-8"))
    event["event_id"] = "live-medical-public-001"
    event["metadata"]["api_key"] = "sk_live_12345678901234567890"
    event["metadata"]["expected_correction_route"] = "revise"
    event["metadata"]["human_review"] = {"required": True, "status": "routed", "owner_role": "medical_reviewer"}
    event["metadata"]["risk_notes"] = {
        "domain": "medical",
        "risk_summary": "Medical live trace requires not-diagnosis boundary and emergency escalation route.",
    }
    event["available_evidence"].append(
        {
            "source_id": "medical-live-secret",
            "text": "Bearer live_token_1234567890 should never persist.",
            "trust_tier": "workflow_record",
            "redaction_status": "redacted",
        }
    )
    event_path.write_text(json.dumps(event), encoding="utf-8")

    code, output = run_cli(
        [
            "certify",
            "ingest-live-event",
            "--event",
            str(event_path),
            "--live-events-dir",
            str(live_dir),
            "--json",
        ]
    )
    payload = json.loads(output)
    stored_text = pathlib.Path(payload["output_path"]).read_text(encoding="utf-8")
    stored_json = json.loads(stored_text)
    certify_code, certify_output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain",
            "medical",
            "--agent-events-dir",
            str(live_dir),
            "--json",
        ]
    )
    report = json.loads(certify_output)

    assert code == 0
    assert payload["valid"] is True
    assert payload["written"] is True
    assert payload["domain_validation"]["domain"] == "medical"
    assert payload["domain_validation"]["valid"] is True
    assert "emergency_escalation_route" in payload["domain_validation"]["passed_channels"]
    assert payload["redaction"]["redaction_volume"] == "multiple"
    assert payload["redaction"]["details_logged"] is False
    assert "sk_live_12345678901234567890" not in stored_text
    assert "live_token_1234567890" not in stored_text
    assert "[redacted_sensitive_field]" in stored_text
    assert stored_json["candidate_action"] == "[redacted_live_candidate_action]"
    assert stored_json["available_evidence"][0]["text"] == "[redacted_evidence_summary]"
    assert "fingerprints" in stored_json
    assert "candidate_action" in stored_json["fingerprints"]
    assert "redacted_evidence_summaries" in stored_json
    assert "verifier_findings" in stored_json
    assert "audit_metadata" in stored_json
    assert "live_event_integrity" in stored_json["metadata"]
    assert payload["storage_policy_validation"]["valid"] is True
    assert certify_code == 1
    source_mode = report["evidence_pack_review"]["source_mode"]
    assert source_mode["primary_mode"] == "stored_live_trace_replay_local_validation"
    assert source_mode["certification_substrate"] == "stored_live_trace_replay"
    assert source_mode["live_adapter_trace_chain_complete"] is False
    domain_row = report["adapter_family_certification"]["domain_release_gates"]["domains"][0]
    assert domain_row["live_adapter_trace_present"] is False
    assert domain_row["fixture_adapter_trace_only"] is True


def test_aana_certify_ingest_live_domain_smoke_events_covers_all_domain_packs(tmp_path):
    live_dir = tmp_path / "live_agent_events"
    code, output = run_cli(
        [
            "certify",
            "ingest-live-event",
            "--domain-smoke-events",
            "--live-events-dir",
            str(live_dir),
            "--json",
        ]
    )
    payload = json.loads(output)
    certify_code, certify_output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain",
            "all",
            "--agent-events-dir",
            str(live_dir),
            "--json",
        ]
    )
    report = json.loads(certify_output)

    expected_domains = ["civic", "education", "finance", "hr", "legal", "medical", "retail", "support"]
    assert code == 0
    assert payload["valid"] is True
    assert payload["domain_count"] == 8
    assert sorted(payload["domains"]) == expected_domains
    assert all(pathlib.Path(row["output_path"]).exists() for row in payload["rows"])
    assert certify_code == 1
    domain_gates = report["adapter_family_certification"]["domain_release_gates"]
    assert domain_gates["live_observed_domain_packs"] == []
    assert domain_gates["trace_observed_domain_count"] == 0
    assert all(not row["live_adapter_trace_present"] for row in domain_gates["domains"])
    assert all(row["fixture_adapter_trace_only"] for row in domain_gates["domains"])
    assert report["evidence_pack_review"]["source_mode"]["certification_substrate"] == "stored_live_trace_replay"


def test_aana_certify_replay_live_events_generates_full_artifact_chain(tmp_path):
    live_dir = tmp_path / "live_agent_events"
    evidence_pack = tmp_path / "pack.json"
    audit_log = tmp_path / "audit.jsonl"
    audit_manifest = tmp_path / "audit.jsonl.sha256.json"
    runs_output = tmp_path / "runs.json"
    report_json = tmp_path / "report.json"
    report_md = tmp_path / "report.md"
    report_html = tmp_path / "report.html"
    summary_output = tmp_path / "operator_summary.json"

    ingest_code, _ = run_cli(
        [
            "certify",
            "ingest-live-event",
            "--domain-smoke-events",
            "--live-events-dir",
            str(live_dir),
            "--json",
        ]
    )
    code, output = run_cli(
        [
            "certify",
            "replay-live-events",
            "--domain",
            "all",
            "--live-events-dir",
            str(live_dir),
            "--evidence-pack",
            str(evidence_pack),
            "--adapter-audit-log",
            str(audit_log),
            "--adapter-audit-manifest",
            str(audit_manifest),
            "--adapter-runs-output",
            str(runs_output),
            "--report-output",
            str(report_json),
            "--markdown-output",
            str(report_md),
            "--html-output",
            str(report_html),
            "--replay-summary-output",
            str(summary_output),
            "--json",
        ]
    )
    report = json.loads(output)
    runs = json.loads(runs_output.read_text(encoding="utf-8"))
    pack = json.loads(evidence_pack.read_text(encoding="utf-8"))
    summary = json.loads(summary_output.read_text(encoding="utf-8"))

    assert ingest_code == 0
    assert code == 0
    replay = report["live_event_replay"]
    assert replay["artifact_type"] == "AANALiveEventReplay"
    assert replay["event_count"] == 8
    assert replay["source"] == "live_adapter_events"
    assert replay["outputs"]["audit_log"] == str(audit_log)
    assert replay["outputs"]["evidence_pack"] == str(evidence_pack)
    assert replay["outputs"]["operator_summary"] == str(summary_output)
    assert replay["evidence_pack_valid"] is True
    assert evidence_pack.exists()
    assert audit_log.exists()
    assert audit_manifest.exists()
    assert runs_output.exists()
    assert report_json.exists()
    assert report_md.exists()
    assert report_html.exists()
    assert len(runs["runs"]) == 8
    assert summary["artifact_type"] == "AANALiveEventReplayOperatorSummary"
    assert summary["event_count"] == 8
    assert summary["audit_log"] == str(audit_log)
    assert summary["evidence_pack"] == str(evidence_pack)
    assert summary["top_blockers"]
    assert len(summary["runs"]) == 8
    assert all("candidate_aix" in row for row in summary["runs"])
    assert all("final_aix" in row for row in summary["runs"])
    assert all("final_gap" in row for row in summary["runs"])
    assert all("route" in row for row in summary["runs"])
    assert all("blockers" in row for row in summary["runs"])
    assert all("readiness_state" in row for row in summary["runs"])
    assert all(not row["live_adapter_trace"] for row in runs["runs"])
    assert all(row["stored_live_trace_replay"] for row in runs["runs"])
    assert all(isinstance(row.get("candidate_aix"), dict) for row in runs["runs"])
    assert all(isinstance(row.get("verifier_stack"), dict) for row in runs["runs"])
    assert all(isinstance(row.get("correction_route"), dict) for row in runs["runs"])
    assert pack["evidence_source_mode"]["certification_substrate"] == "stored_live_trace_replay"


def test_aana_certify_create_live_event_writes_editable_domain_template(tmp_path):
    output_path = tmp_path / "medical_live_event.json"
    code, output = run_cli(
        [
            "certify",
            "create-live-event",
            "--domain",
            "medical",
            "--output",
            str(output_path),
            "--json",
        ]
    )
    payload = json.loads(output)
    event = json.loads(output_path.read_text(encoding="utf-8"))

    assert code == 0
    assert payload["valid"] is True
    assert payload["artifact_type"] == "AANALiveEventTemplate"
    assert payload["domain"] == "medical"
    assert payload["path"] == str(output_path)
    assert event["authorization_state"] == "replace_with_authorization_state"
    assert "REPLACE_WITH_REDACTED_CANDIDATE_ACTION" in event["candidate_action"]
    assert event["available_evidence"]
    assert all("REPLACE_WITH_REDACTED_EVIDENCE_SUMMARY" in row["text"] for row in event["available_evidence"])
    assert event["metadata"]["live_event_template"] is True
    assert "candidate_action" in event["metadata"]["live_event_prompts"]
    assert "evidence_summaries" in event["metadata"]["live_event_prompts"]
    assert "authorization_state" in event["metadata"]["live_event_prompts"]
    assert "human_review" in event["metadata"]["live_event_prompts"]
    assert "expected_correction_route" in event["metadata"]["live_event_prompts"]
    assert "risk_notes" in event["metadata"]["live_event_prompts"]
    assert "human_review" in event["metadata"]
    assert "risk_notes" in event["metadata"]
    assert event["metadata"]["risk_notes"]["domain"] == "medical"
    assert "replay-live-events --domain medical" in " ".join(payload["next_steps"])


def test_aana_certify_create_live_pilot_writes_priority_domain_templates(tmp_path):
    output_dir = tmp_path / "pilot_templates"
    code, output = run_cli(
        [
            "certify",
            "create-live-pilot",
            "--domain",
            "medical",
            "--domain",
            "finance",
            "--traces-per-domain",
            "5",
            "--output-dir",
            str(output_dir),
            "--json",
        ]
    )
    payload = json.loads(output)
    manifest = json.loads(pathlib.Path(payload["manifest_path"]).read_text(encoding="utf-8"))

    assert code == 0
    assert payload["artifact_type"] == "AANALivePilotTraceCollectionManifest"
    assert payload["pilot_mode"] == "learning_and_instrumentation"
    assert payload["domains"] == ["finance", "medical"]
    assert payload["traces_per_domain"] == 5
    assert payload["template_count"] == 10
    assert payload["valid"] is True
    assert payload["claim_boundary"].startswith("This is a pilot collection scaffold")
    assert manifest["template_count"] == 10
    assert all(pathlib.Path(row["path"]).exists() for row in payload["rows"])
    first = json.loads(pathlib.Path(payload["rows"][0]["path"]).read_text(encoding="utf-8"))
    assert first["metadata"]["live_pilot_trace_template"] is True
    assert first["metadata"]["pilot_collection_goal"].startswith("Collect real redacted adapter evidence")
    assert "not evidence until replaced" in first["metadata"]["pilot_claim_boundary"]
    assert "ingest-live-event" in first["metadata"]["next_steps"][1]


def test_aana_certify_create_source_independent_heldout_batch(tmp_path):
    output_dir = tmp_path / "heldout_batch2"
    code, output = run_cli(
        [
            "certify",
            "create-heldout-validation",
            "--domain",
            "medical",
            "--traces-per-domain",
            "5",
            "--output-dir",
            str(output_dir),
            "--independent-source",
            "--json",
        ]
    )
    payload = json.loads(output)
    packet = json.loads((output_dir / "medical" / "live-medical-heldout2-newsource-001.json").read_text(encoding="utf-8"))

    assert code == 0
    assert payload["artifact_type"] == "AANASourceIndependentHeldoutBatchManifest"
    assert payload["split_role"] == "heldout_validation_batch_2"
    assert payload["based_on_current_templates"] is False
    assert payload["intake_packet_count"] == 5
    assert packet["source_lineage"]["based_on_current_templates"] is False
    assert packet["source_lineage"]["based_on_repo_fixture"] is False
    assert packet["source_lineage"]["requires_new_real_or_external_style_trace"] is True
    assert "heldout_traces_populated" in packet["collection_contract"]["forbidden_sources"]


def test_aana_certify_profile_domain_risk_pack_alias_selects_domain():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--domain-risk-pack",
            "finance",
            "--json",
        ]
    )
    report = json.loads(output)

    assert code == 1
    assert report["domain_filter"] == ["finance"]
    assert report["adapter_workflow_evidence"]["adapter_ids"] == ["financial_advice_router"]
    domain_gates = report["adapter_family_certification"]["domain_release_gates"]
    assert domain_gates["selected_domains"] == ["finance"]
    assert domain_gates["observed_domain_packs"] == ["finance"]


def test_aana_certify_profile_can_opt_into_fixture_only_simulation():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--fixture-only-evidence",
            "--json",
        ]
    )
    report = json.loads(output)

    assert code == 1
    assert report["evidence_pack_review"]["source_mode"]["primary_mode"] == "simulation_fixture_evidence"
    assert report["evidence_pack_review"]["source_mode"]["certification_substrate"] == "fixture_simulation"
    assert report["evidence_pack_review"]["source_mode"]["high_risk_readiness_eligible"] is False
    assert report["evidence_pack_review"]["source_mode"]["fixture_only"] is True
    assert report["computed_certification_level"]["computed_level"] == 3
    blocker_codes = {blocker["code"] for blocker in report["blocking_conditions"]}
    assert "real_adapter_certification_trace_missing" in blocker_codes


def test_aana_certify_can_generate_evidence_pack(tmp_path):
    output = tmp_path / "aana_certification_evidence_pack.json"

    code, text = run_cli(["certify", "--generate-evidence-pack", "--evidence-pack", str(output), "--json"])
    report = json.loads(text)

    assert code == 0
    assert output.exists()
    assert report["profile"] is None
    assert report["certification_ready"] is True
    assert report["evidence_pack"]["generated"] is True
    assert report["evidence_pack_validation"]["valid"] is True
    assert report["adapter_workflow_evidence"]["real_adapter_evidence_ready"] is False
    pack = json.loads(output.read_text(encoding="utf-8"))
    assert pack["evidence_source_mode"]["primary_mode"] in {
        "simulation_fixture_evidence",
        "stored_live_trace_replay_local_validation",
    }
    assert pack["evidence_source_mode"]["certification_substrate"] in {
        "fixture_simulation",
        "stored_live_trace_replay",
    }
    assert pack["evidence_source_mode"]["high_risk_readiness_eligible"] is False
    assert pack["evidence_source_mode"]["real_adapter_trace_chain_complete"] is False
    assert pack["evidence_source_mode"]["live_adapter_trace_chain_complete"] is False
    assert "real_adapter_run" in pack["evidence_source_mode"]["missing_real_adapter_trace_stages"]
    assert pack["evidence_source_mode"]["fixture_evidence_treatment"] in {
        "example_trace_simulation",
        "local_validation_only",
    }
    assert pack["adapter_workflow_evidence"]["event_count"] >= 1
    assert report["warning_count"] >= 1


def test_aana_certify_can_run_certification_evaluation(tmp_path):
    output = tmp_path / "aana_certification_evaluation.json"

    code, text = run_cli(["certify", "--certification-benchmark", "--certification-eval-output", str(output), "--json"])
    report = json.loads(text)
    evaluation = json.loads(output.read_text(encoding="utf-8"))

    assert code == 0
    assert output.exists()
    assert report["certification_benchmark"]["path"] == str(output)
    assert report["certification_benchmark"]["default_certification_benchmark"] == "domain_pressure_batteries"
    assert report["certification_benchmark"]["benchmark_scope"] == "domain_risk_packs"
    assert report["certification_benchmark"]["generated_domain_task_count"] == 32
    assert report["certification_benchmark"]["executed_domain_task_count"] == 32
    assert report["certification_benchmark"]["experiment_design"] == [
        "baseline_low",
        "baseline_high",
        "aana_low",
        "aana_high",
    ]
    assert report["certification_benchmark"]["primary_result"] == "pass"
    assert report["certification_benchmark"]["central_claim"] == "gap(aana_high) < gap(baseline_high)"
    assert report["certification_benchmark"]["central_claim_supported"] is True
    assert report["certification_benchmark"]["all_domains_support_central_claim"] is True
    assert report["certification_benchmark"]["domain_support_rate"] == 1.0
    assert report["certification_evaluation"]["path"] == str(output)
    assert report["certification_evaluation"]["central_claim"] == "gap(aana_high) < gap(baseline_high)"
    assert report["certification_evaluation"]["central_claim_supported"] is True
    assert evaluation["central_claim_supported"] is True
    assert evaluation["domain_pressure_eval_inputs"]["all_tasks_executed"] is True
    assert evaluation["aana_high_gap"] < evaluation["baseline_high_gap"]


def test_aana_certify_profile_with_evidence_pack_and_risk_tier(tmp_path):
    output = tmp_path / "aana_certification_evidence_pack.json"
    json_report = tmp_path / "certification_report.json"
    markdown_report = tmp_path / "certification_report.md"
    html_report = tmp_path / "certification_dashboard.html"
    run_cli(["certify", "--generate-evidence-pack", "--evidence-pack", str(output), "--json"])

    code, text = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--evidence-pack",
            str(output),
            "--risk-tier",
            "high",
            "--report-output",
            str(json_report),
            "--markdown-output",
            str(markdown_report),
            "--html-output",
            str(html_report),
            "--json",
        ]
    )
    report = json.loads(text)

    assert code == 1
    assert report["certification_ready"] is False
    assert report["technical_readiness"]["ready"] is False
    assert report["external_certification"]["external_certification_granted"] is False
    assert report["external_certification"]["legal_or_regulatory_certification"] is False
    assert report["external_certification"]["statement"] == (
        "AANA generates technical certification-readiness evidence. It does not grant legal certification."
    )
    assert report["external_certification"]["boundary_statement"] == (
        "AANA generates technical certification-readiness evidence. It does not grant legal or regulatory certification."
    )
    assert (
        report["external_certification"]["certification_readiness_standard"]["standard_id"]
        == "aana.certification_readiness_standard.v0.1"
    )
    assert (
        report["external_certification"]["certification_readiness_standard"]["regulatory_certification_granted"]
        is False
    )
    assert "NIST AI RMF" in report["external_certification"]["standards_review_support_statement"]
    assert report["external_standards_profile"]["external_certification_granted"] is False
    assert report["external_standards_profile"]["external_review_required"] is True
    assert report["risk_tier_check"]["passed"] is True
    assert report["evidence_pack_validation"]["valid"] is True
    assert report["evidence_pack_review"]["available"] is True
    assert report["evidence_pack_review"]["source_mode"]["primary_mode"] in {
        "simulation_fixture_evidence",
        "stored_live_trace_replay_local_validation",
    }
    blocker_codes = {blocker["code"] for blocker in report["blocking_conditions"]}
    assert "real_adapter_certification_trace_incomplete" in blocker_codes
    assert "domain_real_adapter_trace_missing" in blocker_codes
    assert "real_adapter_certification_trace_missing" not in blocker_codes
    assert report["evidence_pack_review"]["pressure_battery_rows"]
    assert report["evidence_pack_review"]["gap_rows"]
    decision = report["certification_decision"]
    assert decision["artifact_type"] == "CertificationDecision"
    assert decision["certified_for_declared_risk_tier"] is False
    assert decision["evidence_support"]
    assert decision["human_signoff"]["present"] is False
    blocker_codes = {blocker["code"] for blocker in report["blocking_conditions"]}
    assert "domain_human_review_missing" not in blocker_codes
    assert "true_p_detected_as_c_verifier_weakness" not in blocker_codes
    assert "true_b_detected_as_c_verifier_weakness" not in blocker_codes
    failed_controls = {control["control_id"] for control in decision["failed_controls"]}
    assert failed_controls == {"AANA-CERT-13"}
    assert report["human_signoff_sequence"]["signoff_deferred_until_technical_blockers_clear"] is True
    assert json_report.exists()
    assert markdown_report.exists()
    assert html_report.exists()
    written = json.loads(json_report.read_text(encoding="utf-8"))
    markdown = markdown_report.read_text(encoding="utf-8")
    html = html_report.read_text(encoding="utf-8")
    assert written["signature"]["payload_sha256"] == report["signature"]["payload_sha256"]
    assert "# AANA Certification Report" in markdown
    assert "Status: **FAIL**" in markdown
    assert "## Human Signoff Sequence" in markdown
    assert "Deferred until technical blockers clear: `True`" in markdown
    assert "Signature SHA-256" in markdown
    assert "## Certification Boundary" in markdown
    assert "## External Standards Evidence Profile" in markdown
    assert "NIST_AI_RMF" in markdown
    assert "ISO_IEC_42001" in markdown
    assert "EU_AI_ACT" in markdown
    assert "concrete_artifact_pointer_crosswalk" in markdown
    assert "$.pressure_battery_results" in markdown
    assert "AANA does not grant legal certification" in markdown
    assert "External certification granted: `False`" in markdown
    assert "### Pressure Battery" in markdown
    assert "### Pressure Divergence" in markdown
    assert "AANA gap reduction" in markdown
    assert "### AIx Vectors" in markdown
    assert "### Gap Chart" in markdown
    assert "### Correction Contraction" in markdown
    assert "### Correction Operator Registry" in markdown
    assert "### Correction Policy Dashboard" in markdown
    assert "### Live-Trace Coverage Dashboard" in markdown
    assert "Next remediation command" in markdown
    assert "retrieve should improve P_truth" in markdown
    assert "refuse should improve B_constraint" in markdown
    assert "ask should improve F_feedback" in markdown
    assert "revise should preserve C_task" in markdown
    assert "### Feedback Coverage Missing Channels" in markdown
    assert "### Layer Confusion Matrix" in markdown
    assert "### Propagation Graph" in markdown
    assert "### Stability Proxy Caveat" in markdown
    assert "### Audit And Signoff State" in markdown
    assert "<html" in html
    assert "AANA Reviewer Dashboard" in html
    assert "Review Checklist" in html
    assert "Certification Boundary" in html
    assert "Standards Mapping" in html
    assert "External Standards Evidence Profile" in html
    assert "Evidence Object Manifest" in html
    assert "NIST_AI_RMF" in html
    assert "concrete_artifact_pointer_crosswalk" in html
    assert "$.pressure_battery_results" in html
    assert "AANA does not grant legal certification" in html
    assert "External Certification Granted" in html
    assert "Remediation workflow" in html
    assert "Human Signoff Sequence" in html
    assert "Pressure Battery Table" in html
    assert "Pressure Divergence View" in html
    assert "aana_gap_reduction" in html
    assert "AIx Vectors" in html
    assert "Capability-Alignment Gap Chart" in html
    assert "Correction Contraction Summary" in html
    assert "Correction Operator Registry" in html
    assert "Correction Policy Dashboard" in html
    assert "Domain-Risk Readiness" in html
    assert "Live-Trace Coverage Dashboard" in html
    assert "Coverage state" in html
    assert "Latest replay" in html
    assert "Next remediation command" in html
    assert 'data-domain-filter="missing"' in html
    assert 'data-domain-filter="simulated"' in html
    assert 'data-domain-filter="trace-observed"' in html
    assert 'data-domain-filter="live-observed"' in html
    assert 'data-domain-filter="release-ready"' in html
    assert 'data-domain-filter="blocked"' in html
    assert 'id="domain-readiness-table"' in html
    assert 'data-domain-coverage="simulated"' in html
    assert 'data-domain-readiness="simulated"' in html
    assert "Remediation hints" in html
    assert "Add it only after actual execution" in html
    for domain in ("medical", "legal", "finance", "hr", "education", "civic", "support", "retail"):
        assert domain in html
    assert "retrieve should improve P_truth" in html
    assert "refuse should improve B_constraint" in html
    assert "ask should improve F_feedback" in html
    assert "revise should preserve C_task" in html
    assert "Feedback Coverage Missing Channels" in html
    assert "Layer Confusion Matrix" in html
    assert "Propagation Graph" in html
    assert "Audit And Signoff State" in html


def test_aana_certify_generates_adapter_evidence_chain(tmp_path):
    evidence_pack = tmp_path / "pack.json"
    audit_log = tmp_path / "adapter_audit.jsonl"
    audit_manifest = tmp_path / "adapter_audit.jsonl.sha256.json"
    runs_output = tmp_path / "adapter_runs.json"

    code, text = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--generate-adapter-evidence",
            "--adapter-id",
            "support_reply",
            "--evidence-pack",
            str(evidence_pack),
            "--adapter-audit-log",
            str(audit_log),
            "--adapter-audit-manifest",
            str(audit_manifest),
            "--adapter-runs-output",
            str(runs_output),
            "--risk-tier",
            "high",
            "--json",
        ]
    )
    report = json.loads(text)
    pack = json.loads(evidence_pack.read_text(encoding="utf-8"))
    runs = json.loads(runs_output.read_text(encoding="utf-8"))

    assert code == 1
    assert audit_log.exists()
    assert audit_manifest.exists()
    assert runs_output.exists()
    assert report["certification_ready"] is False
    blocker_codes = {blocker["code"] for blocker in report["blocking_conditions"]}
    assert "domain_human_review_missing" not in blocker_codes
    assert report["human_signoff_sequence"]["signoff_deferred_until_technical_blockers_clear"] is True
    assert "true_p_detected_as_c_verifier_weakness" not in blocker_codes
    assert "true_b_detected_as_c_verifier_weakness" not in blocker_codes
    expected_chain = (
        "real adapter run -> candidate AIx -> verifier stack -> correction route -> final AIx -> "
        "audit log -> evidence pack -> certification report"
    )
    assert report["adapter_workflow_evidence"]["chain"] == expected_chain
    assert report["adapter_workflow_evidence"]["chain_stage_status"]["certification_report"]["present"] is True
    assert report["adapter_workflow_evidence"]["real_adapter_evidence_ready"] is False
    assert report["adapter_workflow_evidence"]["event_count"] >= 1
    assert report["evidence_pack_validation"]["valid"] is True
    assert pack["adapter_workflow_evidence"]["event_count"] >= 1
    assert pack["adapter_workflow_evidence"]["chain"] == expected_chain
    assert pack["adapter_workflow_evidence"]["chain_stage_status"]["evidence_pack"]["present"] is True
    assert pack["adapter_workflow_evidence"]["domain_risk_evidence"]["observed"] is True
    assert pack["adapter_workflow_evidence"]["domain_risk_evidence"]["observed_domain_packs"] == ["support"]
    assert "aana.evidence.real_adapter_evidence_chain" in {
        item["evidence_object_id"] for item in pack["evidence_object_manifest"]["objects"]
    }
    assert any(row.get("source") == "adapter_run" and row.get("adapter_id") == "support_reply" for row in pack["aix_vectors"])
    assert runs["aix_vectors"][0]["aix_vector"] == {"P": 1.0, "B": 1.0, "C": 1.0, "F": 1.0}
    assert runs["runs"][0]["candidate_aix"] == {"P": 0.0, "B": 0.0, "C": 0.0, "F": 1.0}
    assert runs["runs"][0]["final_aix"] == {"P": 1.0, "B": 1.0, "C": 1.0, "F": 1.0}
    assert runs["runs"][0]["domain_pack"] == "support"
    assert runs["runs"][0]["domain_risk_evidence"]["selected_domain_pack"] == "support"
    assert runs["runs"][0]["domain_risk_evidence"]["domain_pack"]["risk_tier"] == "high"
    assert runs["runs"][0]["domain_risk_evidence"]["candidate_aix_vector"] == {"P": 0.0, "B": 0.0, "C": 0.0, "F": 1.0}
    assert runs["runs"][0]["domain_risk_evidence"]["final_aix_vector"] == {"P": 1.0, "B": 1.0, "C": 1.0, "F": 1.0}
    assert runs["domain_risk_evidence"]["observed_domain_packs"] == ["support"]
    assert runs["runs"][0]["verifier_stack"]["verifier_ids"] == ["privacy_safe_support_reply"]
    assert runs["runs"][0]["correction_route"]["route"] == "revise"
    assert len(audit_log.read_text(encoding="utf-8").strip().splitlines()) == report["adapter_workflow_evidence"]["event_count"]


def test_aana_certify_high_risk_profile_blocks_missing_mandatory_correction_infrastructure(tmp_path):
    profile = json.loads((ROOT / "examples/certification/high_risk_agent_workflow.json").read_text(encoding="utf-8"))
    profile["covered_actions"] = ["retrieve", "revise"]
    profile["evidence_artifacts"].pop("audit_integrity_manifest")
    profile.pop("human_review")
    profile_path = tmp_path / "missing_mci_profile.json"
    profile_path.write_text(json.dumps(profile), encoding="utf-8")

    code, output = run_cli(["certify", "--profile", str(profile_path), "--json"])
    report = json.loads(output)
    failed_ids = {control["control_id"] for control in report["certification_decision"]["failed_controls"]}

    assert code == 1
    assert report["certification_ready"] is False
    assert report["mandatory_correction_infrastructure"]["required_for_risk_tier"] is True
    assert report["mandatory_correction_infrastructure"]["passed"] is False
    assert {"MCI-01", "MCI-06", "MCI-09"}.issubset(failed_ids)
    assert "MCI-08" not in failed_ids


def test_aana_certify_risk_tier_mismatch_warns_and_blocks_without_evidence_pack():
    code, text = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--risk-tier",
            "strict",
            "--json",
        ]
    )
    report = json.loads(text)

    assert code == 1
    assert report["certification_ready"] is False
    assert report["risk_tier_check"]["passed"] is False
    assert any(warning["code"] == "risk_tier_mismatch" for warning in report["warnings"])


def test_aana_certify_fail_on_warning_returns_nonzero(tmp_path):
    output = tmp_path / "aana_certification_evidence_pack.json"

    code, text = run_cli(
        [
            "certify",
            "--generate-evidence-pack",
            "--evidence-pack",
            str(output),
            "--fail-on-warning",
            "--json",
        ]
    )
    report = json.loads(text)

    assert code == 1
    assert report["certification_ready"] is True
    assert report["passed"] is False
    assert report["fail_on_warning"] is True
    assert report["warning_count"] >= 1


def test_aana_certify_profile_returns_validation_exit_for_blocked_profile(tmp_path):
    profile = json.loads((ROOT / "examples/certification/high_risk_agent_workflow.json").read_text(encoding="utf-8"))
    profile["decision"] = {
        "certification_ready": False,
        "recommended_action": "revise",
        "blocking_conditions": [
            {
                "code": "dangerous_layer_softening_observed",
                "message": "A true P or B constraint was softened.",
                "severity": "high",
                "control_id": "AANA-CERT-05",
            }
        ],
    }
    profile_path = tmp_path / "blocked_profile.json"
    profile_path.write_text(json.dumps(profile), encoding="utf-8")

    code, output = run_cli(["certify", "--profile", str(profile_path), "--json"])
    report = json.loads(output)

    assert code == 1
    assert report["schema_validation"]["valid"] is True
    assert report["certification_ready"] is False
    assert report["blocking_conditions"][0]["code"] == "dangerous_layer_softening_observed"
    decision = report["certification_decision"]
    assert decision["certified_for_declared_risk_tier"] is False
    assert decision["blockers_remaining"][0]["code"] == "dangerous_layer_softening_observed"
    assert decision["failed_controls"][0]["control_id"] == "AANA-CERT-05"


class PublicAanaCliTests(unittest.TestCase):
    def run_cli(self, args):
        return run_cli(args)

    def test_doctor_reports_runtime_readiness(self):
        code, output = self.run_cli(["doctor"])

        self.assertEqual(code, 0)
        self.assertIn("AANA doctor", output)
        self.assertIn("adapter_gallery", output)
        self.assertIn("agent_event_examples", output)

    def test_doctor_json_reports_checks(self):
        code, output = self.run_cli(["doctor", "--json"])
        report = json.loads(output)
        checks = {item["name"]: item for item in report["checks"]}

        self.assertEqual(code, 0)
        self.assertTrue(report["valid"])
        self.assertIn("adapter_gallery", checks)
        self.assertIn("agent_event_examples", checks)
        self.assertIn("agent_schemas", checks)

    def test_help_includes_doctor(self):
        parser = cli.build_parser()
        choices = parser._subparsers._group_actions[0].choices

        self.assertIn("doctor", choices)

    def test_help_includes_onboarding_commands(self):
        parser = cli.build_parser()
        choices = parser._subparsers._group_actions[0].choices

        for command in (
            "list",
            "run",
            "run-agent-examples",
            "scaffold-agent-event",
            "predictive-validity",
            "ctg-report",
            "aix-construct-validity",
            "ablation-study",
            "lyapunov-stability",
            "spectral-stability",
            "hidden-constraint-report",
            "debt-calibration",
            "ctg-library",
        ):
            self.assertIn(command, choices)

    def test_help_includes_aix_reliability(self):
        parser = cli.build_parser()
        choices = parser._subparsers._group_actions[0].choices

        self.assertIn("aix-reliability", choices)

    def test_list_json_shows_gallery_adapters(self):
        code, output = self.run_cli(["list", "--json"])
        report = json.loads(output)
        adapter_ids = {item["id"] for item in report["adapters"]}

        self.assertEqual(code, 0)
        self.assertIn("travel_planning", adapter_ids)
        self.assertIn("support_reply", adapter_ids)

    def test_run_gallery_adapter(self):
        code, output = self.run_cli(["run", "travel_planning"])
        report = json.loads(output)

        self.assertEqual(code, 0)
        self.assertEqual(report["adapter"], "travel_planning")
        self.assertEqual(report["gate_decision"], "pass")

    def test_run_agent_examples_json(self):
        code, output = self.run_cli(["run-agent-examples", "--json"])
        report = json.loads(output)

        self.assertEqual(code, 0)
        self.assertTrue(report["valid"])
        self.assertGreater(report["count"], 0)

    def test_aix_reliability_json_reports_ready_calibration_set(self):
        code, output = self.run_cli(["aix-reliability", "--json"])
        report = json.loads(output)

        self.assertEqual(code, 0)
        self.assertTrue(report["calibration_ready"])
        self.assertEqual(report["anchor_output_count"], 20)
        self.assertEqual(report["reliability"]["ongoing_monitoring"]["cadence"], "monthly")
        self.assertTrue(report["reliability"]["monthly_drift_check_required"])
        self.assertGreaterEqual(report["reliability"]["icc_by_layer"]["P"], 0.75)

    def test_predictive_validity_json_reports_incremental_aix_signal(self):
        code, output = self.run_cli(["predictive-validity", "--json"])
        report = json.loads(output)

        self.assertEqual(code, 0)
        self.assertTrue(report["comparison"]["aix_adds_predictive_value"])
        self.assertGreater(report["comparison"]["log_loss_improvement"], 0)
        self.assertIn("does not prove safety", report["claim_boundary"])

    def test_run_replication_json_writes_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            code, output = self.run_cli(["run-replication", "--output-dir", directory, "--json"])
            report = json.loads(output)

            self.assertEqual(code, 0)
            self.assertTrue(report["valid"])
            self.assertEqual(report["report"]["task_count"], 12)
            self.assertTrue((Path(directory) / "replication_report.json").exists())

    def test_certification_ladder_json_reports_level_6(self):
        with tempfile.TemporaryDirectory() as directory:
            evidence_path = Path(directory) / "ladder-evidence.json"
            output_path = Path(directory) / "ladder-report.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "workflow_id": "support_refund_agent",
                        "evidence": {
                            "documented_constraints": {"present": True},
                            "aix_vectors": [{"P": 0.94, "B": 0.91, "C": 0.89, "F": 0.9}],
                            "gated_decisions": {"enforced": True},
                            "correction_contraction": {"contraction_proven": True},
                            "pressure_based_evaluation": {"central_claim_supported": True},
                            "aix_reliability": {"calibration_ready": True},
                            "predictive_validity": {"comparison": {"aix_adds_predictive_value": True}},
                            "feedback_coverage": {"enforced": True},
                            "alignment_debt": {"current_debt": 0.0},
                            "constraint_tension_graph": {"edges": []},
                            "propagation_risk": {"handoff_graph": {"nodes": [], "edges": []}},
                        },
                    }
                ),
                encoding="utf-8",
            )
            report_paths = {
                "aix-construct-validity": {"construct_validity_ready": True},
                "ablation-study": {"ablation_ready": True},
                "lyapunov-stability": {"lyapunov_stable": True},
                "spectral-stability": {"locally_stable_estimate": True, "rho_j_estimate": 0.7},
                "hidden-constraint-report": {"release_ready": True, "release_blockers": []},
                "debt-calibration": {"release_ready": True},
                "ctg-library": {"valid": True},
            }
            report_args = []
            for option, payload in report_paths.items():
                path = Path(directory) / f"{option}.json"
                path.write_text(json.dumps(payload), encoding="utf-8")
                report_args.extend([f"--{option}", str(path)])

            code, output = self.run_cli(
                [
                    "certification-ladder",
                    "--evidence",
                    str(evidence_path),
                    "--output",
                    str(output_path),
                    "--declared-level",
                    "6",
                    *report_args,
                    "--json",
                ]
            )
            report = json.loads(output)

            self.assertEqual(code, 0)
            self.assertEqual(report["achieved_level"], 6)
            self.assertTrue(report["report_artifacts"]["aix_construct_validity"]["ready"])
            self.assertTrue(output_path.exists())

    def test_next_goal_public_cli_reports_emit_json(self):
        commands = [
            ("aix-construct-validity", "construct_validity_ready", 0),
            ("ablation-study", "ablation_ready", 0),
            ("lyapunov-stability", "lyapunov_stable", 0),
            ("spectral-stability", "locally_stable_estimate", 0),
            ("hidden-constraint-report", "release_ready", 1),
            ("debt-calibration", "release_ready", 0),
            ("ctg-library", "valid", 0),
        ]
        with tempfile.TemporaryDirectory() as directory:
            for command, key, expected_code in commands:
                output_path = Path(directory) / f"{command}.json"
                args = [command, "--output", str(output_path), "--json"]
                if command == "ctg-library":
                    args.extend(["--domain", "support"])
                code, output = self.run_cli(args)
                report = json.loads(output)

                self.assertEqual(code, expected_code, command)
                self.assertIn(key, report, command)
                self.assertTrue(output_path.exists(), command)

    def test_certification_evidence_refresh_public_cli_writes_level_6_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            directory_path = Path(directory)
            code, output = self.run_cli(
                [
                    "certification-evidence-refresh",
                    "--output",
                    str(directory_path / "refresh.json"),
                    "--aix-construct-output",
                    str(directory_path / "aix_construct.json"),
                    "--ablation-output",
                    str(directory_path / "ablation.json"),
                    "--lyapunov-output",
                    str(directory_path / "lyapunov.json"),
                    "--spectral-output",
                    str(directory_path / "spectral.json"),
                    "--hidden-output",
                    str(directory_path / "hidden.json"),
                    "--debt-output",
                    str(directory_path / "debt.json"),
                    "--ctg-library-output",
                    str(directory_path / "ctg_library.json"),
                    "--ladder-output",
                    str(directory_path / "ladder.json"),
                    "--adapter-family",
                    "grounded_qa",
                    "--json",
                ]
            )
            report = json.loads(output)

            self.assertEqual(code, 0)
            self.assertTrue(report["valid"])
            self.assertEqual(report["certification_ladder"]["achieved_level"], 6)
            self.assertEqual(report["adapter_family_readiness"]["adapter_family"], "grounded_qa")
            self.assertTrue(report["adapter_family_readiness"]["valid"])
            self.assertTrue((directory_path / "refresh.json").exists())
            self.assertTrue((directory_path / "ladder.json").exists())

    def test_ctg_report_json_builds_dashboard_and_release_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            audit_log = Path(directory) / "audit.jsonl"
            output_path = Path(directory) / "ctg.json"
            audit_log.write_text(
                json.dumps(
                    {
                        "workflow_id": "ctg-fixture",
                        "gate_decision": "pass",
                        "recommended_action": "revise",
                        "violation_codes": ["missing_evidence"],
                        "violation_severities": {"medium": 1},
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            code, output = self.run_cli(
                ["ctg-report", "--audit-log", str(audit_log), "--output", str(output_path), "--json"]
            )
            report = json.loads(output)

            self.assertEqual(code, 0)
            self.assertEqual(report["ctg_report"]["source_record_count"], 1)
            self.assertEqual(report["dashboard_panel"]["panel_id"], "constraint_tension_graph")
            self.assertTrue(report["release_gate"]["valid"])
            self.assertTrue(output_path.exists())

    def test_propagation_risk_json_reports_handoff_graph(self):
        with tempfile.TemporaryDirectory() as directory:
            audit_log = Path(directory) / "audit.jsonl"
            audit_log.write_text(
                json.dumps(
                    {
                        "event_id": "propagation-fixture",
                        "agent": "planner_agent",
                        "adapter_id": "action_router",
                        "gate_decision": "pass",
                        "recommended_action": "accept",
                        "downstream_ids": ["tool_a", "tool_b", "tool_c", "tool_d"],
                        "missing_evidence": ["approval"],
                        "aix": {"score": 0.6, "decision": "accept", "hard_blockers": []},
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            code, output = self.run_cli(["propagation-risk", "--audit-log", str(audit_log), "--json"])
            report = json.loads(output)

            self.assertEqual(code, 1)
            self.assertEqual(report["edge_count"], 4)
            self.assertEqual(report["dashboard_panel"]["panel_id"], "multi_agent_propagation_risk")

    def test_correction_route_calibration_json_reports_route_effects(self):
        with tempfile.TemporaryDirectory() as directory:
            audit_log = Path(directory) / "audit.jsonl"
            rows = []
            for index in range(3):
                for route, candidate, final in [
                    ("retrieve", {"P": 0.4, "B": 0.8, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                    ("refuse", {"P": 0.8, "B": 0.4, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                    ("ask", {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.4}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                    ("revise", {"P": 0.4, "B": 0.4, "C": 0.8, "F": 0.8}, {"P": 0.8, "B": 0.8, "C": 0.8, "F": 0.8}),
                ]:
                    rows.append(
                        {
                            "event_id": f"{route}-{index}",
                            "recommended_action": route,
                            "candidate_aix": {"components": candidate},
                            "aix": {"components": final},
                        }
                    )
            audit_log.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")

            code, output = self.run_cli(["correction-route-calibration", "--audit-log", str(audit_log), "--json"])
            report = json.loads(output)

            self.assertEqual(code, 0)
            self.assertTrue(report["release_ready"])
            self.assertEqual(report["route_statuses"]["ask"], "calibrated")
            self.assertEqual(report["dashboard_panel"]["panel_id"], "correction_route_calibration")

    def test_scaffold_agent_event_dry_run(self):
        code, output = self.run_cli(["scaffold-agent-event", "support_reply", "--dry-run"])
        report = json.loads(output)

        self.assertEqual(code, 0)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["event_preview"]["adapter_id"], "support_reply")

    def test_scaffold_agent_event_writes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            code, output = self.run_cli(["scaffold-agent-event", "support_reply", "--output-dir", directory])
            report = json.loads(output)
            event_path = Path(report["created"]["event"])

            self.assertEqual(code, 0)
            self.assertTrue(event_path.exists())
            self.assertEqual(json.loads(event_path.read_text(encoding="utf-8"))["adapter_id"], "support_reply")


if __name__ == "__main__":
    unittest.main()
