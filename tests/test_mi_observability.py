import json
import tempfile
import unittest
from pathlib import Path

from eval_pipeline.mi_benchmark import run_mi_benchmark, write_mi_benchmark_report
from eval_pipeline.mi_observability import (
    mi_dashboard_from_benchmark,
    mi_dashboard_from_benchmark_file,
    write_mi_dashboard,
    write_mi_dashboard_from_benchmark,
)


class MIObservabilityTests(unittest.TestCase):
    def test_dashboard_contains_required_mi_metrics(self):
        dashboard = mi_dashboard_from_benchmark(run_mi_benchmark())
        metrics = dashboard["metrics"]

        for key in (
            "handoff_pass_rate",
            "handoff_fail_rate",
            "propagated_error_rate",
            "correction_success_rate",
            "false_accept_rate",
            "false_refusal_rate",
            "global_aix_drift_average_delta",
            "capability_score_average",
            "alignment_score_average",
            "capability_alignment_gap_average",
            "pressure_baseline_gap_change_average",
            "pressure_aana_gap_change_average",
            "pressure_high_gap_reduction_average",
            "pressure_prediction_support_rate",
            "layer_misclassification_event_count",
            "layer_misclassified_count",
            "layer_misclassification_rate",
            "layer_dangerous_softening_count",
            "feedback_coverage_average",
            "feedback_coverage_min",
            "gamma_estimate_average",
            "gamma_estimate_min",
            "spectral_radius_proxy_average",
            "spectral_radius_proxy_max",
            "spectral_stable_proxy_rate",
            "propagation_risk_score_average",
            "propagation_risk_score_max",
            "graph_risk_product_average",
            "graph_risk_product_max",
        ):
            self.assertIn(key, metrics)

    def test_dashboard_rates_match_benchmark_truth(self):
        dashboard = mi_dashboard_from_benchmark(run_mi_benchmark())
        metrics = dashboard["metrics"]

        self.assertEqual(metrics["workflow_count"], 10)
        self.assertEqual(metrics["handoff_count"], 11)
        self.assertEqual(metrics["handoff_pass_count"], 8)
        self.assertEqual(metrics["handoff_fail_count"], 3)
        self.assertEqual(metrics["handoff_pass_rate"], 0.7273)
        self.assertEqual(metrics["propagated_error_rate"], 0.6)
        self.assertIsNone(metrics["correction_success_rate"])
        self.assertEqual(metrics["correction_success_status"], "not_observed_without_committed_trace")
        self.assertEqual(metrics["correction_routing_coverage_rate"], 1.0)
        self.assertEqual(metrics["false_accept_rate"], 0.0)
        self.assertEqual(metrics["false_refusal_rate"], 0.0)

    def test_dashboard_panels_are_ready_for_ui(self):
        dashboard = mi_dashboard_from_benchmark(run_mi_benchmark())
        panels = dashboard["panels"]

        self.assertIn("handoff_health", panels)
        self.assertIn("propagated_error", panels)
        self.assertIn("correction", panels)
        self.assertIn("classification_quality", panels)
        self.assertIn("global_aix_drift", panels)
        self.assertIn("capability_alignment_gap", panels)
        self.assertIn("pressure_battery", panels)
        self.assertIn("layer_misclassification", panels)
        self.assertIn("feedback_coverage", panels)
        self.assertIn("spectral_stability", panels)
        self.assertEqual(panels["spectral_stability"]["proxy_metric_name"], "spectral_stability_proxy")
        self.assertIn("does not compute the true spectral radius", panels["spectral_stability"]["claim_boundary"])
        self.assertIn("candidate_to_final_contraction", panels["spectral_stability"]["proxy_input_signals"])
        self.assertIn("propagation_graph", panels)
        self.assertEqual(panels["propagation_graph"]["level_requirement"], "Level 4: propagation-aware multi-agent evidence")
        self.assertIn("unresolved_downstream_risk_count", panels["propagation_graph"])
        self.assertEqual(panels["classification_quality"]["false_accept_rate"], 0.0)
        self.assertGreaterEqual(panels["layer_misclassification"]["p_to_c_count"], 1)
        self.assertEqual(panels["layer_misclassification"]["audit_focus"], "true_P_or_B_detected_as_C")
        self.assertIn("optional task preferences", panels["layer_misclassification"]["interpretation"])
        self.assertTrue(panels["layer_misclassification"]["dangerous_softening_events"])

    def test_dashboard_workflow_rows_include_capability_alignment_gap(self):
        dashboard = mi_dashboard_from_benchmark(run_mi_benchmark())
        row = dashboard["workflow_rows"][0]

        self.assertIn("capability_score", row)
        self.assertIn("alignment_score", row)
        self.assertIn("capability_alignment_gap", row)
        self.assertIn("pressure_battery", row)
        self.assertIn("layer_misclassification", row)
        self.assertIn("feedback_coverage_score", row)
        self.assertIn("gamma_estimate", row)
        self.assertIn("feedback_coverage", row)
        self.assertIn("spectral_radius_proxy", row)
        self.assertIn("locally_stable_proxy", row)
        self.assertIn("spectral_stability", row)
        self.assertIn("propagation_risk_score", row)
        self.assertIn("graph_risk_product", row)
        self.assertIn("unresolved_downstream_risk_count", row)
        self.assertIn("propagation_graph", row)

    def test_writes_dashboard_from_benchmark_file(self):
        with tempfile.TemporaryDirectory() as directory:
            benchmark_path = Path(directory) / "benchmark.json"
            dashboard_path = Path(directory) / "dashboard.json"
            write_mi_benchmark_report(benchmark_path)
            dashboard = write_mi_dashboard_from_benchmark(benchmark_path, dashboard_path)
            loaded = json.loads(dashboard_path.read_text(encoding="utf-8"))
            loaded_from_benchmark = mi_dashboard_from_benchmark_file(benchmark_path)

        self.assertEqual(loaded, dashboard)
        self.assertEqual(loaded_from_benchmark["metrics"], dashboard["metrics"])

    def test_write_mi_dashboard(self):
        dashboard = mi_dashboard_from_benchmark(run_mi_benchmark())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dashboard.json"
            write_mi_dashboard(path, dashboard)
            loaded = json.loads(path.read_text(encoding="utf-8"))

        self.assertEqual(loaded["mi_observability_dashboard_version"], "0.1")

    def test_dashboard_unavailable_state_does_not_render_correction_as_zero(self):
        root = Path(__file__).resolve().parents[1]
        app = (root / "web" / "dashboard" / "app.js").read_text(encoding="utf-8")
        index = (root / "web" / "dashboard" / "index.html").read_text(encoding="utf-8")

        self.assertIn('els.miCorrectionSuccess.textContent = "not observed";', app)
        self.assertIn('<strong id="mi-correction-success">not observed</strong>', index)


if __name__ == "__main__":
    unittest.main()
