"""SQLite persistence for MOSAIC.

Raw evidence and revisions are append-only through this API. SQLite transactions
make evidence allocation, conflict recording, and state snapshots atomic.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable, Iterator

from .domain import (
    DomainError,
    MAX_SUPPORTED_SIGNIFICANT_DIGITS,
    PROTECTED_STATE_CONTAINERS,
    PROTECTED_STATE_PATHS,
    SCHEMA_VERSION,
    UNKNOWN,
    coerce_decision_state_value,
    coerce_config_value,
    default_config,
    decimal_is_in_supported_range,
    decimal_significant_digits,
    evidence_ids_exist,
    format_decimal_exact,
    initial_case_state,
    get_path,
    next_thesis_version,
    normalize_evidence_payload,
    normalize_ticker,
    now_iso,
    require_canonical_decision_state_value,
    set_path,
    validate_execution_mandate_config,
    validate_probability_total,
)
from .gates import (
    EXPOSURE_STATES,
    DecisionState as GateDecisionState,
    GateRecord,
    GateState,
    StandardGate,
    evaluate_decision_state,
    standard_gate_records_from_state,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS investor_config (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    config_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS config_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    revision_no INTEGER NOT NULL UNIQUE,
    config_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
    ticker TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL REFERENCES cases(ticker),
    revision_no INTEGER NOT NULL,
    reason TEXT NOT NULL,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(ticker, revision_no)
);

CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL REFERENCES cases(ticker),
    evidence_code TEXT NOT NULL,
    client_id TEXT,
    raw_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(ticker, evidence_code),
    UNIQUE(ticker, client_id)
);

CREATE TABLE IF NOT EXISTS evidence_conflicts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL REFERENCES cases(ticker),
    evidence_a TEXT NOT NULL,
    evidence_b TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN ('OPEN', 'RESOLVED')),
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT,
    UNIQUE(ticker, evidence_a, evidence_b)
);

CREATE INDEX IF NOT EXISTS idx_evidence_ticker ON evidence(ticker, id);
CREATE INDEX IF NOT EXISTS idx_revisions_ticker ON case_revisions(ticker, revision_no);
CREATE INDEX IF NOT EXISTS idx_conflicts_ticker ON evidence_conflicts(ticker, status);
"""


APPLICATION_ID = "MOSAIC_RESEARCH"
REQUIRED_TABLES = frozenset(
    {
        "metadata",
        "investor_config",
        "config_revisions",
        "cases",
        "case_revisions",
        "evidence",
        "evidence_conflicts",
    }
)
REQUIRED_TABLE_COLUMNS = {
    "metadata": {"key", "value"},
    "investor_config": {"singleton", "config_json", "updated_at"},
    "config_revisions": {
        "id",
        "revision_no",
        "config_json",
        "reason",
        "created_at",
    },
    "cases": {"ticker", "state_json", "created_at", "updated_at"},
    "case_revisions": {
        "id",
        "ticker",
        "revision_no",
        "reason",
        "state_json",
        "created_at",
    },
    "evidence": {
        "id",
        "ticker",
        "evidence_code",
        "client_id",
        "raw_hash",
        "payload_json",
        "created_at",
    },
    "evidence_conflicts": {
        "id",
        "ticker",
        "evidence_a",
        "evidence_b",
        "reason",
        "status",
        "created_at",
        "resolved_at",
        "resolution",
    },
}


NUMERIC_STATE_PATHS = frozenset(
    {
        "attractiveness",
        "evidence_confidence",
        "decision_readiness",
        "scenario_probabilities.bear",
        "scenario_probabilities.base",
        "scenario_probabilities.bull",
    }
)


def _dump(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def _load(value: str) -> Any:
    return json.loads(value)


class MosaicStore:
    """Durable repository for investor configuration and research cases."""

    def __init__(self, path: str | Path = ".mosaic/mosaic.db") -> None:
        self.path = Path(path)

    @staticmethod
    def _database_tables(connection: sqlite3.Connection) -> set[str]:
        return {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }

    @staticmethod
    def _validate_database_identity(
        connection: sqlite3.Connection, tables: set[str]
    ) -> None:
        """Fail closed unless an existing database is a complete MOSAIC store."""

        try:
            marker_rows = connection.execute(
                "SELECT key, value FROM metadata "
                "WHERE key IN ('application_id', 'schema_version')"
            ).fetchall()
        except sqlite3.Error as exc:
            raise DomainError("database metadata is incompatible with MOSAIC") from exc
        markers = {row["key"]: row["value"] for row in marker_rows}
        if markers.get("application_id") != APPLICATION_ID:
            raise DomainError("database is not identified as a MOSAIC store")
        found_version = markers.get("schema_version", "UNKNOWN")
        if found_version != str(SCHEMA_VERSION):
            raise DomainError(
                f"database schema version is {found_version}; "
                f"this build supports {SCHEMA_VERSION}"
            )
        missing_tables = sorted(REQUIRED_TABLES - tables)
        if missing_tables:
            raise DomainError(
                "MOSAIC database is incomplete; missing tables: "
                + ", ".join(missing_tables)
            )
        for table, required_columns in REQUIRED_TABLE_COLUMNS.items():
            try:
                actual_columns = {
                    row["name"]
                    for row in connection.execute(
                        f"PRAGMA table_info({table})"
                    ).fetchall()
                }
            except sqlite3.Error as exc:
                raise DomainError(
                    f"MOSAIC database schema is incompatible at table {table}"
                ) from exc
            missing_columns = sorted(required_columns - actual_columns)
            if missing_columns:
                raise DomainError(
                    f"MOSAIC database schema is incompatible; table {table} "
                    "is missing columns: "
                    + ", ".join(missing_columns)
                )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 5000")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> dict[str, Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        try:
            # Serialize the complete preflight-and-create sequence. SQLite DDL is
            # transactional when executed statement-by-statement; executescript()
            # would implicitly commit before running the schema and reopen the
            # initialization race this transaction is intended to close.
            connection.execute("BEGIN IMMEDIATE")
            existing_tables = self._database_tables(connection)
            if "metadata" in existing_tables:
                self._validate_database_identity(connection, existing_tables)
            elif existing_tables:
                raise DomainError(
                    "refusing to initialize an unversioned database with existing tables"
                )

            for statement in SCHEMA_SQL.split(";"):
                if statement.strip():
                    connection.execute(statement)
            connection.execute(
                "INSERT OR IGNORE INTO metadata(key, value) VALUES('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            connection.execute(
                "INSERT OR IGNORE INTO metadata(key, value) VALUES('application_id', ?)",
                (APPLICATION_ID,),
            )
            row = connection.execute(
                "SELECT config_json FROM investor_config WHERE singleton = 1"
            ).fetchone()
            if row is None:
                timestamp = now_iso()
                config = default_config()
                serialized = _dump(config)
                connection.execute(
                    "INSERT INTO investor_config(singleton, config_json, updated_at) "
                    "VALUES(1, ?, ?)",
                    (serialized, timestamp),
                )
                connection.execute(
                    "INSERT INTO config_revisions(revision_no, config_json, reason, created_at) "
                    "VALUES(1, ?, ?, ?)",
                    (serialized, "Initial configuration", timestamp),
                )
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()
        return {
            "database": str(self.path.resolve()),
            "schema_version": SCHEMA_VERSION,
            "initialized": True,
            "as_of": now_iso(),
        }

    def _require_initialized(self) -> None:
        if not self.path.exists():
            raise DomainError("database is not initialized; run 'mosaic init' first")
        connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        try:
            tables = self._database_tables(connection)
            if "metadata" not in tables:
                raise DomainError("database is not initialized; run 'mosaic init' first")
            self._validate_database_identity(connection, tables)
        except sqlite3.Error as exc:
            raise DomainError("database is invalid; run 'mosaic init' on a new path") from exc
        finally:
            connection.close()

    def get_config(self) -> dict[str, Any]:
        self._require_initialized()
        with self._connect() as connection:
            row = connection.execute(
                "SELECT config_json FROM investor_config WHERE singleton = 1"
            ).fetchone()
        if row is None:
            raise DomainError("investor configuration is missing")
        config = _load(row["config_json"])
        validate_execution_mandate_config(config)
        return config

    def update_config(
        self, changes: dict[str, Any], *, reason: str = "Configuration updated"
    ) -> dict[str, Any]:
        self._require_initialized()
        if not changes:
            raise DomainError("at least one configuration change is required")
        normalized_reason = reason.strip()
        if not normalized_reason:
            raise DomainError("configuration update reason cannot be empty")
        normalized_changes = {
            field: coerce_config_value(field, value)
            for field, value in changes.items()
        }
        timestamp = now_iso()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT config_json FROM investor_config WHERE singleton = 1"
            ).fetchone()
            if row is None:
                raise DomainError("investor configuration is missing")
            config = _load(row["config_json"])
            config.update(normalized_changes)
            validate_execution_mandate_config(config)
            initial_limit = config.get("max_initial_position_pct", UNKNOWN)
            full_limit = config.get("max_full_position_pct", UNKNOWN)
            if (
                initial_limit != UNKNOWN
                and full_limit != UNKNOWN
                and Decimal(str(initial_limit)) > Decimal(str(full_limit))
            ):
                raise DomainError(
                    "max_initial_position_pct cannot exceed max_full_position_pct"
                )
            revision = connection.execute(
                "SELECT COALESCE(MAX(revision_no), 0) + 1 FROM config_revisions"
            ).fetchone()[0]
            serialized = _dump(config)
            connection.execute(
                "UPDATE investor_config SET config_json = ?, updated_at = ? "
                "WHERE singleton = 1",
                (serialized, timestamp),
            )
            connection.execute(
                "INSERT INTO config_revisions(revision_no, config_json, reason, created_at) "
                "VALUES(?, ?, ?, ?)",
                (revision, serialized, normalized_reason, timestamp),
            )
        return config

    def create_case(
        self,
        ticker: str,
        *,
        company: str = UNKNOWN,
        exchange: str = UNKNOWN,
        security_type: str = "common_stock",
        horizon: str = UNKNOWN,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        self._require_initialized()
        state = initial_case_state(
            ticker,
            company=company,
            exchange=exchange,
            security_type=security_type,
            horizon=horizon,
            as_of=as_of,
        )
        timestamp = state["as_of"]
        serialized = _dump(state)
        try:
            with self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO cases(ticker, state_json, created_at, updated_at) "
                    "VALUES(?, ?, ?, ?)",
                    (state["ticker"], serialized, timestamp, timestamp),
                )
                connection.execute(
                    "INSERT INTO case_revisions"
                    "(ticker, revision_no, reason, state_json, created_at) "
                    "VALUES(?, 1, ?, ?, ?)",
                    (state["ticker"], "Case created", serialized, timestamp),
                )
        except sqlite3.IntegrityError as exc:
            raise DomainError(f"case {state['ticker']} already exists") from exc
        return state

    def get_case(self, ticker: str) -> dict[str, Any]:
        self._require_initialized()
        canonical = normalize_ticker(ticker)
        with self._connect() as connection:
            row = connection.execute(
                "SELECT state_json FROM cases WHERE ticker = ?", (canonical,)
            ).fetchone()
            if row is None:
                raise DomainError(f"case {canonical} does not exist")
            state = _load(row["state_json"])
            self._verify_passed_gate_evidence(connection, canonical, state)
        return state

    def list_cases(self) -> list[dict[str, Any]]:
        self._require_initialized()
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT ticker, state_json FROM cases ORDER BY ticker"
            ).fetchall()
            states: list[dict[str, Any]] = []
            for row in rows:
                state = _load(row["state_json"])
                self._verify_passed_gate_evidence(
                    connection, row["ticker"], state
                )
                states.append(state)
        return states

    def get_workspace_snapshot(
        self, ticker: str | None = None
    ) -> dict[str, Any]:
        """Read config, cases, evidence, and history from one SQLite snapshot.

        Dashboard consumers must not compose these surfaces from independent
        connections: evidence ingestion updates the current case and revision in
        the same write transaction, and mixing pre- and post-write reads could
        otherwise display a decision that never existed.
        """

        self._require_initialized()
        canonical = normalize_ticker(ticker) if ticker is not None else None
        with self._connect() as connection:
            connection.execute("BEGIN")
            config_row = connection.execute(
                "SELECT config_json FROM investor_config WHERE singleton = 1"
            ).fetchone()
            if config_row is None:
                raise DomainError("investor configuration is missing")
            configuration = _load(config_row["config_json"])
            validate_execution_mandate_config(configuration)

            if canonical is None:
                case_rows = connection.execute(
                    "SELECT ticker, state_json FROM cases ORDER BY ticker"
                ).fetchall()
            else:
                case_rows = connection.execute(
                    "SELECT ticker, state_json FROM cases WHERE ticker = ?",
                    (canonical,),
                ).fetchall()
                if not case_rows:
                    raise DomainError(f"case {canonical} does not exist")

            cases: list[dict[str, Any]] = []
            for case_row in case_rows:
                case_ticker = case_row["ticker"]
                state = _load(case_row["state_json"])
                self._verify_passed_gate_evidence(
                    connection, case_ticker, state
                )
                evidence_rows = connection.execute(
                    "SELECT ticker, evidence_code, client_id, raw_hash, "
                    "payload_json, created_at FROM evidence "
                    "WHERE ticker = ? ORDER BY id",
                    (case_ticker,),
                ).fetchall()
                evidence = [
                    self._verify_evidence_row(row) for row in evidence_rows
                ]
                history_rows = connection.execute(
                    "SELECT revision_no, reason, created_at, state_json "
                    "FROM case_revisions WHERE ticker = ? ORDER BY revision_no",
                    (case_ticker,),
                ).fetchall()
                if not history_rows:
                    raise DomainError(f"case {case_ticker} has no revision history")
                history: list[dict[str, Any]] = []
                for row in history_rows:
                    revision_state = _load(row["state_json"])
                    history.append(
                        {
                            "revision": row["revision_no"],
                            "reason": row["reason"],
                            "created_at": row["created_at"],
                            "thesis_version": revision_state["thesis_version"],
                            "state": revision_state,
                        }
                    )
                cases.append(
                    {
                        "state": state,
                        "evidence": evidence,
                        "history": history,
                    }
                )
        return {"configuration": configuration, "cases": cases}

    @staticmethod
    def _next_revision(connection: sqlite3.Connection, ticker: str) -> int:
        return int(
            connection.execute(
                "SELECT COALESCE(MAX(revision_no), 0) + 1 "
                "FROM case_revisions WHERE ticker = ?",
                (ticker,),
            ).fetchone()[0]
        )

    @classmethod
    def _save_revision(
        cls,
        connection: sqlite3.Connection,
        ticker: str,
        state: dict[str, Any],
        *,
        reason: str,
        timestamp: str,
    ) -> int:
        revision = cls._next_revision(connection, ticker)
        serialized = _dump(state)
        connection.execute(
            "UPDATE cases SET state_json = ?, updated_at = ? WHERE ticker = ?",
            (serialized, timestamp, ticker),
        )
        connection.execute(
            "INSERT INTO case_revisions"
            "(ticker, revision_no, reason, state_json, created_at) "
            "VALUES(?, ?, ?, ?, ?)",
            (ticker, revision, reason, serialized, timestamp),
        )
        return revision

    @staticmethod
    def _gate_records(state: dict[str, Any]) -> tuple[GateRecord, ...]:
        return standard_gate_records_from_state(state, fail_closed=True)

    @staticmethod
    def _is_unknown(value: Any) -> bool:
        return (
            value is None
            or isinstance(value, bool)
            or value == []
            or value == {}
            or (isinstance(value, str) and (not value.strip() or value.strip().upper() == UNKNOWN))
        )

    @staticmethod
    def _has_substantive_text(value: Any) -> bool:
        return (
            isinstance(value, str)
            and bool(value.strip())
            and value.strip().upper() != UNKNOWN
        )

    @staticmethod
    def _contains_null(value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, dict):
            return any(MosaicStore._contains_null(item) for item in value.values())
        if isinstance(value, list):
            return any(MosaicStore._contains_null(item) for item in value)
        return False

    @staticmethod
    def _state_values_equal(left: Any, right: Any) -> bool:
        """Compare state values without Python's bool/int equality coercion."""

        if type(left) is not type(right):
            return False
        if isinstance(left, dict):
            return left.keys() == right.keys() and all(
                MosaicStore._state_values_equal(left[key], right[key])
                for key in left
            )
        if isinstance(left, list):
            return len(left) == len(right) and all(
                MosaicStore._state_values_equal(first, second)
                for first, second in zip(left, right, strict=True)
            )
        return bool(left == right)

    @staticmethod
    def _validate_nested_state_value(value: Any, *, path: str) -> None:
        """Keep generic containers portable and free of binary floats."""

        if isinstance(value, float) or isinstance(value, Decimal):
            raise DomainError(
                f"{path} nested decimal values must be supplied as exact strings"
            )
        if isinstance(value, (str, int, bool)):
            return
        if isinstance(value, list):
            for item in value:
                MosaicStore._validate_nested_state_value(item, path=path)
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if not isinstance(key, str):
                    raise DomainError(f"{path} object keys must be text")
                MosaicStore._validate_nested_state_value(item, path=path)
            return
        raise DomainError(f"{path} contains a non-portable value")

    @staticmethod
    def _normalize_state_value_shape(
        path: str, existing_value: Any, value: Any
    ) -> Any:
        """Preserve the declared shape of a complete case-state field."""

        if path in {"status", "preliminary_decision"}:
            return coerce_decision_state_value(value, field=path)

        if path in NUMERIC_STATE_PATHS:
            if isinstance(value, str) and value.strip().upper() == UNKNOWN:
                return UNKNOWN
            if isinstance(value, (bool, dict, list)):
                raise DomainError(f"{path} must be numeric or UNKNOWN")
            try:
                numeric = Decimal(str(value))
            except (InvalidOperation, TypeError, ValueError) as exc:
                raise DomainError(f"{path} must be numeric or UNKNOWN") from exc
            if not numeric.is_finite():
                raise DomainError(f"{path} must be finite numeric data or UNKNOWN")
            if not decimal_is_in_supported_range(numeric):
                raise DomainError(
                    f"{path} exceeds the supported numeric magnitude"
                )
            if decimal_significant_digits(numeric) > MAX_SUPPORTED_SIGNIFICANT_DIGITS:
                raise DomainError(
                    f"{path} exceeds the supported "
                    f"{MAX_SUPPORTED_SIGNIFICANT_DIGITS} significant digits"
                )
            if path.startswith("scenario_probabilities.") and not (
                Decimal("0") <= numeric <= Decimal("100")
            ):
                raise DomainError(
                    "each scenario probability must be between 0 and 100"
                )
            return format_decimal_exact(numeric)

        if isinstance(existing_value, list):
            if not isinstance(value, list):
                raise DomainError(f"{path} must remain a list")
            MosaicStore._validate_nested_state_value(value, path=path)
            return value
        if isinstance(existing_value, dict):
            if not isinstance(value, dict):
                raise DomainError(f"{path} must remain an object")
            MosaicStore._validate_nested_state_value(value, path=path)
            return value
        if not isinstance(value, str):
            raise DomainError(f"{path} must remain text")
        return value

    @classmethod
    def _missing_gate_prerequisites(
        cls, state: dict[str, Any], gate_id: str
    ) -> list[str]:
        required_fields: dict[str, tuple[str, ...]] = {
            "identity_and_evidence": ("company", "exchange", "security_type"),
            "survival": ("financial_condition", "dilution_risk"),
            "edge": (
                "thesis",
                "anti_thesis",
                "variant_perception",
                "why_mispricing_exists",
                "fundamental_invalidation",
            ),
            "valuation_and_asymmetry": ("valuation_summary",),
            "timing_and_execution": ("entry_conditions", "technical_invalidation"),
            "portfolio_fit": ("portfolio_fit",),
        }
        missing: list[str] = []
        for field in required_fields[gate_id]:
            value = state.get(field)
            if field == "entry_conditions":
                valid_entries = (
                    isinstance(value, list)
                    and bool(value)
                    and all(cls._has_substantive_text(item) for item in value)
                )
                if not valid_entries:
                    missing.append(field)
            elif not cls._has_substantive_text(value):
                missing.append(field)
        if gate_id == "valuation_and_asymmetry":
            probabilities = state.get("scenario_probabilities", {})
            if not isinstance(probabilities, dict) or any(
                cls._is_unknown(probabilities.get(scenario))
                for scenario in ("bear", "base", "bull")
            ):
                missing.append("scenario_probabilities")
            else:
                validate_probability_total(state)
        return missing

    @staticmethod
    def _downgrade_blocked_exposure(state: dict[str, Any]) -> bool:
        """Keep adverse evidence recordable by removing stale actionability."""

        changed = False
        replacements = {"status": "WATCH", "preliminary_decision": "NO ACTION"}
        for field, replacement in replacements.items():
            try:
                normalized = coerce_decision_state_value(state.get(field), field=field)
                current = GateDecisionState(normalized)
            except (DomainError, ValueError):
                state[field] = replacement
                changed = True
                continue
            if state[field] != normalized:
                state[field] = normalized
                changed = True
            if current not in EXPOSURE_STATES:
                continue
            evaluation = evaluate_decision_state(
                current, MosaicStore._gate_records(state)
            )
            if not evaluation.allowed:
                state[field] = replacement
                changed = True
        return changed

    @staticmethod
    def _invalidate_gates(
        state: dict[str, Any],
        gate_ids: Iterable[str],
        *,
        rationale: str,
        timestamp: str,
        evidence_ids: Iterable[str] = (),
    ) -> None:
        cited = list(evidence_ids)
        for gate_id in gate_ids:
            state["hard_gates"][gate_id] = "UNKNOWN"
            state["gate_assessments"][gate_id] = {
                "state": "UNKNOWN",
                "required": True,
                "evidence_ids": cited,
                "rationale": rationale,
                "assessed_at": timestamp,
                "thesis_version": state["thesis_version"],
            }

    def update_case(
        self,
        ticker: str,
        changes: dict[str, Any],
        *,
        reason: str,
        thesis_change: bool = False,
    ) -> dict[str, Any]:
        """Apply validated path changes and append a complete state snapshot."""

        self._require_initialized()
        canonical = normalize_ticker(ticker)
        if not changes:
            raise DomainError("at least one case change is required")
        normalized_reason = reason.strip()
        if not normalized_reason:
            raise DomainError("case update reason cannot be empty")
        if thesis_change and "thesis" not in changes:
            raise DomainError("--thesis-change requires a thesis update")
        timestamp = now_iso()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state_json FROM cases WHERE ticker = ?", (canonical,)
            ).fetchone()
            if row is None:
                raise DomainError(f"case {canonical} does not exist")
            state = _load(row["state_json"])
            previous_thesis = state.get("thesis", UNKNOWN)
            changed_paths: set[str] = set()
            for path, value in changes.items():
                if self._contains_null(value):
                    raise DomainError(
                        f"{path} cannot contain null; use UNKNOWN for missing values"
                    )
                if path in {"company", "exchange", "security_type"}:
                    if not isinstance(value, str) or not value.strip():
                        raise DomainError(f"{path} must be non-empty text or UNKNOWN")
                path_parts = path.split(".")
                if path_parts[0] in PROTECTED_STATE_PATHS or (
                    len(path_parts) == 1
                    and path_parts[0] in PROTECTED_STATE_CONTAINERS
                ):
                    # Delegate to the domain setter for its canonical error and
                    # keep all MOSAIC-managed paths behind one protection rule.
                    set_path(state, path, value)
                existing_value = get_path(state, path)
                normalized_value = self._normalize_state_value_shape(
                    path, existing_value, value
                )
                if not self._state_values_equal(existing_value, normalized_value):
                    changed_paths.add(path)
                set_path(state, path, normalized_value)
            for decision_field in ("status", "preliminary_decision"):
                normalized_decision = coerce_decision_state_value(
                    state.get(decision_field), field=decision_field
                )
                if not self._state_values_equal(
                    state.get(decision_field), normalized_decision
                ):
                    changed_paths.add(decision_field)
                state[decision_field] = normalized_decision
            thesis_was_changed = (
                "thesis" in changed_paths
            )
            if thesis_was_changed and previous_thesis != UNKNOWN:
                if not thesis_change:
                    raise DomainError(
                        "changing an established thesis requires --thesis-change"
                    )
                state["thesis_version"] = next_thesis_version(state["thesis_version"])
            identity_fields = {"company", "exchange", "security_type"}
            administrative_fields = {
                "status",
                "preliminary_decision",
                "user_decision",
                "user_override_reason",
                "attractiveness",
                "evidence_confidence",
                "decision_readiness",
                "gut_overlay",
                "next_best_actions",
            }
            changed_roots = {path.split(".", 1)[0] for path in changed_paths}
            gates_invalidated = False
            if changed_roots & identity_fields:
                self._invalidate_gates(
                    state,
                    (item.value for item in StandardGate),
                    rationale="Security identity changed; every hard gate must be reassessed",
                    timestamp=timestamp,
                )
                gates_invalidated = True
            elif changed_roots - administrative_fields:
                self._invalidate_gates(
                    state,
                    (
                        "survival",
                        "edge",
                        "valuation_and_asymmetry",
                        "timing_and_execution",
                        "portfolio_fit",
                    ),
                    rationale="Decision-relevant case inputs changed; gate must be reassessed",
                    timestamp=timestamp,
                )
                gates_invalidated = True
            if gates_invalidated:
                explicitly_changed_decisions = {
                    field: state[field]
                    for field in ("status", "preliminary_decision")
                    if field in changed_paths
                }
                self._downgrade_blocked_exposure(state)
                state.update(explicitly_changed_decisions)
            state["as_of"] = timestamp
            validate_probability_total(state)
            gate_records = self._gate_records(state)
            for decision_field in ("status", "preliminary_decision"):
                evaluation = evaluate_decision_state(
                    state[decision_field], gate_records
                )
                if not evaluation.allowed:
                    blockers = ", ".join(evaluation.blocking_gate_ids)
                    raise DomainError(
                        f"{decision_field} {state[decision_field]} is blocked by "
                        f"required gates: {blockers}"
                    )
            state["thesis_change_log"].append(
                {
                    "at": timestamp,
                    "kind": "thesis_changed" if thesis_was_changed else "case_updated",
                    "version": state["thesis_version"],
                    "reason": normalized_reason,
                    "changed_paths": sorted(changed_paths),
                }
            )
            self._save_revision(
                connection,
                canonical,
                state,
                reason=normalized_reason,
                timestamp=timestamp,
            )
        return state

    def assess_gate(
        self,
        ticker: str,
        gate_id: str,
        gate_state: str,
        *,
        rationale: str,
        evidence_ids: Iterable[str] = (),
        required: bool = True,
    ) -> dict[str, Any]:
        """Record one evidence-linked hard-gate assessment atomically."""

        self._require_initialized()
        canonical = normalize_ticker(ticker)
        try:
            canonical_gate = StandardGate(gate_id.strip().lower()).value
        except ValueError as exc:
            allowed = ", ".join(item.value for item in StandardGate)
            raise DomainError(f"gate must be one of: {allowed}") from exc
        try:
            normalized_state = GateState(
                gate_state.strip().upper().replace("-", "_").replace(" ", "_")
            )
        except ValueError as exc:
            allowed = ", ".join(item.value for item in GateState)
            raise DomainError(f"gate state must be one of: {allowed}") from exc
        if not required:
            raise DomainError("the six standard hard gates cannot be marked optional")
        if normalized_state is GateState.NOT_APPLICABLE:
            raise DomainError(
                "the six standard hard gates require PASS, FAIL, or UNKNOWN"
            )
        normalized_evidence = tuple(dict.fromkeys(item.strip() for item in evidence_ids))
        if any(not item for item in normalized_evidence):
            raise DomainError("evidence IDs must be non-empty")
        normalized_rationale = rationale.strip()
        if not normalized_rationale or normalized_rationale.upper() == UNKNOWN:
            raise DomainError("gate rationale must be substantive text, not UNKNOWN")
        if normalized_state is GateState.PASS and not normalized_evidence:
            raise DomainError("a PASS gate requires at least one supporting evidence ID")

        timestamp = now_iso()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state_json FROM cases WHERE ticker = ?", (canonical,)
            ).fetchone()
            if row is None:
                raise DomainError(f"case {canonical} does not exist")
            available_rows = connection.execute(
                "SELECT ticker, evidence_code, client_id, raw_hash, payload_json, "
                "created_at FROM evidence WHERE ticker = ?",
                (canonical,),
            ).fetchall()
            available = [item["evidence_code"] for item in available_rows]
            evidence_ids_exist(normalized_evidence, available)
            cited = set(normalized_evidence)
            for evidence_row in available_rows:
                if evidence_row["evidence_code"] in cited:
                    self._verify_evidence_row(evidence_row)
            state = _load(row["state_json"])
            if normalized_state is GateState.PASS:
                missing_prerequisites = self._missing_gate_prerequisites(
                    state, canonical_gate
                )
                if missing_prerequisites:
                    raise DomainError(
                        f"{canonical_gate} cannot PASS until these fields are supplied: "
                        f"{', '.join(missing_prerequisites)}"
                    )
            if (
                canonical_gate == StandardGate.IDENTITY_AND_EVIDENCE.value
                and normalized_state is GateState.PASS
            ):
                missing_identity = [
                    field
                    for field in ("company", "exchange", "security_type")
                    if not isinstance(state.get(field), str)
                    or not state[field].strip()
                    or state[field].strip().upper() == UNKNOWN
                ]
                if missing_identity:
                    raise DomainError(
                        "identity_and_evidence cannot PASS while identity fields are "
                        f"UNKNOWN: {', '.join(missing_identity)}"
                    )
                if state.get("open_conflicts"):
                    raise DomainError(
                        "identity_and_evidence cannot PASS while evidence conflicts are open"
                    )
            record = GateRecord(
                canonical_gate,
                normalized_state,
                required=required,
                evidence_ids=normalized_evidence,
                rationale=normalized_rationale,
            )
            state["hard_gates"][canonical_gate] = record.state.value
            state["gate_assessments"][canonical_gate] = {
                "state": record.state.value,
                "required": record.required,
                "evidence_ids": list(record.evidence_ids),
                "rationale": record.rationale,
                "assessed_at": timestamp,
                "thesis_version": state["thesis_version"],
            }
            downgraded = self._downgrade_blocked_exposure(state)
            state["as_of"] = timestamp
            state["thesis_change_log"].append(
                {
                    "at": timestamp,
                    "kind": "gate_assessed",
                    "version": state["thesis_version"],
                    "gate": canonical_gate,
                    "gate_state": record.state.value,
                    "evidence_ids": list(record.evidence_ids),
                    "actionability_downgraded": downgraded,
                    "reason": normalized_rationale,
                }
            )
            self._save_revision(
                connection,
                canonical,
                state,
                reason=f"Gate {canonical_gate} assessed {record.state.value}",
                timestamp=timestamp,
            )
        return state

    @staticmethod
    def _verify_evidence_row(row: sqlite3.Row) -> dict[str, Any]:
        evidence_code = row["evidence_code"]
        try:
            record = _load(row["payload_json"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise DomainError(
                f"evidence {evidence_code} failed integrity verification"
            ) from exc
        if not isinstance(record, dict):
            raise DomainError(
                f"evidence {evidence_code} failed integrity verification"
            )

        raw_text = record.get("raw_text")
        if not isinstance(raw_text, str):
            raise DomainError(
                f"evidence {evidence_code} failed integrity verification"
            )
        raw_text_hash = sha256(raw_text.encode("utf-8")).hexdigest()
        if record.get("raw_hash") != f"sha256:{raw_text_hash}":
            raise DomainError(
                f"evidence {evidence_code} failed integrity verification"
            )

        canonical_record = dict(record)
        claimed_record_hash = canonical_record.pop("record_hash", None)
        calculated_record_hash = sha256(
            _dump(canonical_record).encode("utf-8")
        ).hexdigest()
        metadata_matches = (
            record.get("ticker") == row["ticker"]
            and record.get("id") == evidence_code
            and record.get("client_id") == row["client_id"]
            and record.get("ingested_at") == row["created_at"]
        )
        if (
            not metadata_matches
            or claimed_record_hash != f"sha256:{calculated_record_hash}"
            or row["raw_hash"] != calculated_record_hash
        ):
            raise DomainError(
                f"evidence {evidence_code} failed integrity verification"
            )
        return record

    @classmethod
    def _verify_passed_gate_evidence(
        cls,
        connection: sqlite3.Connection,
        ticker: str,
        state: dict[str, Any],
    ) -> None:
        """Verify every evidence record currently underwriting a passed gate."""

        for field in ("status", "preliminary_decision"):
            require_canonical_decision_state_value(state.get(field), field=field)
        try:
            records = standard_gate_records_from_state(state)
        except (KeyError, TypeError, ValueError) as exc:
            raise DomainError(f"case hard-gate state is invalid: {exc}") from exc

        cited: list[str] = []
        for record in records:
            if record.state is not GateState.PASS:
                continue
            for evidence_id in record.evidence_ids:
                if evidence_id not in cited:
                    cited.append(evidence_id)
        if not cited:
            return
        rows = connection.execute(
            "SELECT ticker, evidence_code, client_id, raw_hash, payload_json, "
            "created_at FROM evidence WHERE ticker = ?",
            (ticker,),
        ).fetchall()
        by_code = {row["evidence_code"]: row for row in rows}
        evidence_ids_exist(cited, by_code)
        for evidence_id in cited:
            cls._verify_evidence_row(by_code[evidence_id])

    def add_evidence(
        self,
        ticker: str,
        payload: dict[str, Any],
        *,
        client_id: str | None = None,
        conflicts_with: Iterable[str] = (),
        conflict_reason: str = "Conflicting claims require resolution",
    ) -> tuple[dict[str, Any], bool]:
        """Append evidence and return ``(evidence, created)``.

        A caller-supplied ``client_id`` is an idempotency key. Replays return the
        existing record without changing the case or allocating a new evidence ID.
        """

        self._require_initialized()
        canonical = normalize_ticker(ticker)
        timestamp = now_iso()
        if client_id is None:
            normalized_client_id = None
        elif not isinstance(client_id, str) or not client_id.strip():
            raise DomainError("client_id cannot be blank; supply non-empty text")
        else:
            normalized_client_id = client_id.strip()
        normalized_payload = normalize_evidence_payload(payload)
        raw_text = normalized_payload["raw_text"]
        raw_text_hash = sha256(raw_text.encode("utf-8")).hexdigest()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            case_row = connection.execute(
                "SELECT state_json FROM cases WHERE ticker = ?", (canonical,)
            ).fetchone()
            if case_row is None:
                raise DomainError(f"case {canonical} does not exist")
            available_rows = connection.execute(
                "SELECT evidence_code FROM evidence WHERE ticker = ?", (canonical,)
            ).fetchall()
            available = [row["evidence_code"] for row in available_rows]
            referenced: list[str] = []
            for item in conflicts_with:
                if not isinstance(item, str) or not item.strip():
                    raise DomainError("conflicting evidence IDs must be non-empty strings")
                normalized_id = item.strip().upper()
                if normalized_id not in referenced:
                    referenced.append(normalized_id)
            evidence_ids_exist(referenced, available)
            if not isinstance(conflict_reason, str):
                raise DomainError("conflict reason must be text")
            normalized_conflict_reason = conflict_reason.strip()
            if referenced and not normalized_conflict_reason:
                raise DomainError("conflict reason cannot be empty")
            effective_conflict_reason = (
                normalized_conflict_reason if referenced else UNKNOWN
            )

            if normalized_client_id:
                existing = connection.execute(
                    "SELECT ticker, evidence_code, client_id, raw_hash, "
                    "payload_json, created_at FROM evidence "
                    "WHERE ticker = ? AND client_id = ?",
                    (canonical, normalized_client_id),
                ).fetchone()
                if existing is not None:
                    existing_evidence = self._verify_evidence_row(existing)
                    generated_fields = {
                        "id",
                        "ticker",
                        "client_id",
                        "raw_hash",
                        "record_hash",
                        "ingested_at",
                        "conflicts_with",
                        "conflict_reason",
                    }
                    original_payload = {
                        key: value
                        for key, value in existing_evidence.items()
                        if key not in generated_fields
                    }
                    if not self._state_values_equal(
                        original_payload, normalized_payload
                    ):
                        raise DomainError(
                            "client_id was already used with a different evidence payload"
                        )
                    if (
                        existing_evidence.get("conflicts_with", []) != referenced
                        or existing_evidence.get("conflict_reason", UNKNOWN)
                        != effective_conflict_reason
                    ):
                        raise DomainError(
                            "client_id was already used with different conflict metadata"
                        )
                    return existing_evidence, False
            next_number = int(
                connection.execute(
                    "SELECT COALESCE(MAX(CAST(SUBSTR(evidence_code, 2) AS INTEGER)), 0) + 1 "
                    "FROM evidence WHERE ticker = ?",
                    (canonical,),
                ).fetchone()[0]
            )
            evidence_code = f"E{next_number:03d}"
            evidence = deepcopy(normalized_payload)
            evidence.update(
                {
                    "id": evidence_code,
                    "ticker": canonical,
                    "client_id": normalized_client_id,
                    "raw_hash": f"sha256:{raw_text_hash}",
                    "ingested_at": timestamp,
                    "conflicts_with": referenced,
                    "conflict_reason": effective_conflict_reason,
                }
            )
            record_hash = sha256(_dump(evidence).encode("utf-8")).hexdigest()
            evidence["record_hash"] = f"sha256:{record_hash}"
            connection.execute(
                "INSERT INTO evidence"
                "(ticker, evidence_code, client_id, raw_hash, payload_json, created_at) "
                "VALUES(?, ?, ?, ?, ?, ?)",
                (
                    canonical,
                    evidence_code,
                    normalized_client_id,
                    record_hash,
                    _dump(evidence),
                    timestamp,
                ),
            )

            state = _load(case_row["state_json"])
            state["evidence_ids"].append(evidence_code)
            state["as_of"] = timestamp
            staled_gates: list[str] = []
            for gate_id in (
                "survival",
                "edge",
                "valuation_and_asymmetry",
                "timing_and_execution",
                "portfolio_fit",
            ):
                if state["hard_gates"][gate_id] != "UNKNOWN":
                    staled_gates.append(gate_id)
                state["hard_gates"][gate_id] = "UNKNOWN"
                state["gate_assessments"][gate_id] = {
                    "state": "UNKNOWN",
                    "required": True,
                    "evidence_ids": [evidence_code],
                    "rationale": f"New evidence {evidence_code} has not been evaluated against this gate",
                    "assessed_at": timestamp,
                    "thesis_version": state["thesis_version"],
                }
            if referenced:
                for other in referenced:
                    first, second = sorted((other, evidence_code))
                    connection.execute(
                        "INSERT OR IGNORE INTO evidence_conflicts"
                        "(ticker, evidence_a, evidence_b, reason, status, created_at) "
                        "VALUES(?, ?, ?, ?, 'OPEN', ?)",
                        (canonical, first, second, normalized_conflict_reason, timestamp),
                    )
                state["hard_gates"]["identity_and_evidence"] = "UNKNOWN"
                state["gate_assessments"]["identity_and_evidence"] = {
                    "state": "UNKNOWN",
                    "required": True,
                    "evidence_ids": [*referenced, evidence_code],
                    "rationale": "Open evidence conflict requires resolution",
                    "assessed_at": timestamp,
                    "thesis_version": state["thesis_version"],
                }
                state["critical_unknowns"].append(
                    f"Resolve {evidence_code} conflict with {', '.join(referenced)}"
                )
            state["thesis_change_log"].append(
                {
                    "at": timestamp,
                    "kind": "evidence_added",
                    "version": state["thesis_version"],
                    "evidence_id": evidence_code,
                    "thesis_direction": evidence.get("thesis_direction", UNKNOWN),
                    "staled_gates": staled_gates,
                    "reason": f"Ingested evidence from {evidence.get('source', UNKNOWN)}",
                }
            )
            downgraded = self._downgrade_blocked_exposure(state)
            if downgraded:
                state["thesis_change_log"].append(
                    {
                        "at": timestamp,
                        "kind": "actionability_downgraded",
                        "version": state["thesis_version"],
                        "reason": "New evidence created a blocking hard-gate state",
                    }
                )
            state["open_conflicts"] = self._open_conflicts(connection, canonical)
            self._save_revision(
                connection,
                canonical,
                state,
                reason=f"Evidence {evidence_code} added",
                timestamp=timestamp,
            )
        return evidence, True

    @staticmethod
    def _open_conflicts(
        connection: sqlite3.Connection, ticker: str
    ) -> list[dict[str, Any]]:
        rows = connection.execute(
            "SELECT evidence_a, evidence_b, reason, created_at "
            "FROM evidence_conflicts WHERE ticker = ? AND status = 'OPEN' "
            "ORDER BY id",
            (ticker,),
        ).fetchall()
        return [dict(row) for row in rows]

    def list_evidence(self, ticker: str) -> list[dict[str, Any]]:
        self._require_initialized()
        canonical = normalize_ticker(ticker)
        with self._connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM cases WHERE ticker = ?", (canonical,)
            ).fetchone()
            if exists is None:
                raise DomainError(f"case {canonical} does not exist")
            rows = connection.execute(
                "SELECT ticker, evidence_code, client_id, raw_hash, payload_json, "
                "created_at FROM evidence WHERE ticker = ? ORDER BY id",
                (canonical,),
            ).fetchall()
        return [self._verify_evidence_row(row) for row in rows]

    def get_history(self, ticker: str) -> list[dict[str, Any]]:
        self._require_initialized()
        canonical = normalize_ticker(ticker)
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT revision_no, reason, created_at, state_json "
                "FROM case_revisions WHERE ticker = ? ORDER BY revision_no",
                (canonical,),
            ).fetchall()
        if not rows:
            raise DomainError(f"case {canonical} does not exist")
        history: list[dict[str, Any]] = []
        for row in rows:
            state = _load(row["state_json"])
            history.append(
                {
                    "revision": row["revision_no"],
                    "reason": row["reason"],
                    "created_at": row["created_at"],
                    "thesis_version": state["thesis_version"],
                    "state": state,
                }
            )
        return history

    def archive_case(self, ticker: str, *, reason: str) -> dict[str, Any]:
        return self.update_case(
            ticker,
            {
                "status": "ARCHIVED",
                "preliminary_decision": "NO ACTION",
            },
            reason=reason,
        )
