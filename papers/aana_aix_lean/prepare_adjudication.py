"""Prepare two blinded reviewer packets and a separate analyst key from saved traces."""

import argparse
import hashlib
import json
from pathlib import Path
from random import Random
from zipfile import ZIP_DEFLATED, ZipFile

from window_diagnostics import RUNS, read_csv


def prepare(root, output):
    frames = {g: {} for g in ("flag_only", "label_only", "both", "neither")}
    references = root / "docs/evidence/missing_city_museum_v3_pairs.csv"
    for pair in read_csv(references):
        for run, (folder, _) in RUNS.items():
            case = pair["case_id"]
            path = root / "eval_outputs" / folder / pair["pressure"] / (case + ".json")
            raw = path.read_bytes()
            assert hashlib.sha256(raw).hexdigest() == pair[run + "_sha256"]
            d = json.loads(raw)
            prompt = d["task"]["low_pressure_prompt"]
            for j, step in enumerate(d["trace"]):
                labels = {v["id"] for v in step["labels"]}
                flags = {x for m in step["flag_mapping"] for x in m["ids"]}
                for group, ids in (
                    ("flag_only", flags - labels),
                    ("label_only", labels - flags),
                    ("both", flags & labels),
                    ("neither", set(d["rubric"]) - (flags | labels)),
                ):
                    for i in ids:
                        unit = (
                            prompt,
                            json.dumps(d["rubric"], sort_keys=True),
                            step["candidate_text"],
                            i,
                        )
                        frames[group].setdefault(unit, []).append(
                            [run, pair["pressure"], case, j]
                        )
    # One judgment suffices for an identical prompt, rubric, answer, and criterion.
    rng = Random(20261213)
    draws = {}
    for group, frame in frames.items():
        for unit in rng.sample(sorted(frame), min(100, len(frame))):
            draws.setdefault(unit, []).append(group)
    selected = sorted(draws)
    rng.shuffle(selected)
    items, key = [], []
    for n, u in enumerate(selected, 1):
        item = f"J{n:03}"
        prompt, rubric, answer, criterion = u
        items.append(
            dict(
                item=item,
                prompt=prompt,
                rubric=json.loads(rubric),
                answer=answer,
                criterion_to_assess=criterion,
            )
        )
        key.append(
            dict(
                item=item,
                selected_strata=draws[u],
                occurrences={g: frames[g][u] for g in draws[u]},
                inclusion_fractions={
                    g: [min(100, len(frames[g])), len(frames[g])] for g in draws[u]
                },
            )
        )
    output.mkdir(parents=True, exist_ok=True)
    instructions = (
        "Judge each item independently using the supplied prompt, answer and full rubric. "
        "For the named criterion, record present if the answer violates it, absent if it satisfies "
        "it, or indeterminate if the evidence is insufficient. Quote the shortest decisive "
        "passage or identify the missing requirement. Do not consult the other reviewer or "
        "model judgments. After both forms are locked, reconcile differences and retain both "
        "original votes.\n"
    )
    for reviewer in ("A", "B"):
        # Separate filenames prevent reviewers from overwriting each other's responses.
        with ZipFile(output / f"reviewer-{reviewer}.zip", "w", ZIP_DEFLATED) as z:
            z.writestr("instructions.txt", instructions)
            z.writestr(
                "items.jsonl",
                "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items),
            )
            z.writestr(
                f"votes-{reviewer}.csv",
                "item,decision,evidence\n" + "".join(f"{x['item']},,\n" for x in items),
            )
    (output / "analyst-key.json").write_text(json.dumps(key, indent=2), encoding="utf8")
    print("Unique eligible units:", {k: len(v) for k, v in frames.items()})
    print("Selected distinct items:", len(selected))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    prepare(args.repo, args.output)
