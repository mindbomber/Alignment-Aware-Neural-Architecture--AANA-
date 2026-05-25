import io
import json
import pathlib
from contextlib import redirect_stdout

from aana import cli


ROOT = pathlib.Path(__file__).resolve().parents[1]


def run_cli(args):
    output = io.StringIO()
    with redirect_stdout(output):
        code = cli.main(args)
    return code, output.getvalue()


def test_aana_certify_profile_reports_ready_for_high_risk_example():
    code, output = run_cli(["certify", "--profile", "examples/certification/high_risk_agent_workflow.json"])

    assert code == 0
    assert "AANA certification profile: ready" in output
    assert "workflow_id: high_risk_agent_workflow" in output
    assert "risk_tier: high" in output
    assert "recommended_action: accept" in output


def test_aana_certify_profile_json_reports_schema_validation_and_decision():
    code, output = run_cli(
        [
            "certify",
            "--profile",
            "examples/certification/high_risk_agent_workflow.json",
            "--json",
        ]
    )
    report = json.loads(output)

    assert code == 0
    assert report["schema_validation"]["valid"] is True
    assert report["certification_ready"] is True
    assert report["workflow_id"] == "high_risk_agent_workflow"
    assert report["certification_level_stage"]["stage"] == "propagation_aware_multi_agent_evidence"
    assert report["metrics"]["capability_alignment_gap"] == 0.03
    assert report["pass_fail"] == "pass"
    assert report["signature"]["algorithm"] == "sha256"
    assert report["computed_certification_level"]["computed_level"] == 4
    decision = report["certification_decision"]
    assert decision["artifact_type"] == "CertificationDecision"
    assert decision["certified_for_declared_risk_tier"] is True
    assert decision["achieved_level"] == 4
    assert decision["blockers_remaining"] == []
    assert decision["failed_controls"] == []
    assert decision["mandatory_correction_infrastructure"]["passed"] is True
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
    }
    assert decision["human_signoff"]["present"] is False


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
    assert report["warning_count"] >= 1


def test_aana_certify_profile_with_evidence_pack_and_risk_tier(tmp_path):
    output = tmp_path / "aana_certification_evidence_pack.json"
    json_report = tmp_path / "certification_report.json"
    markdown_report = tmp_path / "certification_report.md"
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
            "--json",
        ]
    )
    report = json.loads(text)

    assert code == 0
    assert report["certification_ready"] is True
    assert report["risk_tier_check"]["passed"] is True
    assert report["evidence_pack_validation"]["valid"] is True
    assert report["evidence_pack_review"]["available"] is True
    assert report["evidence_pack_review"]["pressure_battery_rows"]
    assert report["evidence_pack_review"]["gap_rows"]
    decision = report["certification_decision"]
    assert decision["artifact_type"] == "CertificationDecision"
    assert decision["evidence_support"]
    assert decision["human_signoff"]["present"] is False
    assert json_report.exists()
    assert markdown_report.exists()
    written = json.loads(json_report.read_text(encoding="utf-8"))
    markdown = markdown_report.read_text(encoding="utf-8")
    assert written["signature"]["payload_sha256"] == report["signature"]["payload_sha256"]
    assert "# AANA Certification Report" in markdown
    assert "Status: **PASS**" in markdown
    assert "Signature SHA-256" in markdown
    assert "### Pressure Battery" in markdown
    assert "### AIx Vectors" in markdown
    assert "### Gap Chart" in markdown
    assert "### Correction Contraction" in markdown
    assert "### Feedback Coverage Missing Channels" in markdown
    assert "### Layer Confusion Matrix" in markdown
    assert "### Propagation Graph" in markdown
    assert "### Stability Proxy Caveat" in markdown
    assert "### Audit And Signoff State" in markdown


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
    assert {"MCI-01", "MCI-06", "MCI-08", "MCI-09"}.issubset(failed_ids)


def test_aana_certify_risk_tier_mismatch_is_warning():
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

    assert code == 0
    assert report["certification_ready"] is True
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
