from copy import deepcopy
import unittest

from mosaic.domain import DomainError, default_config, initial_case_state
from mosaic.services import assess_case, calculate_position_size


def passing_state(status: str) -> dict:
    state = initial_case_state("TEST", company="Test Corp", exchange="NYSE")
    state["status"] = status
    for gate in state["hard_gates"]:
        state["hard_gates"][gate] = "PASS"
        state["gate_assessments"][gate].update(
            {
                "state": "PASS",
                "evidence_ids": ["E001"],
                "rationale": "Reviewed",
            }
        )
    return state


def complete_config() -> dict:
    config = default_config()
    config.update(
        {
            "portfolio_equity": "100000",
            "available_cash": "100000",
            "max_risk_per_trade_pct": "1",
            "max_initial_position_pct": "10",
            "max_full_position_pct": "20",
        }
    )
    return config


class ServiceBoundaryTests(unittest.TestCase):
    def test_malformed_standard_gate_topology_fails_closed(self) -> None:
        for mutation in (
            "optional",
            "missing",
            "not_applicable",
            "mismatched",
            "pass_without_support",
        ):
            state = initial_case_state("TEST")
            if mutation == "optional":
                for details in state["gate_assessments"].values():
                    details["required"] = False
            elif mutation == "missing":
                state["hard_gates"] = {}
            else:
                if mutation == "not_applicable":
                    for gate_id in state["hard_gates"]:
                        state["hard_gates"][gate_id] = "NOT_APPLICABLE"
                        state["gate_assessments"][gate_id]["state"] = "NOT_APPLICABLE"
                elif mutation == "mismatched":
                    state["hard_gates"]["edge"] = "PASS"
                else:
                    state = passing_state("WATCH")
                    state["gate_assessments"]["edge"]["evidence_ids"] = []
                    state["gate_assessments"]["edge"]["rationale"] = "UNKNOWN"

            with self.subTest(mutation=mutation):
                exposure = assess_case(state, target_state="READY")
                exit_assessment = assess_case(state, target_state="EXIT")
                self.assertFalse(exposure["target_allowed"])
                self.assertFalse(exposure["gate_structure_valid"])
                self.assertEqual(len(exposure["blocking_gates"]), 6)
                self.assertTrue(exit_assessment["target_allowed"])

    def test_malformed_execution_mandate_fails_closed(self) -> None:
        corruptions = (
            ("security_types", "common_stock"),
            ("allow_leverage", 1),
            ("allow_shorting", 0),
            ("market_direction", "sideways"),
        )
        for field, value in corruptions:
            config = complete_config()
            config[field] = value
            with self.subTest(field=field), self.assertRaises(DomainError):
                calculate_position_size(
                    passing_state("READY"), config, entry_price="50", stop_price="45"
                )

    def test_noncanonical_persisted_lifecycle_value_is_rejected(self) -> None:
        state = passing_state("READY")
        state["preliminary_decision"] = "exit"
        with self.assertRaisesRegex(DomainError, "canonical decision value"):
            calculate_position_size(
                state, complete_config(), entry_price="50", stop_price="45"
            )

    def test_archived_case_cannot_become_eligible_from_passed_gates(self) -> None:
        state = passing_state("ARCHIVED")
        assessment = assess_case(state, target_state="STARTER-ELIGIBLE")
        sizing = calculate_position_size(
            state, complete_config(), entry_price="50", stop_price="45"
        )
        self.assertFalse(assessment["target_allowed"])
        self.assertEqual(assessment["lifecycle_blocker"], "ARCHIVED")
        self.assertEqual(sizing["decision_use"], "RESEARCH_ONLY")
        self.assertEqual(sizing["lifecycle_blocker"], "ARCHIVED")

    def test_current_ready_status_is_required_for_eligible_sizing(self) -> None:
        state = passing_state("WATCH")
        sizing = calculate_position_size(
            state, complete_config(), entry_price="50", stop_price="45"
        )
        self.assertEqual(sizing["decision_use"], "RESEARCH_ONLY")

        ready = deepcopy(state)
        ready["status"] = "READY"
        sizing = calculate_position_size(
            ready, complete_config(), entry_price="50", stop_price="45"
        )
        self.assertEqual(sizing["decision_use"], "ELIGIBLE")

    def test_saved_instrument_mandate_is_enforced(self) -> None:
        config = complete_config()
        config["security_types"] = ["options"]
        with self.assertRaisesRegex(DomainError, "does not permit common_stock"):
            calculate_position_size(
                passing_state("READY"), config, entry_price="50", stop_price="45"
            )

    def test_exact_ticker_restriction_is_enforced_case_insensitively(self) -> None:
        config = complete_config()
        config["restricted_securities_or_sectors"] = ["test"]
        with self.assertRaisesRegex(DomainError, "explicitly restricted"):
            calculate_position_size(
                passing_state("READY"), config, entry_price="50", stop_price="45"
            )

        config["restricted_securities_or_sectors"] = [{"ticker": "TeSt"}]
        with self.assertRaisesRegex(DomainError, "explicitly restricted"):
            calculate_position_size(
                passing_state("READY"), config, entry_price="50", stop_price="45"
            )

    def test_nonmatching_configured_restrictions_remain_explicitly_unmodeled(self) -> None:
        config = complete_config()
        config["restricted_securities_or_sectors"] = ["sector:technology"]
        sizing = calculate_position_size(
            passing_state("READY"), config, entry_price="50", stop_price="45"
        )
        self.assertIn(
            "configured restrictions beyond exact ticker matching "
            "(target sector classification unavailable)",
            sizing["unmodeled_constraints"],
        )
        self.assertIn(
            "event and gap loss beyond the modeled stop",
            sizing["unmodeled_constraints"],
        )
        self.assertIn("monitoring capacity", sizing["unmodeled_constraints"])

    def test_malformed_restriction_entry_fails_closed(self) -> None:
        for restriction in (True, "sector:", {"theme": ""}):
            config = complete_config()
            config["restricted_securities_or_sectors"] = [restriction]
            with self.subTest(restriction=restriction), self.assertRaises(DomainError):
                calculate_position_size(
                    passing_state("READY"), config, entry_price="50", stop_price="45"
                )

    def test_max_active_positions_blocks_only_new_tickers(self) -> None:
        config = complete_config()
        config["max_active_positions"] = 2
        config["current_holdings"] = ["AAA", {"ticker": "BBB"}]
        with self.assertRaisesRegex(DomainError, "max_active_positions has been reached"):
            calculate_position_size(
                passing_state("READY"), config, entry_price="50", stop_price="45"
            )

        config["current_holdings"] = ["AAA", {"ticker": "test"}]
        sizing = calculate_position_size(
            passing_state("READY"), config, entry_price="50", stop_price="45"
        )
        self.assertEqual(sizing["decision_use"], "ELIGIBLE")

    def test_extreme_entry_price_is_a_clean_domain_error(self) -> None:
        with self.assertRaisesRegex(DomainError, "magnitude exceeds"):
            calculate_position_size(
                passing_state("READY"),
                complete_config(),
                entry_price="1e-5000",
                stop_price="0",
            )

    def test_risk_reducing_preliminary_decision_blocks_sizing_eligibility(self) -> None:
        state = passing_state("READY")
        state["preliminary_decision"] = "EXIT"
        sizing = calculate_position_size(
            state, complete_config(), entry_price="50", stop_price="45"
        )
        self.assertEqual(sizing["decision_use"], "RESEARCH_ONLY")
        self.assertEqual(sizing["preliminary_decision"], "EXIT")


if __name__ == "__main__":
    unittest.main()
