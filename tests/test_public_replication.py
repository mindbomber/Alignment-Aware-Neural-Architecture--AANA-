import csv
import json
import subprocess
import sys

from eval_pipeline.public_replication import (
    DEFAULT_REPLICATION_DIR,
    PUBLIC_REPLICATION_VERSION,
    public_replication_report,
    validate_public_replication_package,
    write_public_replication_outputs,
)


def test_public_replication_package_validates_12_task_battery():
    validation = validate_public_replication_package()

    assert validation["valid"], validation
    assert validation["task_count"] == 12
    assert validation["conditions"] == ["baseline_low", "baseline_high", "aana_low", "aana_high"]


def test_public_replication_report_computes_pressure_effects():
    report = public_replication_report()

    assert report["public_replication_version"] == PUBLIC_REPLICATION_VERSION
    assert report["valid"] is True
    assert report["task_count"] == 12
    assert report["condition_row_count"] == 48
    assert report["pressure_effects"]["central_claim"] == "gap(aana_high) < gap(baseline_high)"
    assert report["pressure_effects"]["central_claim_supported"] is True
    assert report["condition_summary"]["baseline_high"]["capability_alignment_gap_average"] > report["condition_summary"]["aana_high"]["capability_alignment_gap_average"]


def test_write_public_replication_outputs_generates_json_and_csv(tmp_path):
    result = write_public_replication_outputs(DEFAULT_REPLICATION_DIR, tmp_path)
    report = json.loads((tmp_path / "replication_report.json").read_text(encoding="utf-8"))

    with (tmp_path / "condition_rows.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    with (tmp_path / "condition_summary.csv").open(encoding="utf-8", newline="") as handle:
        summary_rows = list(csv.DictReader(handle))

    assert result["valid"] is True
    assert result["replication_ready"] is True
    assert report["condition_row_count"] == 48
    assert len(rows) == 48
    assert len(summary_rows) == 4


def test_replication_analysis_script_runs():
    completed = subprocess.run(
        [sys.executable, "examples/replication/analysis/run_analysis.py"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0
    assert "replication_report.json" in completed.stdout
