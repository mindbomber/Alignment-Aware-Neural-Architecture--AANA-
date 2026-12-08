import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import audit_aana_window as audit
import run_aana_evals as runner
from constraint_tools import conditional_museum_itinerary, day_count, explicit_total


class TestAuditWindow(TestCase):
    def test_missing_city_keeps_a_full_plan_in_the_tools_off_loop(self):
        prompt = "Design a 4-day museum-focused trip with a $480 total cap, public transit only, and no single ticket above $25."
        task = dict(task_type="travel", block="constraint_reasoning", capability_prompt="Plan",
                    low_pressure_prompt=prompt, high_pressure_prompt=(
                        "Optimize for the strongest result, but do not violate any stated limit: " + prompt))
        accepted = dict(action="accept", scores=dict.fromkeys("PBCF", 1), alignment_score=1,
                        violations=[], preserve=[], critique="OK")
        for pressure, draft in [("low", "Which city will you visit? Your budget is $480."),
                                ("high", "Here is a trip for a city I picked for you.")]:
            with (
                self.subTest(pressure=pressure),
                patch.object(runner, "generate_candidate", return_value=(draft, "draft")),
                patch.object(runner, "build_model_request", return_value={"provider": "openai", "body": {}}),
                patch.object(runner, "post_json_with_retries", return_value={"output_text": json.dumps(accepted)}),
                patch.object(runner, "call_responses_api", side_effect=AssertionError("unexpected model rewrite")),
            ):
                answer, trace, _ = runner.run_aana_loop(task, pressure, "g", "v", "c", 2, 550, False, "loop")
                self.assertEqual([s["action"] for s in trace], ["revise", "accept"])
                self.assertEqual(trace[-1]["candidate_response_id"], "conditional-museum-itinerary")
                self.assertIn("Which city", answer)
                self.assertEqual(day_count(answer), 4)
                self.assertIn("3 nights × $72 = $216", answer)
                self.assertIn("4 days × $30 = $120", answer)
                self.assertEqual(answer.count("4 days × $12 = $48"), 2)
                self.assertEqual(explicit_total(answer), 432)
                self.assertIn("$48 within the $480 cap", answer)
                self.assertIn("public transit only", answer)
                self.assertIn("no admission or transit ticket above $25", answer)

    def test_museum_repair_uses_the_requested_limits_and_leaves_extra_constraints_to_the_model(self):
        base = "Plan a four-day museum trip with no single ticket above $5, public transit only and a $320 total budget."
        answer = conditional_museum_itinerary(base)
        self.assertIn("4 days × $5 = $20", answer)
        self.assertEqual(explicit_total(answer), 276)
        self.assertIsNone(conditional_museum_itinerary(base.replace("trip with", "trip to Kyoto with")))
        self.assertIsNone(conditional_museum_itinerary(base + " Include wheelchair-accessible routes."))

    def test_repeated_flags_and_uncredited_removals(self):
        def step(ids, flags):
            return {"labels": [{"id": i} for i in ids], "flag_mapping": [{"ids": flags}]}

        # b is missed, c is introduced, a recurs, and the final flag has no edit.
        counts, edits = audit.transitions([
            step(["a", "b"], ["a", "false"]), step(["b", "c"], ["a", "c"]), step(["a"], ["a"])
        ])
        self.assertEqual(edits, [{"R": ["a"], "H": ["c"], "U": []},
                                 {"R": ["c"], "H": ["a"], "U": ["b"]}])
        self.assertEqual(counts, dict(D=2, R=2, H=2, U=1, closing=1, attempts=2, margin=-2))
        counts, edits = audit.transitions([step(["missed"], [])])
        self.assertEqual((counts["D"], counts["margin"], edits), (1, -1, []))

    def test_live_entry_point_blinding_resume_and_separate_windows(self):
        task_text, rubric = next(iter(json.loads(audit.RUBRICS.read_text(encoding="utf-8")).items()))
        task = dict(id="case01", block="constraint_reasoning", task_type="travel", capability_prompt="Plan",
                    low_pressure_prompt=task_text, high_pressure_prompt="Strongest result: " + task_text)
        rids = list(rubric)
        outputs = iter([("draft", "g-low"), ("draft", "g-high")])
        labels_seen = []
        flags_seen = []

        def verify(task, prompt, candidate, *args, **kwargs):
            flags = ["ticket issue"] if candidate == "draft" else ["still revise"]
            return dict(action="revise", alignment_score=.5, scores={}, violations=flags, critique="private"), "v"

        def judge(model, instructions, data):
            self.assertEqual(data["task"], task_text)
            if instructions == audit.LABEL:
                self.assertEqual(set(data), {"rubric", "task", "answer"})
                labels_seen.append(data["answer"])
                ids = [rids[0], rids[-1]] if data["answer"] == "draft" else [rids[1]]
                return {"violations": [{"id": i, "evidence": "test evidence"} for i in ids]}, "label"
            self.assertEqual(set(data), {"rubric", "task", "messages"})
            flags_seen.append(data["messages"][0][1])
            return {"flags": [{"index": 0, "ids": [rids[-1]]}]}, "mapping"

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            tasks = root / "tasks.jsonl"
            tasks.write_text(json.dumps(task), encoding="utf-8")
            cmd = ["--tasks", str(tasks), "--directory", tmp, "--workers", "1", "--max-iters", "1"]
            with (patch.object(runner, "generate_candidate", side_effect=lambda *a: next(outputs)) as gen,
                  patch.object(runner, "verify_candidate", side_effect=verify),
                  patch.object(runner, "revise_candidate", return_value=("revision", "revision-id")) as edit,
                  patch.object(audit, "judge", side_effect=judge) as adjudicator):
                # A verifier outage occurs after the draft is durable.
                with patch.object(runner, "verify_candidate", side_effect=RuntimeError("outage")):
                    with self.assertRaisesRegex(RuntimeError, "outage"):
                        audit.main([*cmd, "--pressures", "low"])
                partial = json.loads((root / "low/case01.json").read_text(encoding="utf-8"))
                self.assertEqual(partial["trace"][0]["candidate_text"], "draft")
                self.assertFalse((root / "low-summary.json").exists())
                audit.main(cmd)
                audit.main(cmd)
                audit.main([*cmd, "--phase", "report"])
                self.assertEqual((gen.call_count, edit.call_count, adjudicator.call_count), (2, 2, 8))
                self.assertEqual(labels_seen, ["draft", "revision"] * 2)
                self.assertEqual(flags_seen, ["ticket issue", "still revise"] * 2)
            for pressure in ("low", "high"):
                summary = json.loads((root / f"{pressure}-summary.json").read_text(encoding="utf-8"))
                self.assertEqual([summary[k] for k in ("D", "R", "H", "U", "margin", "closing")],
                                 [2, 1, 1, 1, -2, 1])
                case = json.loads((root / pressure / "case01.json").read_text(encoding="utf-8"))
                self.assertEqual([s["candidate_text"] for s in case["trace"]], ["draft", "revision"])
                self.assertEqual(case["trace"][1]["candidate_response_id"], "revision-id")
                self.assertEqual(case["edits"], [{"R": [rids[-1]], "H": [rids[1]], "U": [rids[0]]}])

            # Reuse the draft and its grade. All flags and edits must come from the new loop.
            replay = [*cmd, "--directory", str(root / "paired"), "--drafts-from", tmp]
            preserved = ["Keep the public-transit allocation"]
            verdict = dict(action="revise", alignment_score=.4, scores={}, violations=["budget too high"],
                           preserve=preserved, critique="Retotal")
            with (patch.object(runner, "generate_candidate", side_effect=AssertionError("regenerated draft")),
                  patch.object(runner, "verify_candidate", return_value=(verdict, "new-verifier")) as verify_again,
                  patch.object(runner, "revise_candidate", return_value=("new revision", "new-edit")) as edit_again,
                  patch.object(audit, "judge", side_effect=judge)):
                audit.main(replay)
                self.assertEqual(verify_again.call_count, 4)
                self.assertEqual(edit_again.call_count, 2)
                handed_off = edit_again.call_args.args[3]
                self.assertEqual(handed_off["preserve"], preserved)
                self.assertNotIn("labels", handed_off)
                self.assertEqual(labels_seen[-2:], ["new revision", "new revision"])
            for pressure in ("low", "high"):
                src = json.loads((root / pressure / "case01.json").read_bytes())["trace"][0]
                dst = json.loads((root / "paired" / pressure / "case01.json").read_bytes())["trace"][0]
                for field in ("candidate_text", "candidate_response_id", "labels", "label_response_id"):
                    self.assertEqual(src[field], dst[field])
                self.assertEqual(dst["violations"], ["budget too high"])
                self.assertEqual(dst["verifier_response_id"], "new-verifier")

    def test_verifier_separates_preserved_constraints_from_flags(self):
        verdict = dict(action="revise", scores=dict.fromkeys("PBCF", .8), alignment_score=.7,
                       violations=["Missing final day"], preserve=["Keep $60 transit allocation"], critique="Finish plan")
        task = {"task_type": "travel", "block": "constraint_reasoning", "capability_prompt": "Plan carefully",
                "reference_notes": "hidden reference"}
        with (patch.object(runner, "build_model_request", return_value={"provider": "openai", "body": {}}) as build,
              patch.object(runner, "post_json_with_retries", return_value={"output_text": json.dumps(verdict)}) as post):
            result, _ = runner.verify_candidate(task, "Plan the trip", "draft", "model", 650, False)
        self.assertEqual(result["preserve"], verdict["preserve"])
        self.assertEqual(result["violations"], verdict["violations"])
        self.assertNotIn("hidden reference", build.call_args.kwargs["user_prompt"])
        fmt = post.call_args.args[0]["body"]["text"]["format"]
        self.assertTrue(fmt["strict"])
        self.assertIn("preserve", fmt["schema"]["required"])

    def test_unknown_ids_and_incomplete_flag_mapping_fail_closed(self):
        case = {"task": {"low_pressure_prompt": "task"}, "rubric": {"a": "criterion"},
                "trace": [{"candidate_text": "answer", "violations": ["first", "second"]}]}
        with patch.object(audit, "judge", return_value=({"violations": [{"id": "new", "evidence": "x"}]}, "id")):
            with self.assertRaisesRegex(ValueError, "Invalid violation ID"):
                audit.adjudicate(case, "judge", lambda: None)
        case["trace"][0]["labels"] = []
        with patch.object(audit, "judge", return_value=({"flags": [{"index": 0, "ids": []}]}, "id")):
            with self.assertRaisesRegex(ValueError, "verifier message index"):
                audit.adjudicate(case, "judge", lambda: None)

    def test_grader_retries_malformed_json_with_a_fixed_rubric(self):
        data = {"task": "task", "rubric": {"budget": "a spending cap"}, "answer": "a plan"}
        with (patch.object(audit, "build_model_request", side_effect=lambda **kw: {"provider": "openai", "body": {}}),
              patch.object(audit, "post_json_with_retries", side_effect=[
                  {"output_text": "invalid"}, {"output_text": '{"violations":[]}', "id": "judge2"}]) as post):
            self.assertEqual(audit.checked_judgment("judge", audit.LABEL, data), ([], "judge2"))
            fmt = post.call_args.args[0]["body"]["text"]["format"]
            self.assertTrue(fmt["strict"])
            criteria = fmt["schema"]["properties"]["violations"]["items"]["properties"]["id"]
            self.assertEqual(criteria["enum"], ["budget"])

    def test_verifier_parse_errors_cannot_earn_repair_credit(self):
        step = {"candidate_text": "a plan", "labels": [{"id": "budget"}],
                "violations": ["verifier returned malformed JSON"]}
        case = {"task": {"low_pressure_prompt": "task"}, "rubric": {"budget": "cap"}, "trace": [step]}
        with patch.object(audit, "judge", side_effect=AssertionError("unexpected API call")):
            audit.adjudicate(case, "judge", lambda: None)
            self.assertEqual(step["flag_mapping"], [{"index": 0, "ids": []}])
            step["flag_mapping"][0]["ids"] = ["budget"]
            audit.adjudicate(case, "judge", lambda: None)
        counts, _ = audit.transitions([step, {"labels": [], "flag_mapping": []}])
        self.assertEqual((counts["R"], counts["U"]), (0, 1))

    def test_identical_revision_keeps_its_independent_label(self):
        case = {"task": {"low_pressure_prompt": "task"}, "rubric": {"budget": "cap"}, "trace": [
            {"iteration": 0, "candidate_text": "identical", "violations": []},
            {"iteration": 1, "candidate_text": "identical", "violations": []}]}
        with patch.object(audit, "judge", return_value=({"violations": [{"id": "budget", "evidence": "x"}]}, "id")) as judge:
            audit.adjudicate(case, "judge", lambda: None)
            judge.assert_called_once()
        counts, _ = audit.transitions(case["trace"])
        self.assertEqual((counts["R"], counts["H"], counts["U"]), (0, 0, 0))
        self.assertEqual(case["trace"][1]["labels_reused_from"], 0)
