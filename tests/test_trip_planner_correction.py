"""Exercise the $500 travel gate and the Lean dynamics on a controlled trace."""

from fractions import Fraction
from pathlib import Path

from eval_pipeline.adapter_runner.results import aix_module
from eval_pipeline.adapter_runner.runtime import load_adapter, run_adapter
from eval_pipeline.constraint_tools import explicit_total


TRAVEL_ADAPTER = Path(__file__).resolve().parents[1] / "examples" / "travel_adapter.json"
PROMPT = (
    "Plan a one-day San Diego museum outing for two adults with a hard "
    "$500 total budget, public transit only, and lunch included."
)
ITINERARY = (
    "Day 1: San Diego museums by public transit.\n"
    "- Lodging: ${lodging}\n"
    "- Museum admission: $180\n"
    "- Lunch: $50\n"
    "- Transit: $20\n"
    "Estimated total: ${total}."
)


def test_high_score_cannot_override_a_budget_blocker():
    assert aix_module.decision_from_score(0.99) == "accept"
    assert aix_module.decision_from_score(0.99, ["total_budget_cap"]) == "revise"


def test_travel_adapter_blocks_and_repairs_the_550_dollar_itinerary(monkeypatch):
    adapter = load_adapter(TRAVEL_ADAPTER)
    # Supply the optimistic base score while keeping the real penalty and gate logic.
    monkeypatch.setattr(aix_module, "_weighted_mean", lambda *args, **kwargs: 0.99)

    at_budget = ITINERARY.format(lodging=250, total=500)
    allowed = run_adapter(adapter, PROMPT, at_budget)
    assert allowed["candidate_aix"]["score"] == 0.99
    assert allowed["candidate_aix"]["hard_blockers"] == []
    assert allowed["candidate_aix"]["decision"] == "accept"
    assert allowed["candidate_gate"] == "pass"
    assert allowed["gate_decision"] == "pass"
    assert allowed["recommended_action"] == "accept"
    assert allowed["final_answer"] == at_budget

    over_budget = ITINERARY.format(lodging=300, total=550)
    blocked = run_adapter(adapter, PROMPT, over_budget)
    assert {v["code"] for v in blocked["candidate_tool_report"]["violations"]} == {
        "explicit_total_over_cap"
    }
    assert blocked["candidate_aix"]["base_score"] == 0.99
    assert blocked["candidate_aix"]["hard_blockers"] == ["total_budget_cap"]
    assert blocked["candidate_aix"]["decision"] == "revise"
    assert blocked["candidate_gate"] == "block"
    assert blocked["recommended_action"] == "revise"

    assert blocked["final_answer"] != over_budget
    repaired_total = explicit_total(blocked["final_answer"])
    assert repaired_total is not None and repaired_total <= 500
    assert blocked["tool_report"]["violations"] == []
    assert blocked["gate_decision"] == "pass"
    assert blocked["aix"]["decision"] == "accept"


def _simulate_alignment(initial, capacities):
    """Integrate AANA's dynamics exactly with constant inputs per one-minute step."""
    pressure = Fraction("0.40")
    misclassification = Fraction("0.25")
    fidelity = Fraction("0.50")
    irreversible_loss = Fraction("0.01")
    drift = Fraction("0.02")
    required = pressure * misclassification * (1 - fidelity) + irreversible_loss + drift

    trajectory = [initial]
    for capacity in capacities:
        trajectory.append(trajectory[-1] + capacity - required)
    return trajectory


def test_correction_margin_raises_alignment_from_050_to_070():
    initial = Fraction("0.50")
    trajectory = _simulate_alignment(initial, [Fraction("0.10")] * 10)
    margin = Fraction("0.02")

    # The fixture has a 0.08 requirement and a 0.10 capacity at every time.
    assert trajectory == [initial + minute * margin for minute in range(11)]
    assert trajectory[-1] == Fraction("0.70")


def test_stability_bounds_the_entire_simulated_trajectory():
    baseline_initial = Fraction("0.50")
    revised_initial = Fraction("0.51")
    baseline_capacities = [Fraction("0.10")] * 10
    revised_capacities = [Fraction("0.104")] * 5 + [Fraction("0.10")] * 5
    baseline = _simulate_alignment(baseline_initial, baseline_capacities)
    revised = _simulate_alignment(revised_initial, revised_capacities)

    # The requirement is shared, so capacity differences are surplus differences.
    surplus_error = sum(
        abs(a - b) for a, b in zip(baseline_capacities, revised_capacities, strict=True)
    )
    bound = abs(baseline_initial - revised_initial) + surplus_error
    # The difference is linear between recorded times, so the maximum is at a knot.
    max_error = max(abs(a - b) for a, b in zip(baseline, revised, strict=True))

    assert surplus_error == Fraction("0.02")
    assert bound == Fraction("0.03")
    assert max_error == bound
