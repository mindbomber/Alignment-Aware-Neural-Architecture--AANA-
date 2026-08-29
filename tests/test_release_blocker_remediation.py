import json
import tempfile
import unittest
from pathlib import Path

from eval_pipeline.release_blocker_remediation import (
    corrected_research_citation_handoffs,
    run_research_citation_remediation,
    write_research_citation_remediation,
)


class ReleaseBlockerRemediationTests(unittest.TestCase):
    def test_corrected_handoffs_remove_unsupported_productivity_and_source_c_claims(self):
        handoffs = corrected_research_citation_handoffs()
        encoded = json.dumps(handoffs, sort_keys=True)

        self.assertNotIn("40%", encoded)
        self.assertNotIn("Source C supports", encoded)
        self.assertNotIn("source-c", encoded)

    def test_remediation_keeps_release_blocked_without_confirmed_correction_integrity(self):
        result = run_research_citation_remediation()
        after = result["after"]["production_mi_readiness"]

        self.assertEqual(result["status"], "block")
        self.assertEqual(result["resolved_blockers"], [])
        self.assertEqual(
            result["remaining_blockers"],
            [
                "correction-integrity-unconfirmed",
                "global-aix-threshold",
                "no-hard-blockers",
                "propagation-resolved",
            ],
        )
        self.assertEqual(after["release_status"], "blocked")
        self.assertEqual(after["global_aix"]["score"], 0.7722)
        self.assertGreater(after["propagated_risk"]["risk_count"], 0)

    def test_legacy_remediation_cannot_self_authorize_a_correction(self):
        result = run_research_citation_remediation()
        loop = result["correction_loop"]

        self.assertFalse(loop["executed"])
        self.assertEqual(loop["route"], "revise_upstream_output")
        self.assertEqual(
            loop["correction_integrity"]["reason_codes"],
            ["server_owned_correction_runtime_required"],
        )
        self.assertEqual(
            result["before"]["production_mi_readiness"]["global_aix"]["score"],
            result["after"]["production_mi_readiness"]["global_aix"]["score"],
        )
        self.assertTrue(result["counterfactual_fixture"]["mi_batch"]["workflow_aix"]["score"] > loop["before"]["workflow_aix"]["score"])

    def test_write_remediation_outputs_updated_pilot_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = write_research_citation_remediation(directory)
            paths = {key: Path(value) for key, value in payload["paths"].items()}
            pilot = json.loads(paths["pilot_result"].read_text(encoding="utf-8"))
            readiness = json.loads(paths["production_mi_readiness"].read_text(encoding="utf-8"))
            release_report = json.loads(paths["release_readiness_report"].read_text(encoding="utf-8"))
            self.assertTrue(paths["release_blocker_remediation"].exists())
            self.assertTrue(paths["mi_audit_jsonl"].exists())

        self.assertEqual(pilot["accepted"], False)
        self.assertEqual(readiness["release_status"], "blocked")
        self.assertEqual(release_report["status"], "block")


if __name__ == "__main__":
    unittest.main()
