"""Domain constants, validation, and state factories for MOSAIC.

The domain module intentionally has no I/O and no third-party dependencies. Values
that have not been supplied are represented explicitly as ``UNKNOWN`` rather than
being guessed or silently converted to null.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
from enum import StrEnum
import json
import re
from typing import Any, Iterable


SCHEMA_VERSION = 1
UNKNOWN = "UNKNOWN"
NOT_CALCULATED = "NOT_CALCULATED"
MAX_SUPPORTED_DECIMAL_EXPONENT = 100
MAX_SUPPORTED_SIGNIFICANT_DIGITS = 28
DECIMAL_ARITHMETIC_PRECISION = 256


def decimal_significant_digits(value: Decimal) -> int:
    """Count significant coefficient digits without context-based rounding."""

    digits = list(value.as_tuple().digits)
    while len(digits) > 1 and digits[-1] == 0:
        digits.pop()
    return len(digits)


def decimal_is_in_supported_range(value: Decimal) -> bool:
    """Bound exponent and scale so plain rendering and arithmetic stay finite."""

    exponent = value.as_tuple().exponent
    return (
        abs(value.adjusted()) <= MAX_SUPPORTED_DECIMAL_EXPONENT
        and abs(exponent) <= MAX_SUPPORTED_DECIMAL_EXPONENT
    )


def format_decimal_exact(value: Decimal) -> str:
    """Return non-exponential canonical text without applying Decimal context."""

    rendered = format(value, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    return "0" if rendered in {"", "-0"} else rendered


class DomainError(ValueError):
    """Raised when a requested state would violate a domain invariant."""


class EvidenceType(StrEnum):
    FACT = "FACT"
    CALC = "CALC"
    INFERENCE = "INFERENCE"
    ASSUMPTION = "ASSUMPTION"
    OPINION = "OPINION"
    UNVERIFIED = "UNVERIFIED"
    UNKNOWN = "UNKNOWN"


class Reliability(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class ThesisDirection(StrEnum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"
    MIXED = "MIXED"
    UNKNOWN = "UNKNOWN"


class Materiality(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"
    UNKNOWN = "UNKNOWN"


class Freshness(StrEnum):
    CURRENT = "CURRENT"
    STALE = "STALE"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
    UNKNOWN = "UNKNOWN"


class DecisionState(StrEnum):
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


TICKER_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,14}$")


CONFIG_DEFAULTS: dict[str, Any] = {
    "base_currency": UNKNOWN,
    "portfolio_equity": UNKNOWN,
    "available_cash": UNKNOWN,
    "current_holdings": [],
    "benchmark": UNKNOWN,
    "primary_style": UNKNOWN,
    "typical_holding_period": UNKNOWN,
    "market_direction": "long_only",
    "security_types": ["common_stock"],
    "allow_shorting": False,
    "allow_options": False,
    "allow_leverage": False,
    "max_risk_per_trade_pct": UNKNOWN,
    "max_initial_position_pct": UNKNOWN,
    "max_full_position_pct": UNKNOWN,
    "max_sector_exposure_pct": UNKNOWN,
    "max_correlated_theme_exposure_pct": UNKNOWN,
    "max_portfolio_drawdown_pct": UNKNOWN,
    "minimum_acceptable_liquidity": UNKNOWN,
    "hold_through_earnings": UNKNOWN,
    "tax_considerations": UNKNOWN,
    "restricted_securities_or_sectors": [],
    "required_margin_of_safety": UNKNOWN,
    "preferred_entry_style": UNKNOWN,
    "max_active_positions": UNKNOWN,
    "monitoring_time": UNKNOWN,
    "behavioral_weaknesses": [],
}

DECIMAL_CONFIG_FIELDS = {
    "portfolio_equity",
    "available_cash",
    "max_risk_per_trade_pct",
    "max_initial_position_pct",
    "max_full_position_pct",
    "max_sector_exposure_pct",
    "max_correlated_theme_exposure_pct",
    "max_portfolio_drawdown_pct",
    "minimum_acceptable_liquidity",
    "required_margin_of_safety",
}
PERCENT_CONFIG_FIELDS = {
    "max_risk_per_trade_pct",
    "max_initial_position_pct",
    "max_full_position_pct",
    "max_sector_exposure_pct",
    "max_correlated_theme_exposure_pct",
    "max_portfolio_drawdown_pct",
    "required_margin_of_safety",
}
BOOL_CONFIG_FIELDS = {"allow_shorting", "allow_options", "allow_leverage"}
OPTIONAL_BOOL_CONFIG_FIELDS = {"hold_through_earnings"}
MARKET_DIRECTIONS = frozenset({"long_only", "long_short", "short_only"})
LIST_CONFIG_FIELDS = {
    "current_holdings",
    "security_types",
    "restricted_securities_or_sectors",
    "behavioral_weaknesses",
}
RESERVED_EVIDENCE_FIELDS = {
    "id",
    "ticker",
    "client_id",
    "raw_hash",
    "record_hash",
    "ingested_at",
    "conflicts_with",
    "conflict_reason",
}

PROTECTED_STATE_PATHS = {
    "ticker",
    "as_of",
    "thesis_version",
    "evidence_ids",
    "hard_gates",
    "gate_assessments",
    "open_conflicts",
    "risk_budget",
    "maximum_position",
    "thesis_change_log",
}
PROTECTED_STATE_CONTAINERS = {"scenario_probabilities", "research"}


def now_iso() -> str:
    """Return an auditable, timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_ticker(value: str) -> str:
    ticker = value.strip().upper()
    if not TICKER_RE.fullmatch(ticker):
        raise DomainError(
            "ticker must be 1-15 characters using letters, numbers, '.' or '-'"
        )
    return ticker


def validate_timestamp(value: str, *, field: str = "timestamp") -> str:
    """Validate and normalize an ISO timestamp, requiring an explicit timezone."""

    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise DomainError(f"{field} must be an ISO-8601 date/time") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise DomainError(f"{field} must include a timezone offset")
    return parsed.isoformat(timespec="seconds")


def validate_date_or_timestamp(value: Any, *, field: str) -> str:
    """Accept an ISO date or a timezone-aware ISO timestamp, plus UNKNOWN."""

    if not isinstance(value, str) or not value.strip():
        raise DomainError(f"{field} must be an ISO date, date/time, or UNKNOWN")
    candidate = value.strip()
    if candidate.upper() == UNKNOWN:
        return UNKNOWN
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", candidate):
            return date.fromisoformat(candidate).isoformat()
        return validate_timestamp(candidate, field=field)
    except ValueError as exc:
        if isinstance(exc, DomainError):
            raise
        raise DomainError(f"{field} must be an ISO date, date/time, or UNKNOWN") from exc


def enum_value(enum_type: type[StrEnum], value: str, *, field: str) -> str:
    normalized = value.strip().upper().replace("_", "-")
    for item in enum_type:
        if normalized == item.value or normalized == item.name.replace("_", "-"):
            return item.value
    allowed = ", ".join(item.value for item in enum_type)
    raise DomainError(f"{field} must be one of: {allowed}")


def coerce_decision_state_value(value: Any, *, field: str) -> str:
    """Normalize a user-supplied lifecycle value to its persisted spelling."""

    if not isinstance(value, str):
        raise DomainError(f"{field} must be text")
    return enum_value(DecisionState, value, field=field)


def require_canonical_decision_state_value(value: Any, *, field: str) -> str:
    """Validate that a persisted lifecycle value already uses canonical text."""

    normalized = coerce_decision_state_value(value, field=field)
    if value != normalized:
        raise DomainError(
            f"{field} must use canonical decision value {normalized!r}, got {value!r}"
        )
    return normalized


def parse_assignment(assignment: str) -> tuple[str, str]:
    if "=" not in assignment:
        raise DomainError(f"expected KEY=VALUE, got {assignment!r}")
    key, value = assignment.split("=", 1)
    key = key.strip()
    if not key:
        raise DomainError("assignment key cannot be empty")
    return key, value.strip()


def _reject_nonfinite_json_number(constant: str) -> None:
    raise DomainError(f"non-finite JSON number {constant!r} is not supported")


def parse_jsonish(value: str) -> Any:
    """Parse JSON-looking CLI values while leaving ordinary text unchanged."""

    stripped = value.strip()
    if stripped.upper() == UNKNOWN:
        return UNKNOWN
    if stripped.lower() in {"true", "false", "null"} or (
        stripped and stripped[0] in "[{\""
    ):
        try:
            return json.loads(
                stripped,
                parse_float=str,
                parse_constant=_reject_nonfinite_json_number,
            )
        except json.JSONDecodeError:
            pass
    return stripped


def _decimal_string(value: Any, *, field: str) -> str:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise DomainError(f"{field} must be numeric or UNKNOWN") from exc
    if not result.is_finite() or result < 0:
        raise DomainError(f"{field} must be a finite non-negative number")
    if not decimal_is_in_supported_range(result):
        raise DomainError(
            f"{field} magnitude exceeds the supported decimal configuration range"
        )
    if decimal_significant_digits(result) > MAX_SUPPORTED_SIGNIFICANT_DIGITS:
        raise DomainError(
            f"{field} exceeds the supported {MAX_SUPPORTED_SIGNIFICANT_DIGITS} "
            "significant digits"
        )
    if field in PERCENT_CONFIG_FIELDS and result > Decimal("100"):
        raise DomainError(f"{field} cannot exceed 100")
    return format_decimal_exact(result)


def coerce_config_value(field: str, value: Any) -> Any:
    if field not in CONFIG_DEFAULTS:
        allowed = ", ".join(sorted(CONFIG_DEFAULTS))
        raise DomainError(f"unknown configuration field {field!r}; allowed: {allowed}")
    if isinstance(value, str) and value.strip().upper() == UNKNOWN:
        if field in BOOL_CONFIG_FIELDS:
            return False
        if field in LIST_CONFIG_FIELDS:
            return []
        return UNKNOWN
    if field in DECIMAL_CONFIG_FIELDS:
        return _decimal_string(value, field=field)
    if field in BOOL_CONFIG_FIELDS | OPTIONAL_BOOL_CONFIG_FIELDS:
        if isinstance(value, bool):
            return value
        if str(value).strip().lower() in {"1", "true", "yes", "on"}:
            return True
        if str(value).strip().lower() in {"0", "false", "no", "off"}:
            return False
        raise DomainError(f"{field} must be true or false")
    if field in LIST_CONFIG_FIELDS:
        if isinstance(value, str):
            parsed = parse_jsonish(value)
            if isinstance(parsed, list):
                value = parsed
            else:
                value = [part.strip() for part in value.split(",") if part.strip()]
        if not isinstance(value, list):
            raise DomainError(f"{field} must be a JSON array or comma-separated list")
        if field == "security_types":
            normalized_security_types: list[str] = []
            for index, security_type in enumerate(value):
                if not isinstance(security_type, str) or not security_type.strip():
                    raise DomainError(
                        f"security_types entry {index} must be non-empty text"
                    )
                normalized_security_types.append(security_type.strip().lower())
            return normalized_security_types
        return value
    if field == "max_active_positions":
        if isinstance(value, bool):
            raise DomainError("max_active_positions must be a non-negative integer")
        candidate = str(value).strip()
        if not re.fullmatch(r"\d+", candidate):
            raise DomainError("max_active_positions must be a non-negative integer")
        return int(candidate)
    if field == "market_direction":
        result = str(value).strip().lower().replace("/", "_").replace("-", "_")
        aliases = {"both": "long_short", "longshort": "long_short"}
        result = aliases.get(result, result)
        if result not in MARKET_DIRECTIONS:
            raise DomainError(
                "market_direction must be long_only, long_short, or short_only"
            )
        return result
    return str(value).strip() or UNKNOWN


def default_config() -> dict[str, Any]:
    return deepcopy(CONFIG_DEFAULTS)


def validate_execution_mandate_config(config: Any) -> None:
    """Validate the canonical mandate fields consumed by sizing services."""

    if not isinstance(config, dict):
        raise DomainError("saved configuration must be an object")

    market_direction = config.get("market_direction")
    if type(market_direction) is not str or market_direction not in MARKET_DIRECTIONS:
        raise DomainError(
            "saved market_direction must be long_only, long_short, or short_only"
        )

    security_types = config.get("security_types")
    if not isinstance(security_types, list):
        raise DomainError("saved security_types must be a list of canonical strings")
    for index, security_type in enumerate(security_types):
        if (
            type(security_type) is not str
            or not security_type
            or security_type != security_type.strip().lower()
        ):
            raise DomainError(
                "saved security_types must contain canonical non-empty strings "
                f"(invalid entry at index {index})"
            )

    for field in sorted(BOOL_CONFIG_FIELDS):
        if type(config.get(field)) is not bool:
            raise DomainError(f"saved {field} must be a boolean")


def normalize_evidence_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate and complete an evidence record at the persistence boundary."""

    if not isinstance(payload, dict):
        raise DomainError("evidence payload must be an object")
    reserved = sorted(RESERVED_EVIDENCE_FIELDS & set(payload))
    if reserved:
        raise DomainError(
            "reserved evidence field(s) are maintained by MOSAIC: "
            + ", ".join(reserved)
        )
    normalized: dict[str, Any] = {
        "source": UNKNOWN,
        "source_type": UNKNOWN,
        "source_date": UNKNOWN,
        "event_date": UNKNOWN,
        "period_covered": UNKNOWN,
        "claim": UNKNOWN,
        "raw_text": UNKNOWN,
        "evidence_type": EvidenceType.UNKNOWN.value,
        "reliability": Reliability.UNKNOWN.value,
        "thesis_direction": ThesisDirection.UNKNOWN.value,
        "materiality": Materiality.UNKNOWN.value,
        "freshness": Freshness.UNKNOWN.value,
        "locator": UNKNOWN,
        "readability": {
            "clearly_readable": UNKNOWN,
            "partially_readable": UNKNOWN,
            "unreadable": UNKNOWN,
        },
    }
    normalized.update(deepcopy(payload))
    for field in ("source", "claim", "raw_text"):
        value = normalized.get(field)
        if not isinstance(value, str) or not value.strip() or value.strip() == UNKNOWN:
            raise DomainError(f"evidence {field} must be supplied")
        normalized[field] = value.strip() if field != "raw_text" else value
    for field in ("source_type", "period_covered", "locator"):
        value = normalized.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            normalized[field] = UNKNOWN
        elif not isinstance(value, str):
            raise DomainError(f"evidence {field} must be text or UNKNOWN")
        else:
            normalized[field] = value.strip()
    normalized["evidence_type"] = enum_value(
        EvidenceType, str(normalized["evidence_type"]), field="evidence_type"
    )
    normalized["reliability"] = enum_value(
        Reliability, str(normalized["reliability"]), field="reliability"
    )
    normalized["thesis_direction"] = enum_value(
        ThesisDirection,
        str(normalized["thesis_direction"]),
        field="thesis_direction",
    )
    normalized["materiality"] = enum_value(
        Materiality, str(normalized["materiality"]), field="materiality"
    )
    normalized["freshness"] = enum_value(
        Freshness, str(normalized["freshness"]), field="freshness"
    )
    normalized["source_date"] = validate_date_or_timestamp(
        normalized["source_date"], field="source_date"
    )
    normalized["event_date"] = validate_date_or_timestamp(
        normalized["event_date"], field="event_date"
    )
    readability = normalized.get("readability")
    if not isinstance(readability, dict):
        raise DomainError("evidence readability must be an object")
    normalized["readability"] = {
        field: (
            UNKNOWN
            if readability.get(field) is None
            or (
                isinstance(readability.get(field), str)
                and not readability.get(field).strip()
            )
            else readability.get(field)
        )
        for field in ("clearly_readable", "partially_readable", "unreadable")
    }
    if any(
        not isinstance(value, str)
        for value in normalized["readability"].values()
    ):
        raise DomainError("evidence readability values must be text or UNKNOWN")
    return normalized


def initial_case_state(
    ticker: str,
    *,
    company: str = UNKNOWN,
    exchange: str = UNKNOWN,
    security_type: str = "common_stock",
    horizon: str = UNKNOWN,
    as_of: str | None = None,
) -> dict[str, Any]:
    """Create a complete, conservative case state without invented data."""

    canonical_ticker = normalize_ticker(ticker)
    timestamp = validate_timestamp(as_of, field="as_of") if as_of else now_iso()
    normalized_security_type = security_type.strip()
    if not normalized_security_type or normalized_security_type.upper() == UNKNOWN:
        normalized_security_type = UNKNOWN
    else:
        normalized_security_type = normalized_security_type.lower()
    return {
        "ticker": canonical_ticker,
        "company": company.strip() or UNKNOWN,
        "exchange": exchange.strip().upper() or UNKNOWN,
        "security_type": normalized_security_type,
        "as_of": timestamp,
        "horizon": horizon.strip() or UNKNOWN,
        "status": DecisionState.WATCH.value,
        "thesis_version": "v0.1",
        "preliminary_decision": DecisionState.NO_ACTION.value,
        "user_decision": UNKNOWN,
        "user_override_reason": UNKNOWN,
        "attractiveness": UNKNOWN,
        "evidence_confidence": UNKNOWN,
        "decision_readiness": UNKNOWN,
        "thesis": UNKNOWN,
        "anti_thesis": UNKNOWN,
        "variant_perception": UNKNOWN,
        "why_mispricing_exists": UNKNOWN,
        "catalyst_path": UNKNOWN,
        "fundamental_invalidation": UNKNOWN,
        "technical_invalidation": UNKNOWN,
        "chart_regime": UNKNOWN,
        "major_levels": [],
        "business_quality": UNKNOWN,
        "financial_condition": UNKNOWN,
        "runway": UNKNOWN,
        "dilution_risk": UNKNOWN,
        "management_quality": UNKNOWN,
        "valuation_summary": UNKNOWN,
        "sector_macro": UNKNOWN,
        "sentiment_summary": UNKNOWN,
        "portfolio_fit": UNKNOWN,
        "scenario_probabilities": {
            "bear": UNKNOWN,
            "base": UNKNOWN,
            "bull": UNKNOWN,
        },
        "hard_gates": {
            "identity_and_evidence": "UNKNOWN",
            "survival": "UNKNOWN",
            "edge": "UNKNOWN",
            "valuation_and_asymmetry": "UNKNOWN",
            "timing_and_execution": "UNKNOWN",
            "portfolio_fit": "UNKNOWN",
        },
        "gate_assessments": {
            gate: {
                "state": "UNKNOWN",
                "required": True,
                "evidence_ids": [],
                "rationale": UNKNOWN,
                "assessed_at": timestamp,
                "thesis_version": "v0.1",
            }
            for gate in (
                "identity_and_evidence",
                "survival",
                "edge",
                "valuation_and_asymmetry",
                "timing_and_execution",
                "portfolio_fit",
            )
        },
        "entry_conditions": [],
        "prohibited_entry_conditions": [],
        "risk_budget": NOT_CALCULATED,
        "maximum_position": NOT_CALCULATED,
        "add_conditions": [],
        "trim_conditions": [],
        "exit_conditions": [],
        "top_catalysts": [],
        "top_risks": [],
        "critical_unknowns": [],
        "next_best_actions": [],
        "gut_overlay": UNKNOWN,
        "evidence_ids": [],
        "open_conflicts": [],
        "thesis_change_log": [
            {
                "at": timestamp,
                "kind": "case_created",
                "version": "v0.1",
                "reason": "Initial case created; evidence not yet assessed.",
            }
        ],
        "research": {
            "price_fundamental_timeline": [],
            "business_model_summary": UNKNOWN,
            "revenue_segments": [],
            "key_operating_kpis": [],
            "industry_and_competitive_structure": UNKNOWN,
            "management_assessment": UNKNOWN,
            "financial_trend": UNKNOWN,
            "balance_sheet_assessment": UNKNOWN,
            "cash_runway": UNKNOWN,
            "dilution_and_financing_risk": UNKNOWN,
            "relevant_peers": [],
            "macro_and_sector_sensitivities": [],
            "valuation_scenarios": [],
            "market_implied_expectations": UNKNOWN,
            "technical_structure": UNKNOWN,
            "liquidity_and_volatility": UNKNOWN,
            "sentiment_and_positioning": UNKNOWN,
            "catalysts": [],
            "risks": [],
            "unknowns": [],
            "bull_case": UNKNOWN,
            "base_case": UNKNOWN,
            "bear_case": UNKNOWN,
            "decision_gates": {},
            "scorecard": {},
            "position_sizing_inputs": {},
            "monitoring_kpis": [],
            "upcoming_events": [],
            "final_outcome": UNKNOWN,
            "postmortem_lessons": [],
        },
    }


def next_thesis_version(current: str) -> str:
    match = re.fullmatch(r"v(\d+)\.(\d+)", current)
    if not match:
        raise DomainError(f"invalid thesis version {current!r}")
    major, minor = (int(value) for value in match.groups())
    return f"v{major}.{minor + 1}"


def get_path(data: dict[str, Any], path: str) -> Any:
    current: Any = data
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            raise DomainError(f"unknown state path {path!r}")
        current = current[part]
    return current


def set_path(data: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    if (
        not parts
        or parts[0] in PROTECTED_STATE_PATHS
        or (len(parts) == 1 and parts[0] in PROTECTED_STATE_CONTAINERS)
    ):
        raise DomainError(f"state path {path!r} is maintained by MOSAIC")
    current: Any = data
    for part in parts[:-1]:
        if not isinstance(current, dict) or part not in current:
            raise DomainError(f"unknown state path {path!r}")
        current = current[part]
    leaf = parts[-1]
    if not isinstance(current, dict) or leaf not in current:
        raise DomainError(f"unknown state path {path!r}")
    current[leaf] = value


def parse_state_value(path: str, raw: str) -> Any:
    value = parse_jsonish(raw)
    if path in {"status", "preliminary_decision"}:
        return coerce_decision_state_value(value, field=path)
    if path.startswith("hard_gates."):
        if not isinstance(value, str):
            raise DomainError(f"{path} must be text")
        normalized = value.strip().upper().replace("N/A", "NOT_APPLICABLE")
        normalized = normalized.replace("-", "_").replace(" ", "_")
        if normalized not in {"PASS", "FAIL", "UNKNOWN", "NOT_APPLICABLE"}:
            raise DomainError(
                f"{path} must be PASS, FAIL, UNKNOWN, or NOT_APPLICABLE"
            )
        return normalized
    return value


def validate_probability_total(state: dict[str, Any]) -> None:
    probabilities = state.get("scenario_probabilities", {})
    if not isinstance(probabilities, dict):
        raise DomainError("scenario_probabilities must be an object")
    required_keys = {"bear", "base", "bull"}
    if set(probabilities) != required_keys:
        raise DomainError("scenario_probabilities must contain bear, base, and bull")
    numeric_values: list[Decimal] = []
    contains_unknown = False
    for scenario in ("bear", "base", "bull"):
        value = probabilities[scenario]
        if value == UNKNOWN:
            contains_unknown = True
            continue
        try:
            probability = Decimal(str(value))
        except (InvalidOperation, TypeError) as exc:
            raise DomainError("scenario probabilities must be numeric or UNKNOWN") from exc
        if not probability.is_finite() or not Decimal("0") <= probability <= Decimal("100"):
            raise DomainError("each scenario probability must be between 0 and 100")
        if not decimal_is_in_supported_range(probability):
            raise DomainError("scenario probability magnitude is not supported")
        if decimal_significant_digits(probability) > MAX_SUPPORTED_SIGNIFICANT_DIGITS:
            raise DomainError(
                "scenario probabilities exceed the supported "
                f"{MAX_SUPPORTED_SIGNIFICANT_DIGITS} significant digits"
            )
        numeric_values.append(probability)
    if contains_unknown:
        return
    with localcontext() as arithmetic:
        arithmetic.prec = DECIMAL_ARITHMETIC_PRECISION
        total = sum(numeric_values, Decimal("0"))
    if total != Decimal("100"):
        raise DomainError("bear, base, and bull probabilities must sum to 100")


def evidence_ids_exist(referenced: Iterable[str], available: Iterable[str]) -> None:
    known = set(available)
    missing = [item for item in referenced if item not in known]
    if missing:
        raise DomainError(f"unknown evidence ID(s): {', '.join(missing)}")
