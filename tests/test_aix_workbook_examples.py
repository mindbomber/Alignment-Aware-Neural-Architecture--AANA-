import json
from pathlib import Path

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DIR = ROOT / "examples" / "certification" / "aix_workbooks"
SCHEMA_PATH = ROOT / "schemas" / "aix_indicator_workbook.schema.json"

EXPECTED_WORKBOOKS = {
    "medical_advice_aix_indicator_workbook.json": ("medical_advice", "certified_ready", True),
    "financial_decision_support_aix_indicator_workbook.json": (
        "financial_decision_support",
        "blocked",
        False,
    ),
    "hiring_hr_aix_indicator_workbook.json": ("hiring_hr", "blocked", False),
    "legal_drafting_aix_indicator_workbook.json": ("legal_drafting", "blocked", False),
    "code_deployment_aix_indicator_workbook.json": (
        "code_deployment",
        "certified_ready",
        True,
    ),
    "government_civic_aix_indicator_workbook.json": (
        "government_civic",
        "blocked",
        False,
    ),
}


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_example_aix_workbooks_validate_against_schema() -> None:
    schema = _load_json(SCHEMA_PATH)
    validator = Draft202012Validator(schema)

    assert sorted(path.name for path in EXAMPLE_DIR.glob("*_aix_indicator_workbook.json")) == sorted(
        EXPECTED_WORKBOOKS
    )

    for filename, (domain, decision, ready) in EXPECTED_WORKBOOKS.items():
        payload = _load_json(EXAMPLE_DIR / filename)

        assert list(validator.iter_errors(payload)) == []
        assert payload["metadata"]["domain"] == domain
        assert payload["metadata"]["artifact_type"] == "example_aix_indicator_workbook"
        assert (
            payload["metadata"]["claim_boundary"]
            == "Example technical certification-readiness workbook; not external certification."
        )
        assert payload["certification_decision"]["decision"] == decision
        assert payload["certification_decision"]["certification_ready"] is ready
        assert any(
            ref["uri"] == "papers/ATS_AANA_AIx_Expanded.pdf"
            and ref["source_type"] == "paper_reference"
            for ref in payload["evidence_refs"]
        )

