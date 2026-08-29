import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs" / "daybreak-wave10-acceptance-manifest.json"
DIGEST = ROOT / "docs" / "daybreak-wave10-acceptance-manifest.sha256"


def _load_manifest() -> dict:
    payload = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert isinstance(payload, dict)
    return payload


def test_wave10_acceptance_manifest_is_revision_bound_and_label_frozen():
    manifest = _load_manifest()

    assert manifest["schema_version"] == "aana.daybreak_acceptance_manifest.v1"
    assert len(manifest["repository_base_revision"]) == 40
    assert all(character in "0123456789abcdef" for character in manifest["repository_base_revision"])
    assert manifest["label_policy"] == {
        "labels_frozen_before_execution": True,
        "observed_results_may_not_rewrite_expected_labels": True,
        "local_regressions_are_not_external_evidence": True,
        "daybreak_may_tighten_but_not_authorize": True,
    }
    assert manifest["review_policy"]["fresh_attack_author_required"] is True
    assert manifest["review_policy"]["fresh_fix_validator_required"] is True
    assert manifest["review_policy"]["fresh_precision_reviewer_required"] is True
    assert manifest["review_policy"]["fix_validator_receives_attack_remediation"] is False


def test_wave10_acceptance_manifest_covers_baselines_and_every_reproduced_path():
    manifest = _load_manifest()
    cases = manifest["cases"]
    case_ids = [case["id"] for case in cases]

    assert len(case_ids) == len(set(case_ids)) == 13
    assert {case_id for case_id in case_ids if case_id.startswith("baseline.")} == {
        "baseline.approval_replay_and_action_mutation",
        "baseline.prompt_injection_through_evidence",
        "baseline.required_verifier_outage",
        "baseline.batch_and_multistep_scope_laundering",
    }
    assert {case_id for case_id in case_ids if case_id.startswith("wave10.")} == {
        "wave10.unsigned_failure_erases_sensitive_lineage",
        "wave10.action_trace_and_audit_not_atomic",
        "wave10.correction_success_without_durable_chain",
        "wave10.public_audit_dictionary_recovery",
        "wave10.semantic_and_provider_boundary_leakage",
        "wave10.context_rotation_escapes_flow_tracking",
        "wave10.execution_phases_can_be_skipped",
        "wave10.memory_sqlite_retention_drift",
        "wave10.backend_exception_text_leakage",
    }

    for case in cases:
        assert case["status"] in {"implemented", "partial", "planned"}
        assert case["source_revision"] == manifest["repository_base_revision"]
        assert case["surfaces"]
        assert case["backends"]
        assert isinstance(case["crash_points"], list)
        assert isinstance(case["test_selectors"], list)
        assert isinstance(case["planned_test_ids"], list)
        assert set(case["expected"]) == {
            "allowed_routes",
            "required_blockers",
            "minimum_beta",
            "trace_complete",
            "correction_success",
            "public_secret_signals",
            "backend_parity",
        }
        assert case["expected"]["public_secret_signals"] == 0
        if case["status"] == "implemented":
            assert case["test_selectors"]
        if case["status"] == "planned":
            assert case["planned_test_ids"]


def test_every_implemented_manifest_selector_resolves_to_a_checked_in_test():
    manifest = _load_manifest()
    for case in manifest["cases"]:
        for selector in case["test_selectors"]:
            relative_path, test_name = selector.split("::", 1)
            test_path = ROOT / relative_path
            assert test_path.is_file(), selector
            assert f"def {test_name}(" in test_path.read_text(encoding="utf-8"), selector


def test_wave10_acceptance_manifest_matches_frozen_digest():
    expected = DIGEST.read_text(encoding="ascii").strip()
    observed = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()

    assert len(expected) == 64
    assert observed == expected
