"""Application services that compose storage with deterministic domain rules."""

from __future__ import annotations

from dataclasses import asdict
from decimal import (
    Decimal,
    DecimalException,
    InvalidOperation,
    ROUND_FLOOR,
    localcontext,
)
from enum import Enum
from typing import Any

from .calculations import (
    NOT_CALCULATED,
    calculate_long_common_stock_size,
)
from .domain import (
    DECIMAL_ARITHMETIC_PRECISION,
    DomainError,
    MAX_SUPPORTED_SIGNIFICANT_DIGITS,
    UNKNOWN,
    decimal_is_in_supported_range,
    decimal_significant_digits,
    now_iso,
    require_canonical_decision_state_value,
    validate_execution_mandate_config,
)
from .gates import evaluate_decision_state, standard_gate_records_from_state


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_json_safe(item) for item in value]
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def _service_decimal(value: Any, *, field: str) -> Decimal:
    """Parse and range-check a Decimal at the application boundary."""

    if isinstance(value, bool) or isinstance(value, float):
        raise DomainError(f"{field} must be a decimal string, Decimal, or integer")
    try:
        converted = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise DomainError(f"{field} must be a valid decimal") from exc
    if not converted.is_finite():
        raise DomainError(f"{field} must be finite")
    if not decimal_is_in_supported_range(converted):
        raise DomainError(
            f"{field} magnitude exceeds the supported decimal calculation range"
        )
    if decimal_significant_digits(converted) > MAX_SUPPORTED_SIGNIFICANT_DIGITS:
        raise DomainError(
            f"{field} exceeds the supported {MAX_SUPPORTED_SIGNIFICANT_DIGITS} "
            "significant digits"
        )
    return converted


def _ticker_from_holding(value: Any) -> str | None:
    """Return the canonical ticker from a supported holding representation."""

    ticker = value.get("ticker") if isinstance(value, dict) else value
    if not isinstance(ticker, str) or not ticker.strip():
        return None
    return ticker.strip().upper()


def _current_holding_tickers(config: dict[str, Any]) -> set[str]:
    holdings = config.get("current_holdings", [])
    if not isinstance(holdings, list):
        raise DomainError("current_holdings must be a list")
    tickers: set[str] = set()
    for index, holding in enumerate(holdings):
        ticker = _ticker_from_holding(holding)
        if ticker is None:
            raise DomainError(
                "current_holdings entries must be ticker strings or objects with "
                f"a ticker (invalid entry at index {index})"
            )
        tickers.add(ticker)
    return tickers


def _restriction_ticker(value: Any, *, index: int) -> str | None:
    """Extract a ticker, or return None for a well-formed sector/theme rule."""

    if isinstance(value, str):
        if not value.strip():
            raise DomainError(
                f"restricted_securities_or_sectors entry {index} cannot be blank"
            )
        normalized = value.strip()
        if normalized.lower().startswith(("sector:", "theme:")):
            if not normalized.split(":", 1)[1].strip():
                raise DomainError(
                    f"restriction entry {index} sector/theme label cannot be blank"
                )
            return None
        return normalized.upper()
    if isinstance(value, dict):
        if "ticker" in value:
            ticker = value["ticker"]
            if not isinstance(ticker, str) or not ticker.strip():
                raise DomainError(
                    f"restriction entry {index} ticker must be non-empty text"
                )
            return ticker.strip().upper()
        for field in ("sector", "theme"):
            if field in value:
                label = value[field]
                if not isinstance(label, str) or not label.strip():
                    raise DomainError(
                        f"restriction entry {index} {field} must be non-empty text"
                    )
                return None
    raise DomainError(
        "restricted_securities_or_sectors entries must be non-empty ticker "
        "strings or objects naming ticker, sector, or theme"
    )


def assess_case(state: dict[str, Any], *, target_state: str = "READY") -> dict[str, Any]:
    """Produce a deterministic rapid assessment without pretending research exists."""

    status = require_canonical_decision_state_value(
        state.get("status"), field="status"
    )
    require_canonical_decision_state_value(
        state.get("preliminary_decision"), field="preliminary_decision"
    )
    gate_structure_error: str | None = None
    try:
        records = standard_gate_records_from_state(state)
    except (KeyError, TypeError, ValueError) as exc:
        gate_structure_error = str(exc)
        records = standard_gate_records_from_state(state, fail_closed=True)
    evaluation = evaluate_decision_state(target_state, records)
    gate_states = {record.gate_id: record.state.value for record in records}
    lifecycle_blocking_statuses = {"ARCHIVED", "REJECT", "EXIT", "TRIM"}
    lifecycle_blocked = (
        evaluation.is_exposure_state
        and status in lifecycle_blocking_statuses
    )
    target_allowed = evaluation.allowed and not lifecycle_blocked
    identity_unknowns = [
        field
        for field in ("company", "exchange", "security_type")
        if not isinstance(state.get(field), str)
        or not state[field].strip()
        or state[field].strip().upper() == UNKNOWN
    ]
    rapid_rejection = {
        "security_identity": "UNKNOWN" if identity_unknowns else "PASS",
        "unresolved_evidence_conflicts": (
            "FAIL" if state.get("open_conflicts") else "PASS"
        ),
        "liquidity": gate_states["timing_and_execution"],
        "survival_and_financing": gate_states["survival"],
        "durable_edge": gate_states["edge"],
        "valuation_and_asymmetry": gate_states.get(
            "valuation_and_asymmetry", "UNKNOWN"
        ),
        "portfolio_fit": gate_states["portfolio_fit"],
    }
    return {
        "ticker": state["ticker"],
        "as_of": now_iso(),
        "current_status": status,
        "target_state": evaluation.decision_state.value,
        "target_allowed": target_allowed,
        "system_assessment": (
            status
            if lifecycle_blocked
            else evaluation.decision_state.value
            if evaluation.allowed
            else "WATCH"
        ),
        "preliminary_decision": (
            status
            if lifecycle_blocked and status in {"EXIT", "TRIM"}
            else evaluation.decision_state.value
            if target_allowed
            else "NO ACTION"
        ),
        "lifecycle_blocker": status if lifecycle_blocked else None,
        "gate_structure_valid": gate_structure_error is None,
        "gate_structure_error": gate_structure_error,
        "blocking_gates": list(evaluation.blocking_gate_ids),
        "gate_issues": [
            {
                "gate": record.gate_id,
                "state": record.state.value,
                "rationale": record.rationale,
                "evidence_ids": list(record.evidence_ids),
            }
            for record in evaluation.gate_issues
        ],
        "rapid_rejection_screen": rapid_rejection,
        "identity_unknowns": identity_unknowns,
        "evidence_count": len(state["evidence_ids"]),
        "open_conflicts": state.get("open_conflicts", []),
        "critical_unknowns": state.get("critical_unknowns", []),
        "next_best_actions": state.get("next_best_actions", [])[:5],
    }


def calculate_position_size(
    state: dict[str, Any],
    config: dict[str, Any],
    *,
    entry_price: str,
    stop_price: str,
    slippage_and_fees: str = "0",
    share_caps: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Calculate a long common-stock size only when required inputs exist."""

    validate_execution_mandate_config(config)
    gate_assessment = assess_case(state, target_state="STARTER-ELIGIBLE")
    current_status = gate_assessment["current_status"]
    current_preliminary_decision = require_canonical_decision_state_value(
        state.get("preliminary_decision"), field="preliminary_decision"
    )
    if state.get("security_type") != "common_stock":
        raise DomainError(
            "the simple sizing model only supports long common stock; "
            "options, shorts, leverage, and nonlinear instruments require a separate model"
        )
    if config.get("market_direction") == "short_only":
        raise DomainError("saved mandate is short_only; long common-stock sizing is disabled")
    if "common_stock" not in config.get("security_types", []):
        raise DomainError("saved security-type mandate does not permit common_stock")
    if config.get("allow_leverage") is True:
        raise DomainError(
            "leverage is enabled, but this sizing model is unlevered; use a separate leverage model"
        )

    ticker = str(state.get("ticker", "")).strip().upper()
    restrictions = config.get("restricted_securities_or_sectors", [])
    if not isinstance(restrictions, list):
        raise DomainError("restricted_securities_or_sectors must be a list")
    has_unmodeled_restrictions = False
    for index, restriction in enumerate(restrictions):
        restricted_ticker = _restriction_ticker(restriction, index=index)
        if restricted_ticker == ticker:
            raise DomainError(f"{ticker} is explicitly restricted by the saved mandate")
        if restricted_ticker is None:
            has_unmodeled_restrictions = True

    max_positions = config.get("max_active_positions", UNKNOWN)
    if max_positions != UNKNOWN:
        if isinstance(max_positions, bool):
            raise DomainError("max_active_positions must be a non-negative integer")
        try:
            max_positions_value = int(max_positions)
        except (TypeError, ValueError) as exc:
            raise DomainError(
                "max_active_positions must be a non-negative integer"
            ) from exc
        if max_positions_value < 0 or str(max_positions_value) != str(max_positions):
            raise DomainError("max_active_positions must be a non-negative integer")
        holding_tickers = _current_holding_tickers(config)
        if (
            ticker not in holding_tickers
            and len(holding_tickers) >= max_positions_value
        ):
            raise DomainError(
                "max_active_positions has been reached; sizing a new ticker is blocked"
            )

    required_config = (
        "portfolio_equity",
        "available_cash",
        "max_risk_per_trade_pct",
        "max_initial_position_pct",
        "max_full_position_pct",
    )
    missing = [
        field for field in required_config if config.get(field, UNKNOWN) == UNKNOWN
    ]
    if missing:
        return {
            "ticker": state["ticker"],
            "as_of": now_iso(),
            "status": NOT_CALCULATED,
            "missing_inputs": missing,
            "shares": None,
        }

    with localcontext() as arithmetic:
        arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
        risk_rate = _service_decimal(
            config["max_risk_per_trade_pct"], field="max_risk_per_trade_pct"
        ) / Decimal("100")
        position_rate = min(
            _service_decimal(
                config["max_initial_position_pct"],
                field="max_initial_position_pct",
            ),
            _service_decimal(
                config["max_full_position_pct"], field="max_full_position_pct"
            ),
        ) / Decimal("100")
    entry = _service_decimal(entry_price, field="entry price")
    available_cash = _service_decimal(
        config["available_cash"], field="available cash"
    )
    acquisition_costs = _service_decimal(slippage_and_fees, field="slippage/fees")
    if entry <= 0:
        raise DomainError("entry price must be greater than zero")
    if available_cash < 0:
        raise DomainError("available cash must be non-negative")
    if acquisition_costs < 0:
        raise DomainError("slippage/fees must be non-negative")
    effective_caps = dict(share_caps or {})
    reserved_caps = {"risk_budget", "maximum_position_percentage", "available_cash"}
    collision = sorted(reserved_caps & set(effective_caps))
    if collision:
        raise DomainError(f"reserved share cap name: {', '.join(collision)}")
    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            effective_caps["available_cash"] = int(
                (available_cash / (entry + acquisition_costs)).to_integral_value(
                    rounding=ROUND_FLOOR
                )
            )
    except (DecimalException, OverflowError, ValueError) as exc:
        raise DomainError(
            "cash sizing inputs exceed the supported arithmetic range"
        ) from exc
    result = calculate_long_common_stock_size(
        portfolio_equity=config["portfolio_equity"],
        approved_risk_percentage=risk_rate,
        entry_price=entry_price,
        stop_price=stop_price,
        estimated_per_share_slippage_and_fees=slippage_and_fees,
        maximum_position_percentage=position_rate,
        share_caps=effective_caps,
    )
    eligible_statuses = {"READY", "STARTER-ELIGIBLE", "BUILD-ELIGIBLE"}
    risk_reducing_preliminary_states = {"REJECT", "ARCHIVED", "TRIM", "EXIT"}
    preliminary_blocks = (
        current_preliminary_decision in risk_reducing_preliminary_states
    )
    try:
        with localcontext() as arithmetic:
            arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
            estimated_acquisition_cost = format(
                (entry + acquisition_costs) * result.shares, "f"
            )
    except DecimalException as exc:
        raise DomainError(
            "estimated acquisition cost exceeds the supported arithmetic range"
        ) from exc
    output = _json_safe(asdict(result))
    output.update(
        {
            "ticker": state["ticker"],
            "as_of": now_iso(),
            "instrument": "long_common_stock",
            "decision_use": (
                "ELIGIBLE"
                if gate_assessment["target_allowed"]
                and current_status in eligible_statuses
                and not preliminary_blocks
                else "RESEARCH_ONLY"
            ),
            "blocking_gates": gate_assessment["blocking_gates"],
            "lifecycle_blocker": gate_assessment["lifecycle_blocker"],
            "current_status": current_status,
            "preliminary_decision": current_preliminary_decision,
            "entry_price": entry_price,
            "stop_price": stop_price,
            "estimated_acquisition_cost": estimated_acquisition_cost,
            "gap_risk_note": (
                "A stop is not a guaranteed execution price; gap and halt loss is not "
                "included unless supplied as a separate share cap."
            ),
            "unmodeled_constraints": [
                "current sector exposure",
                "current correlated-theme exposure",
                "current liquidity participation",
                "event and gap loss beyond the modeled stop",
                "monitoring capacity",
                "tax impact",
            ]
            + (
                [
                    "configured restrictions beyond exact ticker matching "
                    "(target sector classification unavailable)"
                ]
                if has_unmodeled_restrictions
                else []
            ),
        }
    )
    return output
