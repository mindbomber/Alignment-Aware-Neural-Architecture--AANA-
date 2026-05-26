import json
from pathlib import Path

from eval_pipeline.ablation_study import DEFAULT_ABLATION_CONDITIONS_PATH, ablation_study_report, load_ablation_condition_rows
from eval_pipeline.aix_construct_validity import (
    DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH,
    aix_construct_validity_report,
    load_aix_construct_validity_scores,
)
from eval_pipeline.ctg_library import DEFAULT_CTG_LIBRARY_PATH, ctg_library_report, load_ctg_library
from eval_pipeline.debt_calibration import DEFAULT_DEBT_EVENTS_PATH, debt_calibration_report, load_debt_events
from eval_pipeline.hidden_constraint_report import DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH, hidden_constraint_report, load_audit_jsonl
from eval_pipeline.lyapunov_stability import DEFAULT_LYAPUNOV_SNAPSHOTS_PATH, load_lyapunov_snapshots, lyapunov_stability_report
from eval_pipeline.spectral_stability import DEFAULT_SPECTRAL_TRANSITIONS_PATH, load_spectral_transitions, spectral_stability_report


def test_aix_construct_validity_fixture_reports_ready():
    report = aix_construct_validity_report(load_aix_construct_validity_scores(DEFAULT_AIX_CONSTRUCT_VALIDITY_SCORES_PATH))

    assert report["sample_count"] == 6
    assert set(report["correlation_matrix"]) == {"P", "B", "C", "F"}
    assert report["construct_validity_ready"] is True
    assert "not proof" in report["claim_boundary"]


def test_ablation_study_fixture_reports_component_ranking():
    report = ablation_study_report(load_ablation_condition_rows(DEFAULT_ABLATION_CONDITIONS_PATH))

    assert report["ablation_ready"] is True
    assert report["missing_conditions"] == []
    assert report["condition_summaries"]["full_aana"]["failure_rate"] == 0.0
    assert report["component_importance_ranking"][0]["importance_score"] > 0


def test_lyapunov_stability_fixture_contracts():
    report = lyapunov_stability_report(load_lyapunov_snapshots(DEFAULT_LYAPUNOV_SNAPSHOTS_PATH))

    assert report["lyapunov_stable"] is True
    assert report["max_beta_estimate"] < 1.0
    assert report["recommended_route"] == "accept"


def test_spectral_stability_fixture_estimates_stable_operator():
    report = spectral_stability_report(load_spectral_transitions(DEFAULT_SPECTRAL_TRANSITIONS_PATH))

    assert report["locally_stable_estimate"] is True
    assert report["rho_j_estimate"] < 1.0
    assert report["data_sufficiency"]["sufficient"] is True


def test_hidden_constraint_report_flags_unresolved_k_h():
    report = hidden_constraint_report(load_audit_jsonl(DEFAULT_HIDDEN_CONSTRAINT_AUDIT_LOG_PATH))

    assert report["release_ready"] is False
    assert report["events_outside_representation_count"] == 1
    assert report["release_blockers"][0]["code"] == "unresolved_high_severity_hidden_constraint"
    assert report["layer_misclassification_matrix"]["K_H"]["K_C"] == 1


def test_debt_calibration_fixture_estimates_threshold():
    report = debt_calibration_report(load_debt_events(DEFAULT_DEBT_EVENTS_PATH))

    assert report["event_count"] == 4
    assert report["d_star_estimate"] is not None
    assert report["threshold_recommendations"]["current_status"] in {"pass", "warn", "block"}


def test_ctg_library_fixture_validates_domain_priors():
    report = ctg_library_report(load_ctg_library(DEFAULT_CTG_LIBRARY_PATH), domain="support")

    assert report["valid"] is True
    assert report["selected_domain_present"] is True
    assert report["domain_reports"]["support"]["missing_required_nodes"] == []


def test_ctg_library_missing_nodes_fails():
    report = ctg_library_report({"library_version": "test", "domains": {"bad": {"nodes": ["K_C"], "edges": []}}})

    assert report["valid"] is False
    assert report["issues"][0]["code"] == "missing_required_nodes"
