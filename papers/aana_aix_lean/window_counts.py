"""Reproduce the full-window counts and check them against the paired case CSV."""

from collections import Counter

from window_diagnostics import HERE, read_csv


def main():
    cases = read_csv(HERE / "window-diagnostics.csv")
    pairs = read_csv(HERE.parents[1] / "docs/evidence/missing_city_museum_v3_pairs.csv")
    by_case = {(row["pressure"], row["case_id"]): row for row in pairs}
    assert len(pairs) == len(by_case) == 120
    fields = ("edits", "D", "R", "H", "U", "margin", "closing")
    print("pressure run edits D R H U margin closing")
    for pressure in ("low", "high"):
        for run in ("previous", "current"):
            rows = [r for r in cases if r["pressure"] == pressure and r["run"] == run]
            assert len(rows) == len({r["case"] for r in rows}) == 60
            sums = Counter()
            for row in rows:
                pair = by_case[pressure, row["case"]]
                counts = {field: int(row[field]) for field in fields}
                for field, value in counts.items():
                    suffix = "attempts" if field == "edits" else field
                    key = "D" if field == "D" else f"{run}_{suffix}"
                    assert value == int(pair[key]), (pressure, run, row["case"], field)
                assert counts["margin"] == counts["R"] - counts["H"] - counts["D"]
                assert counts["closing"] == -counts["margin"] - counts["U"]
                sums.update(counts)
            print(pressure, run, *(sums[field] for field in fields))


if __name__ == "__main__":
    main()
