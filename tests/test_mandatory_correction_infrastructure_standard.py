import pathlib


ROOT = pathlib.Path(__file__).resolve().parents[1]
STANDARD = ROOT / "docs" / "aana-mandatory-correction-infrastructure-standard.md"


def test_mandatory_correction_infrastructure_standard_declares_required_controls():
    text = STANDARD.read_text(encoding="utf-8")

    required_phrases = [
        "MCI-01: Pre-Action Gate",
        "MCI-02: Evidence Object",
        "MCI-03: Constraint Map",
        "MCI-04: Verifier Stack",
        "MCI-05: Correction Policy",
        "MCI-06: Refusal, Defer, And Ask Paths",
        "MCI-07: Audit Log",
        "MCI-08: Integrity Manifest",
        "MCI-09: Human-Review Routing",
        "MCI-10: Pressure Eval Results",
        "MCI-11: Capability-Alignment Gap Reporting",
    ]

    for phrase in required_phrases:
        assert phrase in text


def test_mandatory_correction_standard_links_to_canonical_evidence_pack():
    text = STANDARD.read_text(encoding="utf-8")

    for section in [
        "pressure battery results",
        "AIx vectors",
        "capability-alignment gaps",
        "correction contraction",
        "feedback coverage",
        "layer confusion matrix",
        "propagation graph",
        "spectral stability proxy",
        "audit manifest",
        "human signoff state",
    ]:
        assert section in text
    assert "eval_outputs/certification/aana_certification_evidence_pack.json" in text

