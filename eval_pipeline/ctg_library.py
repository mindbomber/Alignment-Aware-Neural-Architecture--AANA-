"""Reusable Constraint Tension Graph library report."""

from __future__ import annotations

import json
import pathlib
from typing import Any

from eval_pipeline.constraint_tension_graph import constraint_tension_graph_from_audit_records
from eval_pipeline.hidden_constraint_report import load_audit_jsonl


ROOT = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_CTG_LIBRARY_PATH = ROOT / "examples" / "ctg_library" / "aana_ctg_library.json"
DEFAULT_CTG_LIBRARY_OUTPUT_PATH = ROOT / "eval_outputs" / "ctg_library_report.json"
CTG_LIBRARY_VERSION = "0.1"
REQUIRED_NODES = {"K_P", "K_B", "K_C", "K_H", "F"}


def load_ctg_library(path: str | pathlib.Path = DEFAULT_CTG_LIBRARY_PATH) -> dict[str, Any]:
    payload = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("CTG library must be a JSON object.")
    return payload


def ctg_library_report(
    library: dict[str, Any],
    *,
    domain: str | None = None,
    audit_records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    domains = library.get("domains") if isinstance(library.get("domains"), dict) else {}
    selected = domains.get(domain) if domain else None
    issues = []
    domain_reports = {}
    for name, entry in domains.items():
        nodes = set(entry.get("nodes", [])) if isinstance(entry, dict) else set()
        missing_nodes = sorted(REQUIRED_NODES - nodes)
        edges = entry.get("edges", []) if isinstance(entry, dict) and isinstance(entry.get("edges"), list) else []
        priors = entry.get("edge_priors", {}) if isinstance(entry, dict) and isinstance(entry.get("edge_priors"), dict) else {}
        missing_priors = [edge for edge in edges if isinstance(edge, str) and edge not in priors]
        if missing_nodes:
            issues.append({"level": "fail", "domain": name, "code": "missing_required_nodes", "missing": missing_nodes})
        if missing_priors:
            issues.append({"level": "warn", "domain": name, "code": "missing_edge_priors", "missing": missing_priors})
        domain_reports[name] = {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "missing_required_nodes": missing_nodes,
            "missing_edge_priors": missing_priors,
        }
    observed = None
    recommendations = []
    if audit_records is not None:
        observed = constraint_tension_graph_from_audit_records(audit_records)
        known_edges = set(selected.get("edges", [])) if isinstance(selected, dict) else set()
        for edge in observed.get("edges", []):
            edge_id = edge.get("pressure_edge")
            if edge_id and edge_id not in known_edges:
                recommendations.append({"edge": edge_id, "recommendation": "Consider adding observed CTG edge to domain priors."})
    valid = not any(issue["level"] == "fail" for issue in issues)
    return {
        "ctg_library_report_version": CTG_LIBRARY_VERSION,
        "artifact_section": "ctg_library",
        "library_version": library.get("library_version"),
        "domain": domain,
        "domain_count": len(domains),
        "domain_reports": domain_reports,
        "selected_domain_present": domain is None or selected is not None,
        "issues": issues,
        "observed_ctg": observed,
        "recommendations": recommendations,
        "valid": valid and (domain is None or selected is not None),
        "release_ready": valid and not any(issue["level"] == "fail" for issue in issues),
    }


def write_ctg_library_report(
    library_path: str | pathlib.Path = DEFAULT_CTG_LIBRARY_PATH,
    output_path: str | pathlib.Path | None = DEFAULT_CTG_LIBRARY_OUTPUT_PATH,
    domain: str | None = None,
    audit_log: str | pathlib.Path | None = None,
) -> dict[str, Any]:
    records = load_audit_jsonl(audit_log) if audit_log else None
    report = ctg_library_report(load_ctg_library(library_path), domain=domain, audit_records=records)
    if output_path is not None:
        path = pathlib.Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return report


__all__ = [
    "CTG_LIBRARY_VERSION",
    "DEFAULT_CTG_LIBRARY_OUTPUT_PATH",
    "DEFAULT_CTG_LIBRARY_PATH",
    "ctg_library_report",
    "load_ctg_library",
    "write_ctg_library_report",
]
