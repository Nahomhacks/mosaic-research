"""Deterministic decision-gate evaluation for MOSAIC.

The narrative research layer may explain a gate, but this module owns the
small, auditable rule that decides whether a requested decision state is
permitted.  In particular, unresolved required gates cannot be waved through
by a high score or by persuasive prose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from collections.abc import Mapping
from typing import Any, Iterable


class GateState(str, Enum):
    """The result of evaluating one decision gate."""

    PASS = "PASS"
    FAIL = "FAIL"
    UNKNOWN = "UNKNOWN"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class DecisionState(str, Enum):
    """MOSAIC case decision states."""

    REJECT = "REJECT"
    ARCHIVED = "ARCHIVED"
    WATCH = "WATCH"
    READY = "READY"
    STARTER_ELIGIBLE = "STARTER-ELIGIBLE"
    BUILD_ELIGIBLE = "BUILD-ELIGIBLE"
    HOLD = "HOLD"
    TRIM = "TRIM"
    EXIT = "EXIT"
    NO_ACTION = "NO ACTION"


class StandardGate(str, Enum):
    """The six hard gates defined by the MOSAIC operating model."""

    IDENTITY_AND_EVIDENCE = "identity_and_evidence"
    SURVIVAL = "survival"
    EDGE = "edge"
    VALUATION_AND_ASYMMETRY = "valuation_and_asymmetry"
    TIMING_AND_EXECUTION = "timing_and_execution"
    PORTFOLIO_FIT = "portfolio_fit"


STANDARD_GATE_IDS = tuple(gate.value for gate in StandardGate)


# These states can initiate, add to, or continue market exposure.  They are
# therefore blocked by either negative or unresolved required gates.
EXPOSURE_STATES = frozenset(
    {
        DecisionState.READY,
        DecisionState.STARTER_ELIGIBLE,
        DecisionState.BUILD_ELIGIBLE,
        DecisionState.HOLD,
    }
)

# These states reduce risk and must stay available even when a gate has failed.
RISK_REDUCING_STATES = frozenset({DecisionState.TRIM, DecisionState.EXIT})

BLOCKING_GATE_STATES = frozenset({GateState.FAIL, GateState.UNKNOWN})


def _coerce_gate_state(value: GateState | str) -> GateState:
    if isinstance(value, GateState):
        return value
    if not isinstance(value, str):
        raise TypeError("gate state must be a GateState or string")

    normalized = value.strip().upper().replace("-", "_").replace(" ", "_")
    try:
        return GateState(normalized)
    except ValueError as exc:
        choices = ", ".join(state.value for state in GateState)
        raise ValueError(f"unknown gate state {value!r}; expected one of: {choices}") from exc


def _coerce_decision_state(value: DecisionState | str) -> DecisionState:
    if isinstance(value, DecisionState):
        return value
    if not isinstance(value, str):
        raise TypeError("decision state must be a DecisionState or string")

    # Accept the presentation forms used by prompts, JSON, and Python callers
    # (for example STARTER-ELIGIBLE, starter_eligible, and "starter eligible").
    normalized = "-".join(value.strip().upper().replace("_", " ").replace("-", " ").split())
    by_normalized_value = {
        "-".join(state.value.replace("_", " ").replace("-", " ").split()): state
        for state in DecisionState
    }
    try:
        return by_normalized_value[normalized]
    except KeyError as exc:
        choices = ", ".join(state.value for state in DecisionState)
        raise ValueError(
            f"unknown decision state {value!r}; expected one of: {choices}"
        ) from exc


@dataclass(frozen=True, slots=True)
class GateRecord:
    """One evidence-linked hard- or soft-gate result.

    ``required`` controls whether FAIL and UNKNOWN can block exposure.  A gate
    that is genuinely irrelevant should normally be recorded explicitly as
    NOT_APPLICABLE so the audit trail distinguishes it from missing research.
    """

    gate_id: str | StandardGate
    state: GateState | str
    required: bool = True
    evidence_ids: tuple[str, ...] = field(default_factory=tuple)
    rationale: str | None = None

    def __post_init__(self) -> None:
        raw_gate_id = self.gate_id.value if isinstance(self.gate_id, StandardGate) else self.gate_id
        if not isinstance(raw_gate_id, str) or not raw_gate_id.strip():
            raise ValueError("gate_id must be a non-empty string")
        object.__setattr__(self, "gate_id", raw_gate_id.strip())
        object.__setattr__(self, "state", _coerce_gate_state(self.state))

        if not isinstance(self.required, bool):
            raise TypeError("required must be a bool")

        raw_evidence_ids: Iterable[str]
        if isinstance(self.evidence_ids, str):
            raw_evidence_ids = (self.evidence_ids,)
        else:
            raw_evidence_ids = self.evidence_ids

        normalized_evidence_ids: list[str] = []
        seen: set[str] = set()
        for evidence_id in raw_evidence_ids:
            if not isinstance(evidence_id, str) or not evidence_id.strip():
                raise ValueError("evidence IDs must be non-empty strings")
            evidence_id = evidence_id.strip()
            if evidence_id not in seen:
                seen.add(evidence_id)
                normalized_evidence_ids.append(evidence_id)
        object.__setattr__(self, "evidence_ids", tuple(normalized_evidence_ids))

        if self.rationale is not None:
            if not isinstance(self.rationale, str):
                raise TypeError("rationale must be a string or None")
            object.__setattr__(self, "rationale", self.rationale.strip() or None)

    @property
    def has_blocking_result(self) -> bool:
        """Whether this required gate is failed or unresolved."""

        return self.required and self.state in BLOCKING_GATE_STATES


@dataclass(frozen=True, slots=True)
class GateEvaluation:
    """Auditable result of requesting a decision state."""

    decision_state: DecisionState
    allowed: bool
    gates: tuple[GateRecord, ...]
    gate_issues: tuple[GateRecord, ...]
    blocking_gates: tuple[GateRecord, ...]

    @property
    def is_exposure_state(self) -> bool:
        return self.decision_state in EXPOSURE_STATES

    @property
    def is_risk_reducing_state(self) -> bool:
        return self.decision_state in RISK_REDUCING_STATES

    @property
    def blocking_gate_ids(self) -> tuple[str, ...]:
        return tuple(gate.gate_id for gate in self.blocking_gates)

    @property
    def blocking_evidence_ids(self) -> tuple[str, ...]:
        """Unique evidence IDs from blockers, preserving encounter order."""

        result: list[str] = []
        seen: set[str] = set()
        for gate in self.blocking_gates:
            for evidence_id in gate.evidence_ids:
                if evidence_id not in seen:
                    seen.add(evidence_id)
                    result.append(evidence_id)
        return tuple(result)


def _parse_standard_gate_records(
    state: Mapping[str, Any],
) -> tuple[GateRecord, ...]:
    """Parse the persisted six-gate topology without accepting fail-open shapes."""

    if not isinstance(state, Mapping):
        raise TypeError("case state must be an object")

    hard_gates = state.get("hard_gates")
    assessments = state.get("gate_assessments")
    if not isinstance(hard_gates, Mapping):
        raise ValueError("hard_gates must be an object")
    if not isinstance(assessments, Mapping):
        raise ValueError("gate_assessments must be an object")

    expected = set(STANDARD_GATE_IDS)
    for field, values in (
        ("hard_gates", hard_gates),
        ("gate_assessments", assessments),
    ):
        actual = set(values)
        if actual != expected:
            missing = sorted(expected - actual)
            extra = sorted(actual - expected)
            details: list[str] = []
            if missing:
                details.append(f"missing {', '.join(missing)}")
            if extra:
                details.append(f"unexpected {', '.join(extra)}")
            raise ValueError(
                f"{field} must contain exactly the six standard gates"
                + (f" ({'; '.join(details)})" if details else "")
            )

    records: list[GateRecord] = []
    for gate_id in STANDARD_GATE_IDS:
        raw_state = hard_gates[gate_id]
        if type(raw_state) is not str:
            raise ValueError(f"hard gate {gate_id} state must be canonical text")
        normalized_state = _coerce_gate_state(raw_state)
        if raw_state != normalized_state.value:
            raise ValueError(
                f"hard gate {gate_id} state must use canonical value "
                f"{normalized_state.value}"
            )
        if normalized_state is GateState.NOT_APPLICABLE:
            raise ValueError(f"standard hard gate {gate_id} cannot be NOT_APPLICABLE")

        details = assessments[gate_id]
        if not isinstance(details, Mapping):
            raise ValueError(f"gate assessment {gate_id} must be an object")
        if details.get("required") is not True:
            raise ValueError(f"standard hard gate {gate_id} must be required")
        if details.get("state") != raw_state:
            raise ValueError(
                f"gate assessment {gate_id} state must match hard_gates"
            )
        evidence_ids = details.get("evidence_ids")
        if not isinstance(evidence_ids, list):
            raise ValueError(f"gate assessment {gate_id} evidence_ids must be a list")

        record = GateRecord(
            gate_id,
            normalized_state,
            required=True,
            evidence_ids=tuple(evidence_ids),
            rationale=details.get("rationale"),
        )
        if record.state is GateState.PASS:
            if not record.evidence_ids:
                raise ValueError(f"passed hard gate {gate_id} must cite evidence")
            if not record.rationale or record.rationale.upper() == "UNKNOWN":
                raise ValueError(
                    f"passed hard gate {gate_id} must have a substantive rationale"
                )
        records.append(record)
    return tuple(records)


def standard_gate_records_from_state(
    state: Mapping[str, Any], *, fail_closed: bool = False
) -> tuple[GateRecord, ...]:
    """Return the exact standard gates, or six blocking UNKNOWN gates on request.

    ``fail_closed=True`` is intended for decision evaluation: corrupt topology
    blocks exposure while preserving the ability to request TRIM or EXIT. Strict
    callers can leave it false to surface the integrity error at a read boundary.
    """

    try:
        return _parse_standard_gate_records(state)
    except (KeyError, TypeError, ValueError) as exc:
        if not fail_closed:
            raise
        rationale = f"Invalid standard hard-gate state: {exc}"
        return tuple(
            GateRecord(
                gate_id,
                GateState.UNKNOWN,
                required=True,
                rationale=rationale,
            )
            for gate_id in STANDARD_GATE_IDS
        )


def evaluate_decision_state(
    decision_state: DecisionState | str,
    gates: Iterable[GateRecord],
) -> GateEvaluation:
    """Return whether ``decision_state`` is permitted by ``gates``.

    A required FAIL or UNKNOWN blocks states that add or maintain exposure.
    NOT_APPLICABLE and optional gates do not block.  EXIT and TRIM (as well as
    non-actionable administrative states) remain permitted so a research
    failure can never trap the user in an existing position.

    Duplicate gate IDs are rejected because otherwise contradictory gate
    records could make the result depend on iteration order.
    """

    normalized_state = _coerce_decision_state(decision_state)
    normalized_gates = tuple(gates)

    seen_gate_ids: set[str] = set()
    for gate in normalized_gates:
        if not isinstance(gate, GateRecord):
            raise TypeError("gates must contain only GateRecord instances")
        if gate.gate_id in seen_gate_ids:
            raise ValueError(f"duplicate gate_id: {gate.gate_id!r}")
        seen_gate_ids.add(gate.gate_id)

    gate_issues = tuple(gate for gate in normalized_gates if gate.has_blocking_result)
    blocking_gates = gate_issues if normalized_state in EXPOSURE_STATES else ()

    return GateEvaluation(
        decision_state=normalized_state,
        allowed=not blocking_gates,
        gates=normalized_gates,
        gate_issues=gate_issues,
        blocking_gates=blocking_gates,
    )


def is_decision_state_allowed(
    decision_state: DecisionState | str,
    gates: Iterable[GateRecord],
) -> bool:
    """Boolean convenience wrapper around :func:`evaluate_decision_state`."""

    return evaluate_decision_state(decision_state, gates).allowed


__all__ = [
    "BLOCKING_GATE_STATES",
    "DecisionState",
    "EXPOSURE_STATES",
    "GateEvaluation",
    "GateRecord",
    "GateState",
    "RISK_REDUCING_STATES",
    "STANDARD_GATE_IDS",
    "StandardGate",
    "evaluate_decision_state",
    "is_decision_state_allowed",
    "standard_gate_records_from_state",
]
