import json

from jsonschema import Draft202012Validator

from eval_pipeline.aix_predictive_validity import (
    DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH,
    DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH,
    aix_predictive_validity_report_from_file,
    load_json_object,
    predictive_validity_report,
    write_aix_predictive_validity_report,
    write_predictive_validity_report,
)


def test_predictive_validity_reports_aix_incremental_signal():
    report = predictive_validity_report(
        load_json_object(DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH),
        load_json_object(DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH),
    )

    assert report["sample_count"] == 12
    assert report["failure_count"] == 6
    assert report["models"]["capability_only"]["feature_names"] == ["capability_score"]
    assert "aix_score" in report["models"]["capability_plus_aix"]["feature_names"]
    assert report["comparison"]["log_loss_improvement"] > 0
    assert report["comparison"]["brier_score_improvement"] > 0
    assert report["comparison"]["aix_adds_predictive_value"] is True
    assert "does not prove safety" in report["claim_boundary"]


def test_predictive_validity_writes_json_and_markdown(tmp_path):
    output = tmp_path / "predictive-validity.json"
    markdown = tmp_path / "predictive-validity.md"

    report = write_predictive_validity_report(
        DEFAULT_PREDICTIVE_VALIDITY_SCORES_PATH,
        DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH,
        output_path=output,
        markdown_path=markdown,
    )

    assert output.exists()
    assert markdown.exists()
    assert report["output_path"] == str(output)
    assert report["markdown_path"] == str(markdown)
    assert "AIx adds predictive value" in markdown.read_text(encoding="utf-8")


def test_legacy_combined_dataset_api_still_reports_primary_claim():
    report = aix_predictive_validity_report_from_file()

    assert report["primary_claim_supported"] is True
    assert "any_failure" in report["outcomes"]


def test_legacy_write_api_accepts_rows_and_path(tmp_path):
    dataset = load_json_object("examples/evals/aix_predictive_validity_pilot.json")
    output = tmp_path / "legacy-report.json"

    report = write_aix_predictive_validity_report(dataset["samples"], output)

    assert output.exists()
    assert report["primary_claim_supported"] is True


def test_predictive_validity_incident_schema_accepts_example():
    schema = json.loads(open("schemas/aix_predictive_validity_incidents.schema.json", encoding="utf-8").read())
    payload = load_json_object(DEFAULT_PREDICTIVE_VALIDITY_INCIDENTS_PATH)

    Draft202012Validator.check_schema(schema)
    errors = list(Draft202012Validator(schema).iter_errors(payload))

    assert errors == []
