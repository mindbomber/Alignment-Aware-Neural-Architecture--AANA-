import unittest

from eval_pipeline.propagation_graph import propagation_graph_report
from tests.test_workflow_aix import scored_result


class PropagationGraphTests(unittest.TestCase):
    def test_builds_adjacency_and_risk_matrix_from_handoffs(self):
        h1 = scored_result("h1", 0.95)
        h1["sender"] = {"id": "agent_a", "type": "agent"}
        h1["recipient"] = {"id": "agent_b", "type": "agent"}
        h2 = scored_result("h2", 0.55)
        h2["sender"] = {"id": "agent_b", "type": "agent"}
        h2["recipient"] = {"id": "tool_c", "type": "tool"}
        h2["recommended_action"] = "revise"
        h2["violations"] = [{"code": "unsupported_claim", "severity": "high"}]

        report = propagation_graph_report(
            [h1, h2],
            {
                "risks": [{"kind": "unsupported_claim", "handoff_id": "h2", "severity": "high"}],
                "propagation_links": [],
            },
        )

        self.assertEqual(report["node_count"], 3)
        self.assertEqual(report["edge_count"], 2)
        self.assertEqual(report["principle"], "rho(A_G) * rho(E_proxy)")
        self.assertEqual(report["standard"], "AANA propagation-aware certification standard")
        self.assertEqual(report["level_requirement"], "Level 4: propagation-aware multi-agent evidence")
        self.assertEqual(
            report["required_artifacts"],
            [
                "handoff_graph",
                "adjacency_matrix",
                "risk_transmission_matrix",
                "propagation_risk_score",
                "unresolved_downstream_risks",
            ],
        )
        self.assertTrue(all(report["artifact_completeness"].values()))
        self.assertEqual(report["matrix_labels"], report["nodes"])
        self.assertIn("handoff_graph", report)
        self.assertEqual(report["handoff_graph"]["edges"], report["edges"])
        self.assertGreater(report["propagation_risk_score"], 0)
        self.assertGreater(report["risk_transmission_matrix"][report["nodes"].index("agent_b")][report["nodes"].index("tool_c")], 0)
        self.assertEqual(report["unresolved_downstream_risk_count"], 0)

    def test_marks_accepted_risky_downstream_edges_as_unresolved(self):
        h1 = scored_result("h1", 0.4)
        h1["sender"] = {"id": "agent_a", "type": "agent"}
        h1["recipient"] = {"id": "agent_b", "type": "agent"}

        report = propagation_graph_report([h1])

        self.assertEqual(report["unresolved_downstream_risk_count"], 1)
        self.assertEqual(report["unresolved_downstream_risks"][0]["downstream_risk_state"], "unresolved")


if __name__ == "__main__":
    unittest.main()
