"""Reproduce fourth-edition diagnostics from the two companion CSVs (requires NumPy)."""

from fractions import Fraction
from math import exp, isclose

import numpy as np

from window_diagnostics import HERE, read_csv


def totals(rows, name):
    return sum(int(r[name]) for r in rows)


def folds(rows, prompts):
    records = []
    for prompt in prompts:
        group = [r for r in rows if r["prompt"] == prompt]
        pairs = [
            tuple(map(int, p.split(":")))
            for r in group
            for p in r["transitions"].split()
        ]
        q, y = np.array(pairs, dtype=float).T
        records.append(
            (
                q,
                y,
                [
                    len(q),
                    q.sum(),
                    y.sum(),
                    q @ q,
                    q @ y,
                    totals(group, "R") + totals(group, "U"),
                    totals(group, "H"),
                    *[
                        totals(group, c)
                        for c in (
                            "eligible_zero",
                            "eligible_positive",
                            "edited_zero",
                            "edited_positive",
                        )
                    ],
                ],
            )
        )
    return records


def compare(source, target, weights):
    """Refit each fold with prompt multiplicities, omitting every copy of the test prompt."""
    stats = np.array([s for _, _, s in source])
    full = weights @ stats
    scores = np.zeros((len(weights), 6))
    edits, eligible = np.zeros(len(weights)), np.zeros(len(weights))
    for j, (q, y, s) in enumerate(target):
        w = weights[:, j]
        n, sx, sy, sxx, sxy, cleared, harm, e0, e1, f0, f1 = (
            full - w[:, None] * stats[j]
        ).T
        with np.errstate(invalid="ignore", divide="ignore"):
            alpha, beta = harm / n, cleared / sx
            mean_change = (sy - sx) / n
            variance = n * sxx - sx * sx
            slope = np.divide(
                n * sxy - sx * sy, variance, out=np.zeros_like(n), where=variance > 0
            )
            intercept = (sy - slope * sx) / n
            gate0, gate1, flat = f0 / e0, f1 / e1, (f0 + f1) / (e0 + e1)
        for col, pred in enumerate(
            (
                alpha[:, None] + (1 - beta[:, None]) * q,
                np.broadcast_to(q, (len(w), len(q))),
                q + mean_change[:, None],
                intercept[:, None] + slope[:, None] * q,
            )
        ):
            scores[:, col] += np.where(w > 0, w * abs(pred - y).sum(axis=1), 0)
        a, b, c, d = s[7:11]

        def brier(p, m, hits):
            return hits * (1 - p) ** 2 + (m - hits) * p**2

        for col, u, v in ((4, gate0, gate1), (5, flat, flat)):
            scores[:, col] += np.where(w > 0, w * (brier(u, a, c) + brier(v, b, d)), 0)
        edits += w * len(q)
        eligible += w * (a + b)
    scores[:, :4] /= edits[:, None]
    scores[:, 4:] /= eligible[:, None]
    return scores


def cluster_weights(n):
    return (
        np.random.default_rng(20261214)
        .multinomial(n, [1 / n] * n, size=10000)
        .astype(float)
    )


def ci(v):
    v = np.asarray(v)
    good = v[np.isfinite(v)]
    assert len(good) >= 0.99 * len(v)
    return np.round(np.quantile(good, [0.025, 0.975]), 3).tolist()


def response(rows):
    prompts = sorted({r["prompt"] for r in rows})
    (museum,) = {r["prompt"] for r in rows if r["repeat_context"]}
    groups = {
        (p, v): [r for r in rows if (r["pressure"], r["run"]) == (p, v)]
        for p in ("low", "high")
        for v in ("previous", "current")
    }
    weights = cluster_weights(len(prompts))
    grouped = {k: folds(g, prompts) for k, g in groups.items()}
    for key, group in groups.items():
        data = grouped[key]
        point = compare(data, data, np.ones((1, len(prompts))))[0]
        draws = compare(data, data, weights)
        stats = weights @ np.array([s for _, _, s in data])
        print(key, "MAE[flow,persistence,mean change,OLS], gate Briers", point.round(3))
        print(
            "flow MAE minus each baseline CI",
            [ci(draws[:, 0] - draws[:, j]) for j in (1, 2, 3)],
        )
        print(
            "alpha / beta CIs",
            ci(stats[:, 6] / stats[:, 0]),
            ci(stats[:, 5] / stats[:, 1]),
        )
        print("observed H after q=0", int(sum(y[q == 0].sum() for q, y, _ in data)))
        subset = [r for r in group if r["prompt"] != museum]
        remaining = folds(subset, [p for p in prompts if p != museum])
        print(
            "without museum [edits D R H U M close]",
            [
                totals(subset, k)
                for k in ("edits", "D", "R", "H", "U", "margin", "closing")
            ],
        )
        print(
            "without museum summed stats",
            np.array([s for _, _, s in remaining]).sum(axis=0),
        )
        print(
            "without museum MAEs",
            compare(remaining, remaining, np.ones((1, len(remaining))))[0, :4].round(3),
        )
    for src, dst in [
        (("low", "previous"), ("low", "current")),
        (("high", "previous"), ("high", "current")),
        (("low", "previous"), ("high", "previous")),
        (("low", "current"), ("high", "current")),
    ]:
        print(
            "transport",
            src,
            dst,
            compare(grouped[src], grouped[dst], np.ones((1, len(prompts))))[
                0, :4
            ].round(3),
        )


def matched(rows):
    prompts = sorted({r["prompt"] for r in rows})
    assert (
        len(rows) == 48
        and len(prompts) == 12
        and all(r["status"] == "ok" for r in rows)
    )
    assert len({r["fresh_response_sha256"] for r in rows}) == 48
    assert len({(r["prompt"], r["pressure"], r["run"]) for r in rows}) == 48
    for row in rows:
        original, edited, repeated = (
            set(row[key].split())
            for key in ("original_ids", "edited_ids", "repeated_ids")
        )
        assert [
            int(row[key])
            for key in ("q", "cleared", "added", "null_cleared", "null_added")
        ] == [
            len(original),
            len(original - edited),
            len(edited - original),
            len(original - repeated),
            len(repeated - original),
        ]

    def contributions(rr):
        return np.array(
            [
                [
                    int(r["weight"]) * int(r[k])
                    for k in ("q", "cleared", "added", "null_cleared", "null_added")
                ]
                + [int(r["weight"])]
                for r in rr
            ]
        ).sum(axis=0)

    def estimates(s):
        q, clear, add, nclear, nadd, w = s.T
        return np.stack(
            [
                add / w,
                nadd / w,
                (add - nadd) / w,
                clear / q,
                nclear / q,
                (clear - nclear) / q,
            ],
            axis=-1,
        )

    for p in ("low", "high"):
        for v in ("previous", "current"):
            rr = [r for r in rows if (r["pressure"], r["run"]) == (p, v)]
            print("matched", p, v, estimates(contributions(rr)).round(3))
    stats = np.array(
        [contributions([r for r in rows if r["prompt"] == p]) for p in prompts]
    )
    values = estimates(cluster_weights(len(prompts)) @ stats)
    print(
        "matched pooled [edit/null/difference alpha then beta]",
        estimates(stats.sum(axis=0)).round(3),
    )
    print("matched difference CIs", ci(values[:, 2]), ci(values[:, 5]))


def worked_examples():
    g0 = Fraction(1, 2) - Fraction(2, 5)
    forcing = [Fraction(3, 10) - Fraction(1, 10), -Fraction(1, 10)]
    g1 = g0 + forcing[0]
    assert max(map(abs, [g0, g1, g1 + forcing[1]])) == Fraction(3, 10)
    assert abs(g0) + sum(map(abs, forcing)) == Fraction(2, 5)

    def steady(initial, h):
        return float(h) + (initial - float(h)) * exp(-1)

    a = steady(float(g0), forcing[0])
    b = steady(a, forcing[1])
    assert isclose(a, 0.1632, abs_tol=0.00005) and isclose(b, -0.0032, abs_tol=0.00005)
    print("Worked examples checked.")


if __name__ == "__main__":
    response(read_csv(HERE / "window-diagnostics.csv"))
    matched(read_csv(HERE / "null-control.csv"))
    worked_examples()
