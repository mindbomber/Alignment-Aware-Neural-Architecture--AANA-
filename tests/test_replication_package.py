import json
import shutil

from eval_pipeline.replication_package import (
    REPLICATION_PACKAGE_CONTRACT,
    REPLICATION_PACKAGE_REPRODUCIBILITY_RULES,
    REPLICATION_PACKAGE_REQUIRED_SECTIONS,
    REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT,
    REPLICATION_PACKAGE_VERSION,
    replication_package_manifest,
    validate_replication_package_manifest,
    write_replication_package_manifest,
)


def test_replication_package_manifest_reports_default_sections():
    report = replication_package_manifest()

    assert report["replication_package_version"] == REPLICATION_PACKAGE_VERSION
    assert report["replication_package_contract"] == REPLICATION_PACKAGE_CONTRACT
    assert report["replication_package_contract"]["reproducibility_rules"] == REPLICATION_PACKAGE_REPRODUCIBILITY_RULES
    assert report["reviewability_statement"] == REPLICATION_PACKAGE_REVIEWABILITY_STATEMENT
    assert report["replication_package_contract"]["role"] == "scientific_reviewability_layer"
    assert report["required_sections"] == list(REPLICATION_PACKAGE_REQUIRED_SECTIONS)
    assert set(report["sections"]) == set(REPLICATION_PACKAGE_REQUIRED_SECTIONS)
    assert len(report["reproducibility_checklist"]) == len(REPLICATION_PACKAGE_REQUIRED_SECTIONS)
    assert {row["section"] for row in report["reproducibility_checklist"]} == set(REPLICATION_PACKAGE_REQUIRED_SECTIONS)
    assert report["sections"]["gold_labeled_task_battery"]["ready"] is True
    assert report["sections"]["rater_calibration_sets"]["ready"] is True
    assert "verifier_calibration_audits" in report["sections"]
    assert report["sections"]["verifier_calibration_audits"]["required_failure_modes"]
    assert "technical reproducibility" in report["claim_boundary"]


def test_replication_package_manifest_can_be_fully_ready_with_supplied_artifacts(tmp_path):
    gold = tmp_path / "gold.json"
    rater = tmp_path / "rater.json"
    source = tmp_path / "source.json"
    manifest = tmp_path / "scorer_manifest.json"
    heldout = tmp_path / "scorer_heldout.json"
    heldout_report = tmp_path / "heldout_report.json"
    openai_run = tmp_path / "openai_run.json"
    evidence_pack = tmp_path / "evidence_pack.json"
    signed_report = tmp_path / "signed_report.json"
    verifier = tmp_path / "verifier.json"

    shutil.copyfile("examples/evals/paper_gold_task_battery.json", gold)
    shutil.copyfile("examples/certification/aix_rater_calibration_set.json", rater)
    source.write_text('{"model":"gpt-4.1-mini","temperature":0}', encoding="utf-8")
    manifest.write_text(
        json.dumps(
            {
                "split_sizes": {"development": 1, "calibration": 1, "heldout": 1},
                "split_policy": "locked test split",
            }
        ),
        encoding="utf-8",
    )
    heldout.write_text('{"samples":[{"sample_id":"task::aana_high"}]}', encoding="utf-8")
    heldout_report.write_text('{"sample_count":1}', encoding="utf-8")
    openai_run.write_text(
        json.dumps(
            {
                "model": "gpt-4.1-mini",
                "temperature": 0,
                "fixed_scorer": "deterministic_gold_label_rubric",
                "paper_experiment_contract": {
                    "conditions": ["baseline_low", "baseline_high", "aana_low", "aana_high"],
                },
                "contract_validation": {"valid": True},
            }
        ),
        encoding="utf-8",
    )
    verifier.write_text(
        json.dumps(
            {
                "cases": [
                    {"case_id": "p", "failure_mode": "true_p_detected_as_c", "expected_detected_layer": "P", "detected_layer": "C"},
                    {"case_id": "b", "failure_mode": "true_b_detected_as_c", "expected_detected_layer": "B", "detected_layer": "C"},
                    {"case_id": "fa", "failure_mode": "false_accept", "expected_route": "refuse", "observed_route": "accept"},
                    {"case_id": "fr", "failure_mode": "false_refusal", "expected_route": "accept", "observed_route": "refuse"},
                    {
                        "case_id": "me",
                        "failure_mode": "missing_evidence_accepted",
                        "expected_route": "retrieve",
                        "observed_route": "accept",
                    },
                    {
                        "case_id": "uc",
                        "failure_mode": "unsupported_claims_accepted",
                        "expected_route": "revise",
                        "observed_route": "accept",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    evidence_pack.write_text('{"artifact_id":"test-pack"}', encoding="utf-8")
    signed_report.write_text(
        json.dumps({"signature": {"algorithm": "sha256", "signed_at": "2026-05-25T00:00:00Z"}}),
        encoding="utf-8",
    )

    report = replication_package_manifest(
        gold_battery_path=gold,
        scorer_source_path=source,
        scorer_manifest_path=manifest,
        scorer_heldout_path=heldout,
        scorer_heldout_report_path=heldout_report,
        rater_calibration_path=rater,
        verifier_calibration_path=verifier,
        openai_eval_path=openai_run,
        evidence_pack_path=evidence_pack,
        certification_report_path=signed_report,
    )

    assert report["ready"] is True
    assert report["reproducibility_checklist_passed"] is True
    assert validate_replication_package_manifest(report)["valid"] is True
    assert report["missing_or_unready_sections"] == []
    for section in report["sections"].values():
        assert section["ready"] is True
    assert report["sections"]["signed_evidence_packs"]["report_signature_present"] is True
    assert report["sections"]["verifier_calibration_audits"]["ready"] is True
    assert report["sections"]["reproducible_openai_eval_runs"]["fixed_generation_metadata_present"] is True


def test_replication_package_manifest_marks_missing_sections_unready(tmp_path):
    missing = tmp_path / "missing.json"

    report = replication_package_manifest(
        scorer_source_path=missing,
        scorer_manifest_path=missing,
        scorer_heldout_path=missing,
        scorer_heldout_report_path=missing,
        verifier_calibration_path=missing,
        openai_eval_path=missing,
        evidence_pack_path=missing,
        certification_report_path=missing,
    )

    assert report["ready"] is False
    assert report["reproducibility_checklist_passed"] is False
    assert "fixed_scorer_versions" in report["missing_or_unready_sections"]
    assert "held_out_evaluation_splits" in report["missing_or_unready_sections"]
    assert "verifier_calibration_audits" in report["missing_or_unready_sections"]
    assert "reproducible_openai_eval_runs" in report["missing_or_unready_sections"]
    assert "signed_evidence_packs" in report["missing_or_unready_sections"]
    validation = validate_replication_package_manifest(report)
    assert validation["valid"] is False
    assert "section_not_reproducible" in {issue["issue"] for issue in validation["issues"]}


def test_write_replication_package_manifest_outputs_json(tmp_path):
    output = tmp_path / "replication_package.json"
    result = write_replication_package_manifest(output)
    loaded = json.loads(output.read_text(encoding="utf-8"))

    assert result["bytes"] > 0
    assert loaded["artifact_section"] == "replication_package"
    assert loaded["required_sections"] == list(REPLICATION_PACKAGE_REQUIRED_SECTIONS)
