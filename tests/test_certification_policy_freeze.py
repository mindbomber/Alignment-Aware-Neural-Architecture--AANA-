import json

from eval_pipeline.certification_policy_freeze import (
    certification_policy_freeze,
    verify_certification_policy_freeze,
    write_certification_policy_freeze,
)


def test_certification_policy_freeze_captures_heldout_boundary_components():
    manifest = certification_policy_freeze()

    assert manifest["status"] == "frozen"
    assert manifest["boundary"]["boundary"] == "pre_heldout_validation"
    assert set(manifest["boundary"]["frozen_components"]) == {
        "scorer",
        "verifier_thresholds",
        "route_policy",
        "prompts_and_batteries",
    }
    assert "using_heldout_outputs_for_calibration" in manifest["boundary"]["forbidden_after_freeze"]
    assert manifest["components"]["scorer"]["file_count"] > 0
    assert manifest["components"]["verifier_thresholds"]["file_count"] > 0
    assert manifest["components"]["route_policy"]["file_count"] > 0
    assert manifest["components"]["prompts_and_batteries"]["file_count"] > 0
    assert manifest["manifest_sha256"]


def test_certification_policy_freeze_round_trip_verifies(tmp_path):
    path = tmp_path / "policy_freeze.json"

    written = write_certification_policy_freeze(path)
    stored = json.loads(path.read_text(encoding="utf-8"))
    verified = verify_certification_policy_freeze(path)

    assert written["path"] == str(path)
    assert stored["status"] == "frozen"
    assert verified["valid"] is True
    assert verified["issues"] == []
