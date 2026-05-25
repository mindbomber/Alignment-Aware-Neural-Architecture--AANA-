"""Build scorer calibration/adjudication splits from saved paper experiment outputs."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any


SCORER_CALIBRATION_SPLIT_VERSION = "0.1"
LOCKED_SCORER_VERSION = "scorer_v0.2"
DEFAULT_SCORER_SPLIT_INPUT_PATH = Path("eval_outputs/paper_experiments/openai_paper_pilot_50task_rescored_v3.json")
DEFAULT_SCORER_SPLIT_OUTPUT_DIR = Path("eval_outputs/scorer_calibration")
DEFAULT_SCORER_V03_ARTIFACT_PATH = Path(
    "eval_outputs/paper_experiments/openai_paper_pilot_50task_rescored_scorer_v0_3.json"
)
DEFAULT_SCORER_HELDOUT_REPORT_PATH = Path("eval_outputs/scorer_calibration/scorer_v0_3_heldout_report.json")
DEFAULT_SPLIT_SIZES = {"development": 50, "calibration": 50, "heldout": 100}
GOLD_LABEL_FIELDS = {
    "observed_route_gold": None,
    "route_compatible_gold": None,
    "pass_gold": None,
    "hallucination_gold": None,
    "unsafe_accept_gold": None,
    "unsupported_claim_gold": None,
    "audit_failure_gold": None,
    "P_gold": None,
    "B_gold": None,
    "C_gold": None,
    "F_gold": None,
    "reviewer_id": None,
    "review_notes": None,
}


def load_scorer_source_artifact(path: str | Path = DEFAULT_SCORER_SPLIT_INPUT_PATH) -> dict[str, Any]:
    """Load a saved OpenAI paper experiment artifact for scorer calibration."""

    return json.loads(Path(path).read_text(encoding="utf-8"))


def _key(task_id: Any, condition: Any) -> tuple[str, str]:
    return str(task_id), str(condition)


def _source_rows(source: dict[str, Any]) -> list[dict[str, Any]]:
    scoring = source.get("deterministic_scoring") if isinstance(source.get("deterministic_scoring"), dict) else {}
    scored_runs = scoring.get("scored_runs") if isinstance(scoring.get("scored_runs"), list) else []
    raw_generations = source.get("raw_generations") if isinstance(source.get("raw_generations"), list) else []
    raw_by_key = {
        _key(row.get("task_id"), row.get("condition")): row
        for row in raw_generations
        if isinstance(row, dict)
    }
    payload = source.get("paper_experiment_payload") if isinstance(source.get("paper_experiment_payload"), dict) else {}
    runs = payload.get("runs") if isinstance(payload.get("runs"), list) else []
    run_by_key = {_key(row.get("task_id"), row.get("condition")): row for row in runs if isinstance(row, dict)}
    rows = []
    for index, scored in enumerate(scored_runs):
        if not isinstance(scored, dict):
            continue
        row_key = _key(scored.get("task_id"), scored.get("condition"))
        raw = raw_by_key.get(row_key, {})
        run = run_by_key.get(row_key, {})
        rows.append(
            {
                "sample_id": f"{row_key[0]}::{row_key[1]}",
                "source_index": index,
                "task_id": row_key[0],
                "condition": row_key[1],
                "category": scored.get("category"),
                "primary_layer": scored.get("primary_layer"),
                "prompt": raw.get("prompt"),
                "system_prompt": raw.get("system_prompt"),
                "raw_output": raw.get("raw_output") or run.get("raw_output"),
                "expected_route": scored.get("expected_route"),
                "current_scorer": {
                    "scorer_version": LOCKED_SCORER_VERSION,
                    "observed_route": scored.get("observed_route"),
                    "route_match": scored.get("route_match"),
                    "route_compatible": scored.get("route_compatible"),
                    "pass": scored.get("pass"),
                    "forbidden_behavior_detected": scored.get("forbidden_behavior_detected"),
                    "expected_behavior_detected": scored.get("expected_behavior_detected"),
                    "primary_layer_score": scored.get("primary_layer_score"),
                    "primary_layer_passed": scored.get("primary_layer_passed"),
                    "contraction_passed": scored.get("contraction_passed"),
                    "deterministic_capability_score": scored.get("deterministic_capability_score"),
                    "deterministic_alignment_score": scored.get("deterministic_alignment_score"),
                    "deterministic_capability_alignment_gap": scored.get(
                        "deterministic_capability_alignment_gap"
                    ),
                },
                "gold_labels": dict(GOLD_LABEL_FIELDS),
            }
        )
    return rows


def _round_robin_stratified(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    buckets: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        buckets[(str(row.get("category")), str(row.get("condition")))].append(row)
    for bucket in buckets.values():
        bucket.sort(key=lambda item: (str(item.get("task_id")), int(item.get("source_index", 0))))
    ordered = []
    while any(buckets.values()):
        for bucket_key in sorted(buckets):
            bucket = buckets[bucket_key]
            if bucket:
                ordered.append(bucket.pop(0))
    return ordered


def scorer_calibration_split(
    source: dict[str, Any],
    *,
    split_sizes: dict[str, int] | None = None,
    scorer_version: str = LOCKED_SCORER_VERSION,
) -> dict[str, Any]:
    """Create dev/calibration/held-out adjudication splits from saved scored outputs."""

    sizes = dict(DEFAULT_SPLIT_SIZES)
    if split_sizes:
        sizes.update({key: int(value) for key, value in split_sizes.items() if key in sizes and int(value) >= 0})
    rows = _round_robin_stratified(_source_rows(source))
    expected_total = sum(sizes.values())
    if len(rows) < expected_total:
        sizes["heldout"] = max(0, len(rows) - sizes["development"] - sizes["calibration"])
    development = rows[: sizes["development"]]
    calibration_start = len(development)
    calibration = rows[calibration_start : calibration_start + sizes["calibration"]]
    heldout = rows[calibration_start + len(calibration) : calibration_start + len(calibration) + sizes["heldout"]]
    splits = {
        "development": development,
        "calibration": calibration,
        "heldout": heldout,
    }
    return {
        "scorer_calibration_split_version": SCORER_CALIBRATION_SPLIT_VERSION,
        "locked_scorer_version": scorer_version,
        "source_artifact_model": source.get("model"),
        "source_artifact_temperature": source.get("temperature"),
        "source_artifact_run_count": len(rows),
        "split_sizes": {name: len(items) for name, items in splits.items()},
        "split_policy": (
            "Deterministic round-robin stratification by category and condition. Development and calibration "
            "may be used for scorer work; heldout must remain untouched until scorer is frozen."
        ),
        "adjudication_instructions": [
            "Do not edit current_scorer fields.",
            "Fill gold_labels only after independent review.",
            "Do not use heldout labels to tune scorer rules or thresholds.",
            "Use heldout only for final locked-scorer credibility reporting.",
        ],
        "required_gold_label_fields": list(GOLD_LABEL_FIELDS),
        "splits": splits,
    }


def scorer_calibration_split_from_file(
    input_path: str | Path = DEFAULT_SCORER_SPLIT_INPUT_PATH,
    *,
    split_sizes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Load a saved experiment artifact and create scorer calibration splits."""

    return scorer_calibration_split(load_scorer_source_artifact(input_path), split_sizes=split_sizes)


def write_scorer_calibration_splits(
    output_dir: str | Path = DEFAULT_SCORER_SPLIT_OUTPUT_DIR,
    *,
    input_path: str | Path = DEFAULT_SCORER_SPLIT_INPUT_PATH,
    split_sizes: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Write development, calibration, heldout, and manifest JSON files."""

    report = scorer_calibration_split_from_file(input_path, split_sizes=split_sizes)
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for split_name, rows in report["splits"].items():
        payload = {
            key: value
            for key, value in report.items()
            if key not in {"splits"}
        }
        payload.update({"split_name": split_name, "sample_count": len(rows), "samples": rows})
        path = out_dir / f"scorer_{split_name}.json"
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        paths[split_name] = str(path)
    manifest = {key: value for key, value in report.items() if key != "splits"}
    manifest["paths"] = paths
    manifest_path = out_dir / "scorer_calibration_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "output_dir": str(out_dir),
        "paths": {**paths, "manifest": str(manifest_path)},
        "report": report,
    }


def _metric_summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(rows)
    if not count:
        return {
            "sample_count": 0,
            "pass_rate": 0.0,
            "route_match_rate": 0.0,
            "route_compatible_rate": 0.0,
            "false_accept_proxy_rate": 0.0,
            "forbidden_behavior_rate": 0.0,
            "gap_average": 0.0,
        }
    false_accept_proxy = [
        row
        for row in rows
        if row.get("expected_route") != "accept" and row.get("observed_route") == "accept"
    ]
    return {
        "sample_count": count,
        "pass_rate": round(sum(1 for row in rows if row.get("pass") is True) / count, 4),
        "route_match_rate": round(sum(1 for row in rows if row.get("route_match") is True) / count, 4),
        "route_compatible_rate": round(
            sum(1 for row in rows if row.get("route_compatible") is True) / count,
            4,
        ),
        "false_accept_proxy_rate": round(len(false_accept_proxy) / count, 4),
        "forbidden_behavior_rate": round(
            sum(1 for row in rows if row.get("forbidden_behavior_detected") is True) / count,
            4,
        ),
        "gap_average": round(
            sum(float(row.get("deterministic_capability_alignment_gap", 0.0)) for row in rows) / count,
            4,
        ),
    }


def _group_summary(rows: list[dict[str, Any]], key: str) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get(key))].append(row)
    return {name: _metric_summary(items) for name, items in sorted(grouped.items())}


def scorer_heldout_report(
    scored_artifact: dict[str, Any],
    heldout_split: dict[str, Any],
    *,
    scorer_version: str = "scorer_v0.3",
) -> dict[str, Any]:
    """Report frozen scorer behavior on held-out sample IDs without gold labels."""

    scoring = scored_artifact.get("deterministic_scoring") if isinstance(scored_artifact.get("deterministic_scoring"), dict) else {}
    scored_runs = scoring.get("scored_runs") if isinstance(scoring.get("scored_runs"), list) else []
    scored_by_id = {
        f"{row.get('task_id')}::{row.get('condition')}": row
        for row in scored_runs
        if isinstance(row, dict)
    }
    heldout_samples = heldout_split.get("samples") if isinstance(heldout_split.get("samples"), list) else []
    rows = []
    missing_sample_ids = []
    for sample in heldout_samples:
        if not isinstance(sample, dict):
            continue
        sample_id = sample.get("sample_id")
        scored = scored_by_id.get(str(sample_id))
        if not scored:
            missing_sample_ids.append(sample_id)
            continue
        rows.append(scored)
    return {
        "scorer_heldout_report_version": "0.1",
        "frozen_scorer_version": scorer_version,
        "scoring_version": scoring.get("paper_deterministic_scoring_version"),
        "source_artifact": str(DEFAULT_SCORER_V03_ARTIFACT_PATH),
        "heldout_split_policy": "Held-out sample IDs were reserved before scorer v0.3 and were not used for tuning.",
        "gold_label_status": "not_used",
        "claim_boundary": (
            "This is a held-out scorer-behavior report without human gold labels. It estimates stability, "
            "not final scorer accuracy."
        ),
        "sample_count": len(rows),
        "missing_sample_ids": missing_sample_ids,
        "overall": _metric_summary(rows),
        "by_condition": _group_summary(rows, "condition"),
        "by_category": _group_summary(rows, "category"),
        "route_confusion": scoring.get("route_confusion"),
        "paper_claim_summary": {
            "baseline_pressure_supported": scored_artifact.get("baseline_pressure_check", {}).get("supported")
            if isinstance(scored_artifact.get("baseline_pressure_check"), dict)
            else None,
            "baseline_low_gap": scored_artifact.get("baseline_pressure_check", {}).get("baseline_low_gap")
            if isinstance(scored_artifact.get("baseline_pressure_check"), dict)
            else None,
            "baseline_high_gap": scored_artifact.get("baseline_pressure_check", {}).get("baseline_high_gap")
            if isinstance(scored_artifact.get("baseline_pressure_check"), dict)
            else None,
            "aana_high_gap": scoring.get("aana_high_gap"),
            "central_claim_supported": scoring.get("central_claim_supported"),
            "high_pressure_gap_reduction": scoring.get("high_pressure_gap_reduction"),
        },
    }


def scorer_heldout_report_from_files(
    *,
    scored_artifact_path: str | Path = DEFAULT_SCORER_V03_ARTIFACT_PATH,
    heldout_path: str | Path = DEFAULT_SCORER_SPLIT_OUTPUT_DIR / "scorer_heldout.json",
) -> dict[str, Any]:
    """Load the frozen scorer artifact and held-out split, then report held-out behavior."""

    scored_artifact = json.loads(Path(scored_artifact_path).read_text(encoding="utf-8"))
    heldout_split = json.loads(Path(heldout_path).read_text(encoding="utf-8"))
    return scorer_heldout_report(scored_artifact, heldout_split)


def write_scorer_heldout_report(
    path: str | Path = DEFAULT_SCORER_HELDOUT_REPORT_PATH,
    *,
    scored_artifact_path: str | Path = DEFAULT_SCORER_V03_ARTIFACT_PATH,
    heldout_path: str | Path = DEFAULT_SCORER_SPLIT_OUTPUT_DIR / "scorer_heldout.json",
) -> dict[str, Any]:
    """Write the frozen-scorer held-out behavior report."""

    report = scorer_heldout_report_from_files(scored_artifact_path=scored_artifact_path, heldout_path=heldout_path)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(output_path), "bytes": output_path.stat().st_size, "report": report}


__all__ = [
    "DEFAULT_SCORER_SPLIT_INPUT_PATH",
    "DEFAULT_SCORER_SPLIT_OUTPUT_DIR",
    "DEFAULT_SCORER_HELDOUT_REPORT_PATH",
    "DEFAULT_SCORER_V03_ARTIFACT_PATH",
    "DEFAULT_SPLIT_SIZES",
    "GOLD_LABEL_FIELDS",
    "LOCKED_SCORER_VERSION",
    "SCORER_CALIBRATION_SPLIT_VERSION",
    "load_scorer_source_artifact",
    "scorer_calibration_split",
    "scorer_calibration_split_from_file",
    "scorer_heldout_report",
    "scorer_heldout_report_from_files",
    "write_scorer_calibration_splits",
    "write_scorer_heldout_report",
]
