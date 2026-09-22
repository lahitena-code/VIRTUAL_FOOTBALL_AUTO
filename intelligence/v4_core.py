from __future__ import annotations

import math
from collections.abc import Mapping, Sequence


FULL_TOTAL_LINES = tuple(x + 0.5 for x in range(10))
EPS = 1e-12


class LadderValidationError(ValueError):
    """Raised when a totals ladder cannot represent a probability distribution."""


def is_executable_odds_pair(over_odds: float, under_odds: float) -> bool:
    """Return True only when both displayed prices are genuine decimal odds."""
    values = (float(over_odds), float(under_odds))
    return all(math.isfinite(value) and value > 1.0 for value in values)


def devig_two_way(over_odds: float, under_odds: float) -> dict[str, float]:
    """Return proportional de-vig probabilities and the displayed overround."""
    over_odds = float(over_odds)
    under_odds = float(under_odds)

    if not is_executable_odds_pair(over_odds, under_odds):
        raise LadderValidationError(
            "Executable decimal odds must be finite and exceed 1.0"
        )

    raw_over = 1.0 / over_odds
    raw_under = 1.0 / under_odds
    raw_sum = raw_over + raw_under

    return {
        "over": raw_over / raw_sum,
        "under": raw_under / raw_sum,
        "overround": raw_sum - 1.0,
    }


def validate_over_ladder(
    over_probabilities: Mapping[float, float],
    lines: Sequence[float] = FULL_TOTAL_LINES,
    *,
    tolerance: float = 1e-9,
) -> None:
    """Validate a complete, finite and monotonically decreasing Over ladder."""
    missing = [float(line) for line in lines if float(line) not in over_probabilities]
    if missing:
        raise LadderValidationError(f"Missing totals lines: {missing}")

    previous = None
    for line in lines:
        probability = float(over_probabilities[float(line)])
        if not math.isfinite(probability):
            raise LadderValidationError(f"Non-finite probability at {line}")
        if probability < -tolerance or probability > 1.0 + tolerance:
            raise LadderValidationError(
                f"Probability outside [0,1] at {line}: {probability}"
            )
        if previous is not None and probability > previous + tolerance:
            raise LadderValidationError(
                "Over ladder is not monotone: "
                f"P(O{line})={probability} exceeds previous={previous}"
            )
        previous = probability


def goal_buckets_from_over_ladder(
    over_probabilities: Mapping[float, float],
    lines: Sequence[float] = FULL_TOTAL_LINES,
    *,
    tolerance: float = 1e-9,
) -> dict[str, float]:
    """Convert P(total > line) for 0.5..9.5 into P(total=0..9,10+)."""
    validate_over_ladder(
        over_probabilities,
        lines,
        tolerance=tolerance,
    )

    ordered = [float(over_probabilities[float(line)]) for line in lines]
    buckets: dict[str, float] = {"0": 1.0 - ordered[0]}

    for goals in range(1, len(ordered)):
        buckets[str(goals)] = ordered[goals - 1] - ordered[goals]

    buckets[f"{len(ordered)}+"] = ordered[-1]

    for name, value in list(buckets.items()):
        if value < -tolerance:
            raise LadderValidationError(
                f"Negative goal bucket {name}: {value}"
            )
        buckets[name] = max(0.0, min(1.0, value))

    total = sum(buckets.values())
    if abs(total - 1.0) > max(tolerance * len(buckets), 1e-8):
        raise LadderValidationError(f"Goal buckets sum to {total}, not 1.0")

    # Remove tiny clipping drift while preserving non-negativity.
    last = f"{len(ordered)}+"
    buckets[last] += 1.0 - total
    return buckets


def expected_goals_from_buckets(
    buckets: Mapping[str, float],
    *,
    tail_representative: float = 10.5,
) -> float:
    """Return a bounded expectation; 10+ uses a documented representative value."""
    expectation = 0.0
    for name, probability in buckets.items():
        goals = tail_representative if name.endswith("+") else float(name)
        expectation += goals * float(probability)
    return expectation
