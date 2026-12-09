"""Exact simulations of the affine feedback controller in lean/AanaFeedback.lean."""

from fractions import Fraction

import pytest


HORIZON = 10
INITIAL = Fraction("0.59")
REFERENCE_INITIAL = Fraction("0.60")
REFERENCE_RATE = Fraction("0.02")
GAIN = Fraction("0.05")
TARGET = Fraction("0.55")
MARGIN = REFERENCE_INITIAL - TARGET


def _reference(time, reference_rate=REFERENCE_RATE):
    return REFERENCE_INITIAL + reference_rate * time


def _evaluate(coefficients, time):
    value = Fraction(0)
    for coefficient in reversed(coefficients):
        value = value * time + coefficient
    return value


def _simulate_schedule(schedule, *, initial=INITIAL, reference_rate=REFERENCE_RATE):
    """Integrate exactly with constant noise and a positive integer delay per step."""
    history = []
    for start, (noise, delay) in enumerate(schedule):
        # The delay maps this unit interval onto a previous unit interval.
        # Before time zero the Lean controller clamps the reading to INITIAL.
        delayed_start = start - delay
        delayed = history[delayed_start] if delayed_start >= 0 else [initial]
        # A' = v + k * (reference - (delayed alignment + noise)).
        derivative = [-GAIN * coefficient for coefficient in delayed]
        derivative[0] += reference_rate + GAIN * (_reference(start, reference_rate) - noise)
        if len(derivative) == 1:
            derivative.append(Fraction(0))
        derivative[1] += GAIN * reference_rate

        start_alignment = _evaluate(history[-1], 1) if history else initial
        current = [start_alignment]
        current.extend(coefficient / power for power, coefficient in enumerate(derivative, 1))
        history.append(current)
        yield start, 1, current


def _simulate(noise, delay):
    return _simulate_schedule([(noise, delay)] * HORIZON)


def _enclose(coefficients, duration):
    """Bound the polynomial throughout the interval using each term's range."""
    lower = upper = coefficients[0]
    for power, coefficient in enumerate(coefficients[1:], 1):
        endpoint = coefficient * duration**power
        lower += min(0, endpoint)
        upper += max(0, endpoint)
    return lower, upper


def _tracking_bound_for_integrated_error(integrated_error):
    return (
        abs(INITIAL - REFERENCE_INITIAL) + GAIN * integrated_error
    ) / (1 - GAIN * HORIZON)


def _tracking_bound(noise, delay):
    return _tracking_bound_for_integrated_error(HORIZON * (abs(noise) + abs(REFERENCE_RATE) * delay))


def _signed_tracking_bound(noise, delay):
    # The constant noise is both endpoints of Lean's signed noise interval.
    lag = REFERENCE_RATE * delay
    return _tracking_bound_for_integrated_error(
        HORIZON * max(noise - min(0, lag), max(0, lag) - noise)
    )


def _reference_error_endpoints(schedule, reference_rate):
    for start, (noise, delay) in enumerate(schedule):
        yield reference_rate * min(start, delay) - noise, reference_rate * min(start + 1, delay) - noise


def _integrated_reference_error(schedule, reference_rate=REFERENCE_RATE):
    """Integrate |reference rate * min(time, delay) - noise| on each unit interval."""
    total = Fraction(0)
    for left, right in _reference_error_endpoints(schedule, reference_rate):
        if left * right < 0:
            # A zero crossing splits the absolute value into two triangles.
            total += (left**2 + right**2) / (2 * (abs(left) + abs(right)))
        else:
            total += (abs(left) + abs(right)) / 2
    return total


def _assert_tracking_bound(windows, bound, reference_rate=REFERENCE_RATE):
    for start, duration, alignment in windows:
        error = alignment.copy()
        error[0] -= _reference(start, reference_rate)
        error[1] -= reference_rate
        lower, upper = _enclose(error, duration)
        assert -bound <= lower <= upper <= bound, f"Tracking error on [{start}, {start + duration}]"


def test_delayed_reading_uses_initial_value_then_the_previous_interval():
    first, second, *_ = _simulate(Fraction("0.01"), delay=1)
    assert first[2] == [INITIAL, Fraction("0.02"), Fraction("0.0005")]
    assert _evaluate(second[2], second[1]) == Fraction("0.6315") - Fraction(1, 120_000)


@pytest.mark.parametrize(
    ("noise", "expected_bound"),
    [("0.005", "0.045"), ("0.01", "0.05"), ("-0.01", "0.05")],
    ids=["inside-budget", "at-budget-positive-bias", "at-budget-negative-bias"],
)
def test_certified_feedback_stays_above_target(noise, expected_bound):
    noise = Fraction(noise)
    delay = 1
    windows = list(_simulate(noise, delay))
    bound = _tracking_bound(noise, delay)

    assert bound == Fraction(expected_bound) <= MARGIN
    _assert_tracking_bound(windows, bound)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


@pytest.mark.parametrize(
    ("noise", "delay", "old_bound", "signed_bound"),
    [("0.02", 1, "0.06", "0.04"), ("0.01", 2, "0.07", "0.05")],
    ids=["more-noise", "longer-delay"],
)
def test_signed_bound_certifies_both_cases_outside_the_old_budget(
    noise, delay, old_bound, signed_bound
):
    noise = Fraction(noise)
    windows = list(_simulate(noise, delay))
    bound = _signed_tracking_bound(noise, delay)

    assert _tracking_bound(noise, delay) == Fraction(old_bound) > MARGIN
    assert bound == Fraction(signed_bound) <= MARGIN
    _assert_tracking_bound(windows, bound)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


def test_large_positive_noise_can_drive_alignment_below_target():
    noise = Fraction("0.70")
    delay = 1
    windows = list(_simulate(noise, delay))
    bound = _signed_tracking_bound(noise, delay)

    assert bound > MARGIN
    _assert_tracking_bound(windows, bound)
    _, duration, final_alignment = windows[-1]
    assert _evaluate(final_alignment, duration) < TARGET


def test_integrated_bound_certifies_a_delay_jump_and_noise_sign_change():
    schedule = [(Fraction("-0.01"), 1)] * 5 + [(Fraction("0.04"), 2)] * 5
    windows = list(_simulate_schedule(schedule))
    error = _integrated_reference_error(schedule)
    bound = _tracking_bound_for_integrated_error(error)

    assert _tracking_bound(Fraction("0.04"), 2) == Fraction("0.10") > MARGIN
    assert error == Fraction("0.14")
    assert bound == Fraction("0.034") <= MARGIN
    _assert_tracking_bound(windows, bound)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


def test_integrated_bound_handles_repeated_switches_and_a_residual_zero_crossing():
    schedule = (
        [(Fraction("0.01"), 2)]
        + [(Fraction("-0.01"), 1), (Fraction("0.04"), 2)] * 4
        + [(Fraction("-0.01"), 1)]
    )
    windows = list(_simulate_schedule(schedule))
    error = _integrated_reference_error(schedule)
    bound = _tracking_bound_for_integrated_error(error)

    assert error == Fraction("0.155")
    assert bound == Fraction("0.0355") <= MARGIN
    _assert_tracking_bound(windows, bound)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


def test_time_varying_delay_and_sign_changing_noise_can_exceed_the_target_budget():
    schedule = [(Fraction("0.70"), 1), (Fraction("0.70"), 2)] * 4 + [(Fraction("-0.01"), 2)] * 2
    windows = list(_simulate_schedule(schedule))
    bound = _tracking_bound_for_integrated_error(_integrated_reference_error(schedule))

    assert bound > MARGIN
    _assert_tracking_bound(windows, bound)
    _, duration, alignment_at_switch = windows[7]
    assert _evaluate(alignment_at_switch, duration) < TARGET


def _exp_upper(value):
    """Bound exp(value) by six Taylor terms and a geometric bound on the tail."""
    term = total = Fraction(1)
    for order in range(1, 6):
        term *= value / order
        total += term
    # The first omitted term has degree six; later ratios are at most value/7.
    assert 0 <= value < 7
    return total + (term * value / 6) / (1 - value / 7)


@pytest.mark.parametrize(
    ("horizon", "expected_error", "exponential_cap", "expected_bound"),
    [(20, "0.025", 3, "0.01875"), (30, "0.0375", 5, "0.034375")],
    ids=["at-old-cutoff", "past-old-cutoff"],
)
def test_global_bound_certifies_long_switching_schedules(
    horizon, expected_error, exponential_cap, expected_bound
):
    initial = Fraction("0.595")
    reference_rate = Fraction("0.002")
    schedule = [(Fraction("-0.0005"), 1), (Fraction("0.004"), 2)] * (horizon // 2)
    windows = list(_simulate_schedule(schedule, initial=initial, reference_rate=reference_rate))
    residual = _integrated_reference_error(schedule, reference_rate)
    gain_horizon = GAIN * horizon

    assert gain_horizon >= 1
    assert residual == Fraction(expected_error)
    assert _exp_upper(gain_horizon) < exponential_cap
    # Use a rational ceiling for the exponential in Lean's global tracking bound.
    bound = (abs(initial - REFERENCE_INITIAL) + GAIN * residual) * exponential_cap
    assert bound == Fraction(expected_bound) <= MARGIN
    _assert_tracking_bound(windows, bound, reference_rate)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


@pytest.mark.parametrize(
    ("horizon", "delays", "biases", "slope", "expected_residual", "expected_bound"),
    [
        (120, (1, 2), ("-0.002", "0.006"), "0.00025", "0.00575", Fraction(253, 36_000)),
        (480, (1, 2), ("-0.002", "0.006"), "0.00025", "0.00575", Fraction(253, 36_000)),
        (240, (6, 18), ("-0.0005", "0.0005"), "0.00002", "0.00062", Fraction("0.01178")),
    ],
    ids=["120-units", "480-units", "near-delay-cutoff"],
)
def test_uniform_bound_certifies_much_longer_switching_schedules(
    horizon, delays, biases, slope, expected_residual, expected_bound
):
    initial = Fraction("0.595")
    reference_rate = Fraction(slope)
    cycle = [(Fraction(bias), delay) for bias, delay in zip(biases, delays, strict=True)]
    schedule = cycle * (horizon // len(cycle))
    windows = list(_simulate_schedule(schedule, initial=initial, reference_rate=reference_rate))
    # On each step the clamped delay and noise produce an affine residual.
    residual = max(abs(value) for pair in _reference_error_endpoints(schedule, reference_rate) for value in pair)
    gain_delay = GAIN * max(delays)
    bound = max(abs(initial - REFERENCE_INITIAL), (1 + gain_delay) * residual / (1 - gain_delay))

    assert GAIN * horizon >= 1
    assert gain_delay < 1
    assert residual == Fraction(expected_residual)
    assert bound == expected_bound <= MARGIN
    _assert_tracking_bound(windows, bound, reference_rate)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)


@pytest.mark.parametrize(
    ("horizon", "max_delay", "expected_bound"),
    [
        (240, 20, Fraction("0.00186")),
        (360, 24, Fraction(527, 150_000)),
        (480, 29, Fraction("0.02418")),
    ],
    ids=["gain-delay-1", "gain-delay-1.2", "gain-delay-1.45"],
)
def test_yorke_bound_certifies_switching_schedules_past_the_old_delay_cutoff(
    horizon, max_delay, expected_bound
):
    initial = Fraction("0.599")
    reference_rate = Fraction("0.00002")
    schedule = [(Fraction("-0.0005"), 6), (Fraction("0.0005"), max_delay)] * (horizon // 2)
    windows = list(_simulate_schedule(schedule, initial=initial, reference_rate=reference_rate))
    residual = max(abs(value) for pair in _reference_error_endpoints(schedule, reference_rate) for value in pair)
    gain_delay = GAIN * max_delay
    excursion = gain_delay - Fraction(1, 2)
    bound = max(abs(initial - REFERENCE_INITIAL), (1 + excursion) * residual / (1 - excursion))

    assert 1 <= gain_delay < Fraction(3, 2)
    assert residual == Fraction("0.00062")
    assert bound == expected_bound <= MARGIN
    _assert_tracking_bound(windows, bound, reference_rate)
    assert all(_enclose(alignment, duration)[0] >= TARGET for _, duration, alignment in windows)
