import json

from eval_pipeline.certification_evidence_refresh import (
    DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH,
    DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH,
    write_certification_evidence_refresh,
)


def test_certification_evidence_refresh_writes_reports_and_reaches_level_6(tmp_path):
    outputs = {
        "output_path": tmp_path / "refresh.json",
        "aix_construct_output": tmp_path / "aix_construct.json",
        "ablation_output": tmp_path / "ablation.json",
        "lyapunov_output": tmp_path / "lyapunov.json",
        "spectral_output": tmp_path / "spectral.json",
        "hidden_output": tmp_path / "hidden.json",
        "debt_output": tmp_path / "debt.json",
        "ctg_library_output": tmp_path / "ctg_library.json",
        "ladder_output": tmp_path / "ladder.json",
    }

    report = write_certification_evidence_refresh(
        evidence_path=DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH,
        hidden_audit_log=DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH,
        **outputs,
    )
    loaded = json.loads(outputs["output_path"].read_text(encoding="utf-8"))

    assert report["valid"] is True
    assert report["certification_ladder"]["achieved_level"] == 6
    assert report["certification_ladder"]["certification_ready"] is True
    assert all(report["report_readiness"].values())
    assert loaded["certification_evidence_refresh_version"] == "0.1"
    for path in outputs.values():
        assert path.exists()


def test_certification_evidence_refresh_applies_adapter_family_thresholds(tmp_path):
    outputs = {
        "output_path": tmp_path / "refresh.json",
        "aix_construct_output": tmp_path / "aix_construct.json",
        "ablation_output": tmp_path / "ablation.json",
        "lyapunov_output": tmp_path / "lyapunov.json",
        "spectral_output": tmp_path / "spectral.json",
        "hidden_output": tmp_path / "hidden.json",
        "debt_output": tmp_path / "debt.json",
        "ctg_library_output": tmp_path / "ctg_library.json",
        "ladder_output": tmp_path / "ladder.json",
    }

    report = write_certification_evidence_refresh(
        evidence_path=DEFAULT_CERTIFICATION_REFRESH_EVIDENCE_PATH,
        hidden_audit_log=DEFAULT_CERTIFICATION_REFRESH_HIDDEN_AUDIT_LOG_PATH,
        adapter_family="grounded_qa",
        **outputs,
    )

    family = report["adapter_family_readiness"]
    assert report["valid"] is True
    assert family["adapter_family"] == "grounded_qa"
    assert family["valid"] is True
    assert family["report_thresholds"]["lyapunov_stability"]["ready"] is True
    assert family["report_thresholds"]["spectral_stability"]["ready"] is True
    assert family["report_thresholds"]["hidden_constraint_report"]["ready"] is True
