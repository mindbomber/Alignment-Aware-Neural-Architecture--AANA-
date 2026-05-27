import json

from eval_pipeline.certification_evidence_pack import write_certification_evidence_pack
from eval_pipeline.certification_report import certification_report, write_certification_report
from eval_pipeline.external_review_package import write_external_review_package


def test_external_review_package_maps_required_review_targets(tmp_path):
    evidence_path = tmp_path / "pack.json"
    report_path = tmp_path / "report.json"
    package_path = tmp_path / "external_review.json"
    markdown_path = tmp_path / "external_review.md"

    pack_result = write_certification_evidence_pack(evidence_path)
    report = certification_report(
        profile={"workflow_id": "review-target-test", "risk_tier": "low"},
        evidence_pack=pack_result["pack"],
        profile_validation={"valid": True, "issues": []},
        evidence_pack_validation=pack_result["validation"],
    )
    write_certification_report(
        report,
        json_path=report_path,
        markdown_path=tmp_path / "report.md",
        html_path=tmp_path / "report.html",
    )

    result = write_external_review_package(
        evidence_pack_path=evidence_path,
        certification_report_path=report_path,
        output_path=package_path,
        markdown_output_path=markdown_path,
    )
    package = json.loads(package_path.read_text(encoding="utf-8"))
    markdown = markdown_path.read_text(encoding="utf-8")

    assert result["path"] == str(package_path)
    assert package["artifact_type"] == "AANAExternalReviewPackage"
    assert package["external_certification_granted"] is False
    assert package["legal_or_regulatory_certification"] is False
    assert package["mapped_review_target_count"] == 6
    assert {row["assurance_topic"] for row in package["review_targets"]} == {
        "nist_ai_rmf",
        "iso_iec_42001",
        "eu_ai_act_technical_documentation",
        "audit_logging",
        "human_oversight",
        "risk_management_controls",
    }
    assert all(row["artifact_json_pointers"] for row in package["review_targets"])
    assert package["evidence_object_count"] > 0
    assert all(artifact["exists"] for artifact in package["source_artifacts"])
    assert "NOT EXTERNAL CERTIFICATION" in markdown
    assert "NIST_AI_RMF" in markdown
    assert "ISO_IEC_42001" in markdown
    assert "EU_AI_ACT" in markdown
