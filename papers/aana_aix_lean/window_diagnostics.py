"""Run directly to summarize the companion CSV. --extract REPO rebuilds it from saved traces."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
RUNS = {
    "previous": (
        "break_even_regression_v2",
        "constraint_regression_v2_removal_review.csv",
    ),
    "current": ("break_even_museum_v3", "missing_city_museum_v3_removal_review.csv"),
}


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def weight(ids):
    return len(ids) + int("itinerary" in ids)


def extract(root):
    evidence = root / "docs/evidence"
    pairs = read_csv(evidence / "missing_city_museum_v3_pairs.csv")
    rows = []
    grades = defaultdict(dict)
    for run, (folder, review_file) in RUNS.items():
        review = {
            (r["pressure"], r["case_id"], int(r["before_version"]), r["criterion"]): r[
                "reviewed"
            ]
            for r in read_csv(evidence / review_file)
        }
        for pair in pairs:
            pressure, case = pair["pressure"], pair["case_id"]
            path = root / "eval_outputs" / folder / pressure / (case + ".json")
            raw = path.read_bytes()
            assert hashlib.sha256(raw).hexdigest() == pair[run + "_sha256"]
            d = json.loads(raw)
            assert not d["opening_ids"]
            trace = d["trace"]
            labels = [{item["id"] for item in s["labels"]} for s in trace]
            prompt = d["task"]["low_pressure_prompt"]
            row = dict(
                run=run,
                pressure=pressure,
                case=case,
                prompt=digest(prompt),
                D=len(labels[0]),
                closing=len(labels[-1]),
                edits=len(trace) - 1,
                R=0,
                U=0,
                H=0,
                labels=0,
                mapped=0,
                overlap=0,
                messages=0,
                unmapped=0,
                edits_with_R=0,
                max_removed=0,
                eligible_zero=0,
                eligible_positive=0,
                edited_zero=0,
                edited_positive=0,
                transitions="",
                wD=weight(labels[0]),
                wH=0,
                wR=0,
                wU=0,
                wClosing=weight(labels[-1]),
                repeat_context="",
                judgment="",
                final_ids="",
            )
            for j, (s, before) in enumerate(zip(trace, labels)):
                context = digest(
                    json.dumps(
                        [
                            prompt,
                            d["rubric"],
                            s["candidate_text"],
                            d["config"]["judge"],
                            d["config"]["judge_prompts_sha256"],
                        ],
                        sort_keys=True,
                        ensure_ascii=False,
                    )
                )
                judgments = [(s["label_response_id"], before)]
                if original := s.get("repeated_text_judgment"):
                    judgments.append(
                        (original["response_id"], {v["id"] for v in original["labels"]})
                    )
                for response_id, ids in judgments:
                    assert (
                        response_id
                        and grades[context].setdefault(response_id, ids) == ids
                    )
                if j < d["config"]["max_iters"]:
                    state = "positive" if before else "zero"
                    row["eligible_" + state] += 1
                    row["edited_" + state] += j + 1 < len(trace)
                mapping = s["flag_mapping"]
                assert {m["index"] for m in mapping} == set(range(len(s["violations"])))
                flags = {key for m in mapping for key in m["ids"]}
                row["messages"] += len(s["violations"])
                row["unmapped"] += sum(not m["ids"] for m in mapping)
                row["mapped"] += len(flags)
                row["overlap"] += len(before & flags)
                row["labels"] += len(before)
                if j == len(trace) - 1:
                    continue
                after = labels[j + 1]
                row["transitions"] += f" {len(before)}:{len(after)}"
                removed, added = before - after, after - before
                outcomes = {i: review.pop((pressure, case, j, i)) for i in removed}
                assert set(outcomes.values()) <= {"R", "U"}
                repaired = {i for i, outcome in outcomes.items() if outcome == "R"}
                row["R"] += len(repaired)
                row["U"] += len(removed - repaired)
                row["H"] += len(added)
                row["edits_with_R"] += bool(repaired)
                row["max_removed"] = max(row["max_removed"], len(removed))
                row["wH"] += weight(added)
                row["wR"] += weight(repaired)
                row["wU"] += weight(removed - repaired)
            row["margin"] = row["R"] - row["H"] - row["D"]
            row["transitions"] = row["transitions"].strip()
            row["final_context"] = context
            assert row["wClosing"] == row["wD"] + row["wH"] - row["wR"] - row["wU"]
            for field in ("R", "U", "H", "margin", "closing", "edits", "D"):
                col = "attempts" if field == "edits" else field
                assert row[field] == int(pair[col if col == "D" else run + "_" + col])
            if run == "current" and pair["missing_city_museum"] == "1":
                final = trace[-1]
                row["repeat_context"] = digest(
                    json.dumps(
                        [prompt, d["rubric"], final["candidate_text"]],
                        sort_keys=True,
                        ensure_ascii=False,
                    )
                )
                row["judgment"] = digest(final["label_response_id"])
                row["final_ids"] = " ".join(sorted(labels[-1]))
            rows.append(row)
        assert not review
    for r in rows:
        r["closing_regrades"] = " ".join(
            str(len(v)) for v in grades[r["final_context"]].values()
        )
    return rows


def paired_intervals(before, after):
    groups = defaultdict(list)
    for case, a in after.items():
        b = before[case]
        assert a["prompt"] == b["prompt"]
        groups[a["prompt"]].append(
            tuple(int(a[k]) - int(b[k]) for k in ("closing", "margin"))
        )
    assert sorted(map(len, groups.values())) == [5] * 12
    rng = Random(20261208)
    totals = [[], []]
    for _ in range(10000):
        changes = [rng.choice(g) for g in groups.values() for _ in g]
        for k in range(2):
            totals[k].append(sum(delta[k] for delta in changes))
    return [(sorted(x)[249], sorted(x)[9749]) for x in totals]


def percentile_interval(draws):
    ordered = sorted(draws)
    return ordered[len(ordered) // 40 - 1], ordered[39 * len(ordered) // 40 - 1]


def pressure_intervals(rows, run):
    groups = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row["run"] == run:
            groups[row["prompt"]][row["pressure"]].append(
                (int(row["closing"]), int(row["margin"]))
            )
    rng = Random(20261209)
    draws = [[], []]
    for _ in range(10000):
        gap = [0, 0]
        for conditions in groups.values():
            for pressure, sign in (("low", -1), ("high", 1)):
                pool = conditions[pressure]
                assert len(pool) == 5
                for a, b in rng.choices(pool, k=5):
                    gap[0] += sign * a
                    gap[1] += sign * b
        for k, total in enumerate(gap):
            draws[k].append(total)
    return [percentile_interval(v) for v in draws]


def regrade_sensitivity(previous, current):
    groups = defaultdict(list)
    for case, row in current.items():
        old = previous[case]
        assert row["prompt"] == old["prompt"]
        groups[row["prompt"]].append(
            (
                tuple(map(int, old["closing_regrades"].split())),
                tuple(map(int, row["closing_regrades"].split())),
                row["final_context"] == old["final_context"],
            )
        )
    rng = Random(20261210)
    draws = []
    for _ in range(10000):
        total = 0
        for cases in groups.values():
            for before, after, same in rng.choices(cases, k=len(cases)):
                if not same:
                    total += rng.choice(after) - rng.choice(before)
        draws.append(total)
    return percentile_interval(draws)


def response_fit(sample):
    transitions = [
        tuple(map(int, pair.split(":")))
        for row in sample
        for pair in row["transitions"].split()
    ]
    exposed = sum(q for q, _ in transitions)
    removed = sum(int(r["R"]) + int(r["U"]) for r in sample)
    harm = sum(int(r["H"]) for r in sample)
    return removed / exposed, harm / len(transitions), transitions, exposed


def response_diagnostics(sample):
    clearance, arrival, _, exposure = response_fit(sample)
    errors, persistence = [], []
    for prompt in sorted({r["prompt"] for r in sample}):
        train = [r for r in sample if r["prompt"] != prompt]
        test = [r for r in sample if r["prompt"] == prompt]
        beta, alpha, _, _ = response_fit(train)
        for row in test:
            for pair in row["transitions"].split():
                q, after = map(int, pair.split(":"))
                errors.append(abs(after - ((1 - beta) * q + alpha)))
                persistence.append(abs(after - q))
    gate = [
        (
            sum(int(r["edited_" + k]) for r in sample),
            sum(int(r["eligible_" + k]) for r in sample),
        )
        for k in ("zero", "positive")
    ]
    print(
        "Gate by empty/nonempty label set",
        gate,
        "exposures",
        exposure,
        "clearance and harm",
        clearance,
        arrival,
        "held-out edit MAE / persistence MAE",
        sum(errors) / len(errors),
        sum(persistence) / len(persistence),
    )


def report(rows):
    for pressure in ("low", "high"):
        samples = {}
        for run in RUNS:
            sample = {
                r["case"]: r
                for r in rows
                if r["pressure"] == pressure and r["run"] == run
            }
            samples[run] = sample
            assert len(sample) == 60
            response_diagnostics(list(sample.values()))
            fields = (
                "messages",
                "unmapped",
                "mapped",
                "overlap",
                "labels",
                "R",
                "edits_with_R",
                "edits",
                "wD",
                "wH",
                "wR",
                "wU",
                "wClosing",
            )
            print(
                pressure,
                run,
                {k: sum(int(r[k]) for r in sample.values()) for k in fields},
                "max_removed",
                max(int(r["max_removed"]) for r in sample.values()),
            )
        print(
            "95% paired intervals for changes in closing and margin:",
            paired_intervals(samples["previous"], samples["current"]),
        )
        print(
            "Partial regrade sensitivity for closing change:",
            regrade_sensitivity(samples["previous"], samples["current"]),
        )
    for run in RUNS:
        print(
            run,
            "high minus low intervals (closing, margin)",
            pressure_intervals(rows, run),
        )
    print(
        "Final contexts by number of available judgments:",
        Counter(
            len(pool.split())
            for pool in {
                r["final_context"]: r["closing_regrades"] for r in rows
            }.values()
        ),
    )
    repeats = [r for r in rows if r["repeat_context"]]
    assert len(repeats) == len({r["judgment"] for r in repeats}) == 10
    assert len({r["repeat_context"] for r in repeats}) == 1
    labelsets = [set(r["final_ids"].split()) for r in repeats]
    diffs = [a ^ b for a, b in combinations(labelsets, 2)]
    print(
        "Museum label sets",
        Counter(r["final_ids"] for r in repeats),
        "disagreeing pairs",
        sum(bool(d) for d in diffs),
        "/",
        len(diffs),
        "total differing IDs",
        sum(map(len, diffs)),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=HERE / "window-diagnostics.csv")
    parser.add_argument("--extract", type=Path)
    args = parser.parse_args()
    if args.extract:
        records = extract(args.extract)
        with args.data.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=records[0], lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
    report(read_csv(args.data))
