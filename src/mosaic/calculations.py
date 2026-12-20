"""Deterministic financial calculations used by MOSAIC.

The functions in this module deliberately avoid binary floating-point arithmetic.
Inputs must be :class:`~decimal.Decimal`, integers, or decimal strings; floats are
rejected so that a saved case produces the same result on every run.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, DecimalException, InvalidOperation, ROUND_FLOOR, localcontext
from types import MappingProxyType
from typing import Iterable, Mapping

from .domain import (
    DECIMAL_ARITHMETIC_PRECISION,
    MAX_SUPPORTED_DECIMAL_EXPONENT,
    MAX_SUPPORTED_SIGNIFICANT_DIGITS,
    decimal_is_in_supported_range,
    decimal_significant_digits,
)


NOT_CALCULATED = "NOT_CALCULATED"
CALCULATED = "CALCULATED"

DecimalInput = Decimal | int | str

# Keep every accepted input comfortably inside the range where subsequent
# multiplication, division, integer conversion, and JSON rendering are
# deterministic under Python's default Decimal context. This is intentionally
# far wider than any plausible financial input while rejecting pathological
# values such as 1e-5000 before they can trigger DivisionImpossible.
MAX_SUPPORTED_ADJUSTED_EXPONENT = MAX_SUPPORTED_DECIMAL_EXPONENT


class CalculationError(ValueError):
    """Raised when supplied calculation inputs are internally invalid."""


@dataclass(frozen=True, slots=True)
class PositionSizingResult:
    """Result of the risk-based long common-stock sizing calculation."""

    status: str
    shares: int | None = None
    risk_budget: Decimal | None = None
    effective_per_share_risk: Decimal | None = None
    risk_based_shares: int | None = None
    position_value: Decimal | None = None
    applied_share_caps: tuple[tuple[str, int], ...] = ()
    limiting_constraints: tuple[str, ...] = ()
    missing_inputs: tuple[str, ...] = ()

    @property
    def is_calculated(self) -> bool:
        return self.status == CALCULATED


@dataclass(frozen=True, slots=True)
class Scenario:
    """A mutually exclusive scenario and its decimal rate of return.

    ``probability`` is expressed from 0 to 1, and ``return_rate`` is a decimal
    return (for example, ``Decimal("0.25")`` means +25%).
    """

    name: str
    probability: DecimalInput
    return_rate: DecimalInput


@dataclass(frozen=True, slots=True)
class ScenarioExpectedReturn:
    """Validated probability total and probability-weighted expected return."""

    probability_total: Decimal
    expected_return: Decimal
    contributions: tuple[tuple[str, Decimal], ...]


# The canonical weights from MOSAIC section 10.2. Values are percentages.
CANONICAL_SCORE_WEIGHTS: Mapping[str, Decimal] = MappingProxyType(
    {
        "evidence_quality_and_completeness": Decimal("10"),
        "business_quality_and_competitive_position": Decimal("12"),
        "financial_quality_and_balance_sheet_durability": Decimal("15"),
        "management_and_capital_allocation": Decimal("8"),
        "valuation_and_market_expectations": Decimal("15"),
        "catalysts_and_path_to_recognition": Decimal("10"),
        "technical_setup_liquidity_and_timing": Decimal("12"),
        "sector_and_macro_alignment": Decimal("5"),
        "sentiment_and_positioning": Decimal("5"),
        "asymmetry_and_portfolio_fit": Decimal("8"),
    }
)


def _as_decimal(value: DecimalInput, *, field: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise CalculationError(
            f"{field} must be a Decimal, integer, or decimal string; floats are not accepted"
        )

    try:
        converted = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise CalculationError(f"{field} is not a valid decimal") from exc

    if not converted.is_finite():
        raise CalculationError(f"{field} must be finite")
    if not decimal_is_in_supported_range(converted):
        raise CalculationError(
            f"{field} magnitude exceeds the supported decimal calculation range"
        )
    if decimal_significant_digits(converted) > MAX_SUPPORTED_SIGNIFICANT_DIGITS:
        raise CalculationError(
            f"{field} exceeds the supported {MAX_SUPPORTED_SIGNIFICANT_DIGITS} "
            "significant digits"
        )
    return converted


def _floor_nonnegative(value: Decimal) -> int:
    """Return the mathematical floor for a known non-negative Decimal."""

    try:
        return int(value.to_integral_value(rounding=ROUND_FLOOR))
    except (DecimalException, OverflowError, ValueError) as exc:
        raise CalculationError(
            "calculated share count exceeds the supported arithmetic range"
        ) from exc


def calculate_long_common_stock_size(
    *,
    portfolio_equity: DecimalInput | None,
    approved_risk_percentage: DecimalInput | None,
    entry_price: DecimalInput | None,
    stop_price: DecimalInput | None,
    estimated_per_share_slippage_and_fees: DecimalInput = Decimal("0"),
    maximum_position_percentage: DecimalInput | None = None,
    share_caps: Mapping[str, int] | None = None,
) -> PositionSizingResult:
    """Size a long common-stock position using MOSAIC's risk formula.

    Required values that are unknown yield ``NOT_CALCULATED`` rather than a
    guessed position. ``maximum_position_percentage`` and named ``share_caps``
    implement deterministic caps such as liquidity, gap risk, or sector limits.
    The lowest cap wins. Percentage inputs are decimal rates from 0 to 1 (for
    example, ``Decimal("0.01")`` is 1%); user-facing percentage points should be
    divided by 100 at the application boundary.
    """

    required = {
        "portfolio_equity": portfolio_equity,
        "approved_risk_percentage": approved_risk_percentage,
        "entry_price": entry_price,
        "stop_price": stop_price,
    }
    missing = tuple(name for name, value in required.items() if value is None)
    if missing:
        return PositionSizingResult(status=NOT_CALCULATED, missing_inputs=missing)

    # The missing-input return above narrows these values at runtime. Keeping the
    # conversion explicit also produces field-specific validation errors.
    equity = _as_decimal(portfolio_equity, field="portfolio_equity")  # type: ignore[arg-type]
    risk_percentage = _as_decimal(
        approved_risk_percentage, field="approved_risk_percentage"  # type: ignore[arg-type]
    )
    entry = _as_decimal(entry_price, field="entry_price")  # type: ignore[arg-type]
    stop = _as_decimal(stop_price, field="stop_price")  # type: ignore[arg-type]
    costs = _as_decimal(
        estimated_per_share_slippage_and_fees,
        field="estimated_per_share_slippage_and_fees",
    )

    if equity <= 0:
        raise CalculationError("portfolio_equity must be greater than zero")
    if not Decimal("0") <= risk_percentage <= Decimal("1"):
        raise CalculationError("approved_risk_percentage must be between 0 and 1")
    if entry <= 0:
        raise CalculationError("entry_price must be greater than zero")
    if stop < 0:
        raise CalculationError("stop_price cannot be negative")
    if stop >= entry:
        raise CalculationError("stop_price must be below entry_price for a long position")
    if costs < 0:
        raise CalculationError("estimated_per_share_slippage_and_fees cannot be negative")

    caps: dict[str, int] = {}
    maximum_percentage: Decimal | None = None
    if maximum_position_percentage is not None:
        maximum_percentage = _as_decimal(
            maximum_position_percentage, field="maximum_position_percentage"
        )
        if not Decimal("0") <= maximum_percentage <= Decimal("1"):
            raise CalculationError(
                "maximum_position_percentage must be between 0 and 1"
            )
    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            risk_budget = equity * risk_percentage
            effective_per_share_risk = entry - stop + costs
            risk_based_shares = _floor_nonnegative(
                risk_budget / effective_per_share_risk
            )
            if maximum_percentage is not None:
                caps["maximum_position_percentage"] = _floor_nonnegative(
                    (equity * maximum_percentage) / entry
                )
    except DecimalException as exc:
        raise CalculationError(
            "position sizing inputs exceed the supported arithmetic range"
        ) from exc

    if share_caps is not None:
        for name, cap in share_caps.items():
            if not isinstance(name, str) or not name.strip():
                raise CalculationError("share cap names must be non-empty strings")
            if isinstance(cap, bool) or not isinstance(cap, int) or cap < 0:
                raise CalculationError(f"share cap {name!r} must be a non-negative integer")
            if name == "risk_budget":
                raise CalculationError("share cap name 'risk_budget' is reserved")
            if name in caps:
                raise CalculationError(f"duplicate share cap name: {name!r}")
            caps[name] = cap

    all_limits = {"risk_budget": risk_based_shares, **caps}
    shares = min(all_limits.values())
    limiting_constraints = tuple(
        sorted(name for name, limit in all_limits.items() if limit == shares)
    )
    ordered_caps = tuple(sorted(caps.items()))
    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            position_value = entry * shares
    except DecimalException as exc:
        raise CalculationError(
            "position value exceeds the supported arithmetic range"
        ) from exc

    return PositionSizingResult(
        status=CALCULATED,
        shares=shares,
        risk_budget=risk_budget,
        effective_per_share_risk=effective_per_share_risk,
        risk_based_shares=risk_based_shares,
        position_value=position_value,
        applied_share_caps=ordered_caps,
        limiting_constraints=limiting_constraints,
    )


def evaluate_scenario_expected_return(
    scenarios: Iterable[Scenario],
    *,
    probability_scale: DecimalInput = Decimal("1"),
) -> ScenarioExpectedReturn:
    """Validate exhaustive scenarios and calculate their expected return.

    Scenarios must be non-empty, uniquely named, mutually exclusive, and have
    probabilities that sum exactly to ``probability_scale``. The default scale
    is 1; pass 100 when consuming percentage-point probabilities from a stored
    case. A long common stock cannot return less than -100%, so such scenario
    returns are rejected.
    """

    items = tuple(scenarios)
    if not items:
        raise CalculationError("at least one scenario is required")

    scale = _as_decimal(probability_scale, field="probability_scale")
    if scale <= 0:
        raise CalculationError("probability_scale must be greater than zero")

    seen_names: set[str] = set()
    probability_total = Decimal("0")
    expected_return = Decimal("0")
    contributions: list[tuple[str, Decimal]] = []

    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            for index, scenario in enumerate(items):
                if not isinstance(scenario, Scenario):
                    raise CalculationError(
                        f"scenario at index {index} must be a Scenario"
                    )
                name = scenario.name.strip() if isinstance(scenario.name, str) else ""
                if not name:
                    raise CalculationError(
                        f"scenario at index {index} must have a non-empty name"
                    )
                if name in seen_names:
                    raise CalculationError(f"duplicate scenario name: {name!r}")
                seen_names.add(name)

                probability = _as_decimal(
                    scenario.probability, field=f"{name}.probability"
                )
                return_rate = _as_decimal(
                    scenario.return_rate, field=f"{name}.return_rate"
                )
                if not Decimal("0") <= probability <= scale:
                    raise CalculationError(
                        f"{name}.probability must be between 0 and {scale}"
                    )
                if return_rate < Decimal("-1"):
                    raise CalculationError(f"{name}.return_rate cannot be less than -1")

                contribution = (probability / scale) * return_rate
                probability_total += probability
                expected_return += contribution
                contributions.append((name, contribution))
    except DecimalException as exc:
        raise CalculationError(
            "scenario inputs exceed the supported arithmetic range"
        ) from exc

    if probability_total != scale:
        raise CalculationError(
            "scenario probabilities must sum exactly to "
            f"{scale}; got {probability_total}"
        )

    return ScenarioExpectedReturn(
        probability_total=probability_total,
        expected_return=expected_return,
        contributions=tuple(contributions),
    )


def calculate_expected_return(
    scenarios: Iterable[Scenario],
    *,
    probability_scale: DecimalInput = Decimal("1"),
) -> Decimal:
    """Return only the expected-return value for validated scenarios."""

    return evaluate_scenario_expected_return(
        scenarios, probability_scale=probability_scale
    ).expected_return


def calculate_weighted_score(
    category_scores: Mapping[str, DecimalInput],
    *,
    weights: Mapping[str, DecimalInput] = CANONICAL_SCORE_WEIGHTS,
) -> Decimal:
    """Return a normalized score from 0 to 100.

    Each category score is from 0 to 10. Weights may use percentages, fractions,
    or any other common positive scale because the result is normalized by the
    sum of weights. For the canonical percentage weights this is equivalent to
    ``sum(score * weight) / 10``.
    """

    if not weights:
        raise CalculationError("at least one category weight is required")

    score_keys = set(category_scores)
    weight_keys = set(weights)
    missing = sorted(weight_keys - score_keys)
    extra = sorted(score_keys - weight_keys)
    if missing or extra:
        details: list[str] = []
        if missing:
            details.append(f"missing categories: {', '.join(missing)}")
        if extra:
            details.append(f"unexpected categories: {', '.join(extra)}")
        raise CalculationError("; ".join(details))

    weighted_sum = Decimal("0")
    total_weight = Decimal("0")
    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            for name, raw_weight in weights.items():
                weight = _as_decimal(raw_weight, field=f"{name}.weight")
                score = _as_decimal(category_scores[name], field=f"{name}.score")
                if weight <= 0:
                    raise CalculationError(f"{name}.weight must be greater than zero")
                if not Decimal("0") <= score <= Decimal("10"):
                    raise CalculationError(f"{name}.score must be between 0 and 10")
                weighted_sum += score * weight
                total_weight += weight

            # Weighted average on a 0-10 scale, converted to the required 0-100.
            return (weighted_sum / total_weight) * Decimal("10")
    except DecimalException as exc:
        raise CalculationError(
            "score inputs exceed the supported arithmetic range"
        ) from exc
