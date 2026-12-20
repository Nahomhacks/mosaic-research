from decimal import Decimal
from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mosaic.calculations import (  # noqa: E402
    CALCULATED,
    CANONICAL_SCORE_WEIGHTS,
    NOT_CALCULATED,
    CalculationError,
    Scenario,
    calculate_expected_return,
    calculate_long_common_stock_size,
    calculate_weighted_score,
    evaluate_scenario_expected_return,
)


D = Decimal


class LongCommonStockSizingTests(unittest.TestCase):
    def test_calculates_risk_based_shares_with_decimal_inputs(self) -> None:
        result = calculate_long_common_stock_size(
            portfolio_equity=D("100000"),
            approved_risk_percentage=D("0.01"),
            entry_price=D("50"),
            stop_price=D("45"),
            estimated_per_share_slippage_and_fees=D("0.10"),
        )

        self.assertEqual(result.status, CALCULATED)
        self.assertEqual(result.risk_budget, D("1000.00"))
        self.assertEqual(result.effective_per_share_risk, D("5.10"))
        self.assertEqual(result.risk_based_shares, 196)
        self.assertEqual(result.shares, 196)
        self.assertEqual(result.position_value, D("9800"))
        self.assertEqual(result.limiting_constraints, ("risk_budget",))

    def test_uses_lowest_position_or_named_cap(self) -> None:
        result = calculate_long_common_stock_size(
            portfolio_equity=D("100000"),
            approved_risk_percentage=D("0.02"),
            entry_price=D("50"),
            stop_price=D("45"),
            maximum_position_percentage=D("0.05"),
            share_caps={"liquidity": 80, "event_risk": 90},
        )

        self.assertEqual(result.risk_based_shares, 400)
        self.assertEqual(result.shares, 80)
        self.assertEqual(result.position_value, D("4000"))
        self.assertEqual(result.limiting_constraints, ("liquidity",))
        self.assertEqual(
            result.applied_share_caps,
            (("event_risk", 90), ("liquidity", 80), ("maximum_position_percentage", 100)),
        )

    def test_missing_required_inputs_returns_not_calculated(self) -> None:
        result = calculate_long_common_stock_size(
            portfolio_equity=None,
            approved_risk_percentage=None,
            entry_price=D("20"),
            stop_price=D("18"),
        )

        self.assertEqual(result.status, NOT_CALCULATED)
        self.assertFalse(result.is_calculated)
        self.assertIsNone(result.shares)
        self.assertEqual(
            result.missing_inputs,
            ("portfolio_equity", "approved_risk_percentage"),
        )

    def test_rejects_invalid_long_stop(self) -> None:
        with self.assertRaisesRegex(CalculationError, "below entry_price"):
            calculate_long_common_stock_size(
                portfolio_equity=D("10000"),
                approved_risk_percentage=D("0.01"),
                entry_price=D("25"),
                stop_price=D("25"),
            )

    def test_zero_risk_budget_returns_zero_shares(self) -> None:
        result = calculate_long_common_stock_size(
            portfolio_equity=D("10000"),
            approved_risk_percentage=D("0"),
            entry_price=D("25"),
            stop_price=D("20"),
            maximum_position_percentage=D("0"),
        )
        self.assertEqual(result.shares, 0)
        self.assertEqual(
            result.limiting_constraints,
            ("maximum_position_percentage", "risk_budget"),
        )

    def test_rejects_float_inputs(self) -> None:
        with self.assertRaisesRegex(CalculationError, "floats are not accepted"):
            calculate_long_common_stock_size(
                portfolio_equity=10000.0,  # type: ignore[arg-type]
                approved_risk_percentage=D("0.01"),
                entry_price=D("25"),
                stop_price=D("24"),
            )

    def test_named_cap_cannot_override_computed_risk_budget(self) -> None:
        with self.assertRaisesRegex(CalculationError, "reserved"):
            calculate_long_common_stock_size(
                portfolio_equity=D("100000"),
                approved_risk_percentage=D("0.005"),
                entry_price=D("10"),
                stop_price=D("9"),
                share_caps={"risk_budget": 10000},
            )

    def test_rejects_extreme_decimal_magnitude_before_arithmetic(self) -> None:
        with self.assertRaisesRegex(CalculationError, "magnitude exceeds"):
            calculate_long_common_stock_size(
                portfolio_equity=D("10000"),
                approved_risk_percentage=D("0.01"),
                entry_price=D("1e-5000"),
                stop_price=D("0"),
            )

    def test_risk_floor_is_exact_within_supported_precision(self) -> None:
        result = calculate_long_common_stock_size(
            portfolio_equity=D("100"),
            approved_risk_percentage=D("0.01"),
            entry_price=D("1.000000000000000000000000001"),
            stop_price=D("0"),
        )

        self.assertEqual(result.risk_budget, D("1.00"))
        self.assertEqual(result.risk_based_shares, 0)
        self.assertEqual(result.shares, 0)

    def test_rejects_precision_beyond_supported_significant_digits(self) -> None:
        with self.assertRaisesRegex(CalculationError, "significant digits"):
            calculate_long_common_stock_size(
                portfolio_equity=D("100"),
                approved_risk_percentage=D("0.01"),
                entry_price=D("1.00000000000000000000000000001"),
                stop_price=D("0"),
            )


class ScenarioExpectedReturnTests(unittest.TestCase):
    def test_validates_and_calculates_expected_return(self) -> None:
        scenarios = (
            Scenario("bear", D("0.25"), D("-0.40")),
            Scenario("base", D("0.50"), D("0.10")),
            Scenario("bull", D("0.25"), D("0.60")),
        )

        result = evaluate_scenario_expected_return(scenarios)

        self.assertEqual(result.probability_total, D("1.00"))
        self.assertEqual(result.expected_return, D("0.1000"))
        self.assertEqual(calculate_expected_return(scenarios), D("0.1000"))
        self.assertEqual(
            result.contributions,
            (("bear", D("-0.1000")), ("base", D("0.0500")), ("bull", D("0.1500"))),
        )

    def test_accepts_explicit_percentage_point_probability_scale(self) -> None:
        scenarios = (
            Scenario("bear", D("25"), D("-0.40")),
            Scenario("base", D("50"), D("0.10")),
            Scenario("bull", D("25"), D("0.60")),
        )

        result = evaluate_scenario_expected_return(
            scenarios, probability_scale=D("100")
        )

        self.assertEqual(result.probability_total, D("100"))
        self.assertEqual(result.expected_return, D("0.1000"))
        self.assertEqual(
            calculate_expected_return(scenarios, probability_scale=D("100")),
            D("0.1000"),
        )

    def test_rejects_probability_total_other_than_one(self) -> None:
        with self.assertRaisesRegex(CalculationError, "sum exactly to 1"):
            evaluate_scenario_expected_return(
                (
                    Scenario("bear", D("0.40"), D("-0.25")),
                    Scenario("bull", D("0.50"), D("0.50")),
                )
            )

    def test_rejects_probability_outside_unit_interval(self) -> None:
        with self.assertRaisesRegex(CalculationError, "between 0 and 1"):
            evaluate_scenario_expected_return(
                (
                    Scenario("bear", D("-0.1"), D("-0.25")),
                    Scenario("base", D("1.1"), D("0.10")),
                )
            )

    def test_rejects_duplicate_names_and_impossible_long_loss(self) -> None:
        with self.assertRaisesRegex(CalculationError, "duplicate scenario name"):
            evaluate_scenario_expected_return(
                (Scenario("base", D("0.5"), D("0")), Scenario("base", D("0.5"), D("0")))
            )

        with self.assertRaisesRegex(CalculationError, "cannot be less than -1"):
            evaluate_scenario_expected_return((Scenario("loss", D("1"), D("-1.01")),))


class WeightedScoreTests(unittest.TestCase):
    def test_canonical_all_tens_equals_one_hundred(self) -> None:
        scores = {name: D("10") for name in CANONICAL_SCORE_WEIGHTS}

        self.assertEqual(calculate_weighted_score(scores), D("100"))

    def test_canonical_score_uses_specified_percentage_contributions(self) -> None:
        scores = {name: D("0") for name in CANONICAL_SCORE_WEIGHTS}
        scores["evidence_quality_and_completeness"] = D("10")
        scores["financial_quality_and_balance_sheet_durability"] = D("5")

        # 10/10 of a 10% category plus 5/10 of a 15% category = 17.5/100.
        self.assertEqual(calculate_weighted_score(scores), D("17.50"))

    def test_custom_weights_are_normalized_to_zero_to_one_hundred(self) -> None:
        self.assertEqual(
            calculate_weighted_score(
                {"strong": D("10"), "weak": D("0")},
                weights={"strong": D("1"), "weak": D("3")},
            ),
            D("25.0"),
        )

    def test_rejects_missing_or_out_of_range_category(self) -> None:
        with self.assertRaisesRegex(CalculationError, "missing categories: weak"):
            calculate_weighted_score(
                {"strong": D("10")},
                weights={"strong": D("1"), "weak": D("1")},
            )

        with self.assertRaisesRegex(CalculationError, "between 0 and 10"):
            calculate_weighted_score({"only": D("10.01")}, weights={"only": D("1")})


if __name__ == "__main__":
    unittest.main()
