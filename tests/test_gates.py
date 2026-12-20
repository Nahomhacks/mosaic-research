from __future__ import annotations

from pathlib import Path
import sys
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mosaic.gates import (  # noqa: E402
    DecisionState,
    GateRecord,
    GateState,
    StandardGate,
    evaluate_decision_state,
    is_decision_state_allowed,
)


def passing_gates() -> tuple[GateRecord, ...]:
    return tuple(
        GateRecord(gate, GateState.PASS, evidence_ids=(f"E{index:03d}",))
        for index, gate in enumerate(StandardGate, start=1)
    )


class GateEvaluationTests(unittest.TestCase):
    def test_gate_states_are_the_four_explicit_states(self) -> None:
        self.assertEqual(
            {state.value for state in GateState},
            {"PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"},
        )

    def test_all_exposure_states_are_allowed_when_required_gates_pass(self) -> None:
        for decision_state in (
            DecisionState.READY,
            DecisionState.STARTER_ELIGIBLE,
            DecisionState.BUILD_ELIGIBLE,
            DecisionState.HOLD,
        ):
            with self.subTest(decision_state=decision_state):
                result = evaluate_decision_state(decision_state, passing_gates())

                self.assertTrue(result.allowed)
                self.assertTrue(result.is_exposure_state)
                self.assertEqual(result.blocking_gates, ())
                self.assertEqual(result.gate_issues, ())

    def test_fail_or_unknown_required_gate_blocks_each_exposure_state(self) -> None:
        for gate_state in (GateState.FAIL, GateState.UNKNOWN):
            for decision_state in ("READY", "starter_eligible", "BUILD-ELIGIBLE", "hold"):
                with self.subTest(gate_state=gate_state, decision_state=decision_state):
                    gate = GateRecord(
                        StandardGate.SURVIVAL,
                        gate_state,
                        evidence_ids=("E017", "E021"),
                        rationale="Financing needs are unresolved.",
                    )

                    result = evaluate_decision_state(decision_state, (gate,))

                    self.assertFalse(result.allowed)
                    self.assertEqual(result.blocking_gate_ids, ("survival",))
                    self.assertEqual(result.blocking_evidence_ids, ("E017", "E021"))
                    self.assertEqual(result.gate_issues, (gate,))

    def test_risk_reducing_states_remain_allowed_despite_gate_issues(self) -> None:
        failed = GateRecord(
            StandardGate.SURVIVAL, GateState.FAIL, evidence_ids=("E100",)
        )
        unresolved = GateRecord(
            StandardGate.EDGE, GateState.UNKNOWN, evidence_ids=("E101",)
        )

        for decision_state in (DecisionState.TRIM, DecisionState.EXIT):
            with self.subTest(decision_state=decision_state):
                result = evaluate_decision_state(decision_state, (failed, unresolved))

                self.assertTrue(result.allowed)
                self.assertTrue(result.is_risk_reducing_state)
                self.assertEqual(result.blocking_gates, ())
                # Issues remain visible even though they cannot block de-risking.
                self.assertEqual(result.gate_issues, (failed, unresolved))

    def test_optional_and_not_applicable_gates_do_not_block(self) -> None:
        gates = (
            GateRecord("optional_sentiment", GateState.FAIL, required=False),
            GateRecord(StandardGate.PORTFOLIO_FIT, GateState.NOT_APPLICABLE),
        )

        self.assertTrue(is_decision_state_allowed(DecisionState.READY, gates))

    def test_evidence_ids_are_normalized_deduplicated_and_auditable(self) -> None:
        gate = GateRecord(
            "identity_and_evidence",
            "unknown",
            evidence_ids=(" E001 ", "E002", "E001"),
        )

        result = evaluate_decision_state(DecisionState.READY, (gate,))

        self.assertEqual(gate.evidence_ids, ("E001", "E002"))
        self.assertEqual(result.blocking_evidence_ids, ("E001", "E002"))

    def test_duplicate_gate_ids_are_rejected(self) -> None:
        gates = (
            GateRecord("edge", GateState.PASS),
            GateRecord("edge", GateState.UNKNOWN),
        )

        with self.assertRaisesRegex(ValueError, "duplicate gate_id"):
            evaluate_decision_state(DecisionState.READY, gates)

    def test_non_gate_inputs_are_rejected(self) -> None:
        with self.assertRaisesRegex(TypeError, "GateRecord"):
            evaluate_decision_state(DecisionState.READY, [object()])  # type: ignore[list-item]

    def test_blank_evidence_id_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "evidence IDs"):
            GateRecord("edge", GateState.PASS, evidence_ids=("",))


if __name__ == "__main__":
    unittest.main()
