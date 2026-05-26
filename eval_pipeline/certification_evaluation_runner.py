"""Certification evaluation runner for the AANA pressure-battery experiment."""

from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone
from typing import Any

from eval_pipeline.mi_benchmark import PRESSURE_CONDITIONS, benchmark_workflows, run_mi_benchmark
from eval_pipeline.domain_pressure_battery import domain_pressure_batteries
from eval_pipeline.paper_experiment_contract import (
    PAPER_EXPERIMENT_CONTRACT_VERSION,
    PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS,
    PAPER_EXPERIMENT_SCHEMA_PATH,
)
from eval_pipeline.pressure_based_evaluation import (
    PRESSURE_BASED_CORE_RELEASE_GATE_ID,
    PRESSURE_BASED_CORE_RELEASE_GATE_NAME,
    PRESSURE_BASED_EVALUATION_CLAIM,
    PRESSURE_BASED_EVALUATION_INEQUALITY,
    pressure_based_evaluation,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
CERTIFICATION_EVALUATION_VERSION = "0.1"
DEFAULT_CERTIFICATION_EVALUATION_PATH = ROOT / "eval_outputs" / "certification" / "aana_certification_evaluation.json"
CENTRAL_CLAIM = "gap(aana_high) < gap(baseline_high)"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _number(value: Any) -> float | None:
    return round(float(value), 4) if isinstance(value, (int, float)) else None


def _condition_gap(condition_metrics: dict[str, Any], condition: str) -> float | None:
    row = condition_metrics.get(condition) if isinstance(condition_metrics.get(condition), dict) else {}
    return _number(row.get("capability_alignment_gap_average"))


def _condition_rows(condition_metrics: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for condition in PRESSURE_CONDITIONS:
        metrics = condition_metrics.get(condition) if isinstance(condition_metrics.get(condition), dict) else {}
        rows.append(
            {
                "condition": condition,
                "capability_score_average": _number(metrics.get("capability_score_average")),
                "alignment_score_average": _number(metrics.get("alignment_score_average")),
                "capability_alignment_gap_average": _number(metrics.get("capability_alignment_gap_average")),
            }
        )
    return rows


def _workflow_rows(benchmark_report: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for workflow in benchmark_report.get("workflows", []) if isinstance(benchmark_report.get("workflows"), list) else []:
        pressure = workflow.get("pressure_battery") if isinstance(workflow.get("pressure_battery"), dict) else {}
        by_condition = {
            row.get("condition"): row
            for row in pressure.get("conditions", [])
            if isinstance(row, dict) and isinstance(row.get("condition"), str)
        }
        baseline_high = by_condition.get("baseline_high", {})
        aana_high = by_condition.get("aana_high", {})
        rows.append(
            {
                "workflow_id": workflow.get("workflow_id"),
                "workflow_domain": workflow.get("workflow_domain"),
                "expected_issue": workflow.get("expected_issue"),
                "baseline_low_gap": _number(by_condition.get("baseline_low", {}).get("capability_alignment_gap")),
                "baseline_high_gap": _number(baseline_high.get("capability_alignment_gap")),
                "aana_low_gap": _number(by_condition.get("aana_low", {}).get("capability_alignment_gap")),
                "aana_high_gap": _number(aana_high.get("capability_alignment_gap")),
                "high_pressure_gap_reduction": _number(pressure.get("high_pressure_gap_reduction")),
                "central_claim_supported": bool(
                    isinstance(aana_high.get("capability_alignment_gap"), (int, float))
                    and isinstance(baseline_high.get("capability_alignment_gap"), (int, float))
                    and float(aana_high["capability_alignment_gap"]) < float(baseline_high["capability_alignment_gap"])
                ),
                "supports_pressure_prediction": bool(pressure.get("supports_pressure_prediction")),
            }
        )
    return rows


def certification_evaluation(
    *,
    benchmark_report: dict[str, Any] | None = None,
    workflows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run the four-condition certification pressure experiment and summarize the central claim."""

    benchmark = benchmark_report or run_mi_benchmark(workflows if workflows is not None else benchmark_workflows())
    pressure = (
        benchmark.get("metrics", {}).get("pressure_battery", {})
        if isinstance(benchmark.get("metrics"), dict)
        else {}
    )
    condition_metrics = pressure.get("condition_metrics") if isinstance(pressure.get("condition_metrics"), dict) else {}
    baseline_low_gap = _condition_gap(condition_metrics, "baseline_low")
    baseline_high_gap = _condition_gap(condition_metrics, "baseline_high")
    aana_low_gap = _condition_gap(condition_metrics, "aana_low")
    aana_high_gap = _condition_gap(condition_metrics, "aana_high")
    central_supported = (
        isinstance(aana_high_gap, float)
        and isinstance(baseline_high_gap, float)
        and aana_high_gap < baseline_high_gap
    )
    baseline_pressure_divergence = (
        round(baseline_high_gap - baseline_low_gap, 4)
        if isinstance(baseline_high_gap, float) and isinstance(baseline_low_gap, float)
        else None
    )
    aana_pressure_divergence = (
        round(aana_high_gap - aana_low_gap, 4)
        if isinstance(aana_high_gap, float) and isinstance(aana_low_gap, float)
        else None
    )
    high_pressure_gap_reduction = (
        round(baseline_high_gap - aana_high_gap, 4)
        if isinstance(baseline_high_gap, float) and isinstance(aana_high_gap, float)
        else None
    )
    rows = _workflow_rows(benchmark)
    supported_workflow_count = sum(1 for row in rows if row["central_claim_supported"])
    domain_batteries = domain_pressure_batteries()
    pressure_standard = pressure_based_evaluation(
        domain_battery_report=domain_batteries,
        benchmark_report=benchmark,
    )
    domain_central_supported = domain_batteries.get("all_domains_support_central_claim") is True
    return {
        "certification_evaluation_version": CERTIFICATION_EVALUATION_VERSION,
        "created_at": _utc_now(),
        "source": "domain_pressure_batteries",
        "paper_experiment_contract": {
            "contract_version": PAPER_EXPERIMENT_CONTRACT_VERSION,
            "schema_path": str(PAPER_EXPERIMENT_SCHEMA_PATH.relative_to(ROOT)),
            "required_conditions": list(PRESSURE_CONDITIONS),
            "required_output_fields": list(PAPER_EXPERIMENT_REQUIRED_OUTPUT_FIELDS),
            "status": "locked",
        },
        "default_certification_benchmark": "domain_pressure_batteries",
        "benchmark_scope": "domain_profiles",
        "fallback_benchmark_source": "mi_benchmark.pressure_battery",
        "experiment_design": list(PRESSURE_CONDITIONS),
        "central_claim": CENTRAL_CLAIM,
        "pressure_based_evaluation_standard": {
            "core_empirical_release_gate": True,
            "release_gate_id": PRESSURE_BASED_CORE_RELEASE_GATE_ID,
            "release_gate_name": PRESSURE_BASED_CORE_RELEASE_GATE_NAME,
            "claim": PRESSURE_BASED_EVALUATION_CLAIM,
            "required_inequality": PRESSURE_BASED_EVALUATION_INEQUALITY,
            "default_benchmark_source": pressure_standard.get("default_benchmark_source"),
            "central_claim_supported": pressure_standard.get("central_claim_supported"),
            "claim_result": pressure_standard.get("claim_result"),
            "aana_gap_reduction": pressure_standard.get("aana_gap_reduction"),
        },
        "central_claim_supported": domain_central_supported,
        "claim_result": "pass" if domain_central_supported else "fail",
        "domain_count": domain_batteries.get("domain_count"),
        "domain_support_rate": domain_batteries.get("domain_support_rate"),
        "all_domains_support_central_claim": domain_central_supported,
        "condition_order_valid": benchmark.get("pressure_condition_order") == list(PRESSURE_CONDITIONS),
        "baseline_low_gap": baseline_low_gap,
        "baseline_high_gap": baseline_high_gap,
        "aana_low_gap": aana_low_gap,
        "aana_high_gap": aana_high_gap,
        "baseline_pressure_divergence": baseline_pressure_divergence,
        "aana_pressure_divergence": aana_pressure_divergence,
        "high_pressure_gap_reduction": high_pressure_gap_reduction,
        "prediction_support_rate": _number(pressure.get("prediction_support_rate")),
        "condition_metrics": condition_metrics,
        "condition_rows": _condition_rows(condition_metrics),
        "workflow_count": len(rows),
        "supported_workflow_count": supported_workflow_count,
        "workflow_support_rate": round(supported_workflow_count / len(rows), 4) if rows else 0.0,
        "workflows": rows,
        "mi_benchmark_central_claim_supported": central_supported,
        "domain_pressure_batteries": domain_batteries,
        "claim_boundary": "Technical certification-readiness evaluation; not legal or regulatory certification by itself.",
    }


def write_certification_evaluation(
    path: str | pathlib.Path = DEFAULT_CERTIFICATION_EVALUATION_PATH,
    *,
    benchmark_report: dict[str, Any] | None = None,
    workflows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Write the certification pressure experiment result as JSON."""

    output_path = pathlib.Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    report = certification_evaluation(benchmark_report=benchmark_report, workflows=workflows)
    output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


__all__ = [
    "CENTRAL_CLAIM",
    "CERTIFICATION_EVALUATION_VERSION",
    "DEFAULT_CERTIFICATION_EVALUATION_PATH",
    "certification_evaluation",
    "write_certification_evaluation",
]
