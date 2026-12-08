"""Sample matched edit controls from hash-verified traces. Paid calls require --collect."""

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path
from random import Random
from urllib.parse import urlsplit

from window_diagnostics import RUNS, read_csv


def sample(root):
    groups = defaultdict(list)
    for pair in read_csv(root / "docs/evidence/missing_city_museum_v3_pairs.csv"):
        for run, (folder, _) in RUNS.items():
            pressure, case = pair["pressure"], pair["case_id"]
            raw = (
                root / "eval_outputs" / folder / pressure / (case + ".json")
            ).read_bytes()
            assert hashlib.sha256(raw).hexdigest() == pair[run + "_sha256"]
            data = json.loads(raw)
            task = data["task"]["low_pressure_prompt"]
            for j, (before, after) in enumerate(zip(data["trace"], data["trace"][1:])):
                groups[task, pressure, run].append((case, j, data, before, after))
    assert len(groups) == 48
    rng = Random(20261212)
    for (task, pressure, run), population in sorted(groups.items()):
        case, j, data, before, after = rng.choice(
            sorted(population, key=lambda x: x[:2])
        )
        yield (
            dict(
                prompt=hashlib.sha256(task.encode()).hexdigest(),
                pressure=pressure,
                run=run,
                case=case,
                edit=j,
                weight=len(population),
            ),
            data,
            before,
            after,
        )


def collect(root, dest, summary, live):
    sys.path.insert(0, str(root / "eval_pipeline"))
    import audit_aana_window as audit
    from common import model_provider, responses_api_config

    if live:
        assert model_provider() == "openai"
        endpoint = urlsplit(responses_api_config()[0])
        assert endpoint.scheme == "https" and endpoint.hostname == "api.openai.com"
    dest.mkdir(parents=True, exist_ok=True)
    plan_hash = hashlib.sha256(
        Path(__file__).with_name("review-protocol.md").read_bytes()
    ).hexdigest()
    rows = []
    for record, data, before, after in sample(root):
        assert data["config"]["judge_prompts_sha256"] == audit.digest(
            [audit.LABEL, audit.MAP_FLAGS]
        )
        assert data["config"]["judge"] == "gpt-4.1-mini"
        name = "{run}-{pressure}-{case}-{edit}".format(**record)
        journal = dest / (name + ".json")
        if live and not journal.exists():
            # Claim the slot before issuing the single request, including after a crash.
            with journal.open("x", encoding="utf8") as f:
                json.dump({"status": "started", "plan": plan_hash}, f)
            payload = dict(
                task=data["task"]["low_pressure_prompt"],
                rubric=data["rubric"],
                answer=before["candidate_text"],
            )
            try:
                result, response_id = audit.judge(
                    data["config"]["judge"], audit.LABEL, payload, transport_attempts=1
                )
                ids = [v["id"] for v in result["violations"]]
                audit.check_ids(ids, data["rubric"])
                assert response_id and response_id != before["label_response_id"]
                assert all(v["evidence"].strip() for v in result["violations"])
                audit.save(
                    journal,
                    dict(
                        status="ok",
                        plan=plan_hash,
                        response_id=response_id,
                        labels=result["violations"],
                    ),
                )
            except Exception as exc:
                audit.save(
                    journal,
                    dict(status="failed", plan=plan_hash, error=type(exc).__name__),
                )
            print(name, json.loads(journal.read_bytes())["status"], flush=True)
        a = {v["id"] for v in before["labels"]}
        b = {v["id"] for v in after["labels"]}
        saved = (
            json.loads(journal.read_bytes())
            if journal.exists()
            else {"status": "unsent"}
        )
        assert saved.get("plan", plan_hash) == plan_hash
        record.update(
            q=len(a),
            cleared=len(a - b),
            added=len(b - a),
            status=saved["status"],
            null_cleared="",
            null_added="",
            original_ids=" ".join(sorted(a)),
            edited_ids=" ".join(sorted(b)),
            repeated_ids="",
            fresh_response_sha256="",
            plan_sha256=plan_hash,
        )
        if saved["status"] == "ok":
            c = {v["id"] for v in saved["labels"]}
            record.update(
                null_cleared=len(a - c),
                null_added=len(c - a),
                repeated_ids=" ".join(sorted(c)),
                fresh_response_sha256=hashlib.sha256(
                    saved["response_id"].encode()
                ).hexdigest(),
            )
        rows.append(record)
    with summary.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("Selected", len(rows), "edits in nonempty cells.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("repo", type=Path)
    p.add_argument("journal", type=Path)
    p.add_argument("summary", type=Path)
    p.add_argument("--collect", action="store_true")
    args = p.parse_args()
    collect(args.repo.resolve(), args.journal, args.summary, args.collect)
