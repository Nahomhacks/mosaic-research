"""Command-line interface for MOSAIC's auditable case-state kernel."""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3
import sys
from typing import Any, Sequence

from .domain import (
    DomainError,
    EvidenceType,
    Freshness,
    Materiality,
    Reliability,
    ThesisDirection,
    UNKNOWN,
    coerce_config_value,
    enum_value,
    parse_assignment,
    parse_jsonish,
    parse_state_value,
)
from .render import render_state, to_json
from .services import assess_case, calculate_position_size
from .storage import MosaicStore


SLASH_ALIASES = {
    "/CONFIG": "config",
    "/NEW": "new",
    "/QUICK": "quick",
    "/INGEST": "ingest",
    "/GATE": "gate",
    "/UPDATE": "update",
    "/STATE": "state",
    "/ARCHIVE": "archive",
    "/DASHBOARD": "dashboard",
}


def _choice(enum_type: type, value: str, field: str) -> str:
    return enum_value(enum_type, value, field=field)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mosaic",
        description="Local-first, evidence-driven equity research case memory",
    )
    parser.add_argument(
        "--db",
        default=".mosaic/mosaic.db",
        help="SQLite database path (default: .mosaic/mosaic.db)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("init", help="initialize the local database")

    config = commands.add_parser("config", help="show or update investor settings")
    config_actions = config.add_subparsers(dest="config_action")
    config_actions.add_parser("show", help="show configuration")
    config_set = config_actions.add_parser("set", help="set one or more fields")
    config_set.add_argument(
        "--set",
        dest="assignments",
        action="append",
        required=True,
        metavar="KEY=VALUE",
        help="repeat for multiple fields; arrays may be JSON or comma-separated",
    )
    config_set.add_argument("--reason", default="Configuration updated")

    new = commands.add_parser("new", help="open a new ticker research case")
    new.add_argument("ticker")
    new.add_argument("--company", default=UNKNOWN)
    new.add_argument("--exchange", default=UNKNOWN)
    new.add_argument("--security-type", default="common_stock")
    new.add_argument("--horizon", default=UNKNOWN)
    new.add_argument("--as-of", help="timezone-aware ISO-8601 date/time")

    cases = commands.add_parser("cases", help="list cases")
    cases.add_argument("--all-fields", action="store_true")

    ingest = commands.add_parser("ingest", help="append one evidence record")
    ingest.add_argument("ticker")
    ingest.add_argument("--source", required=True)
    ingest.add_argument("--source-type", default=UNKNOWN)
    ingest.add_argument("--source-date", default=UNKNOWN)
    ingest.add_argument("--event-date", default=UNKNOWN)
    ingest.add_argument("--period", dest="period_covered", default=UNKNOWN)
    ingest.add_argument("--claim", help="the evidence observation or claim")
    ingest.add_argument("--file", type=Path, help="UTF-8 text evidence file")
    ingest.add_argument("--raw-text", help="verbatim raw evidence text")
    ingest.add_argument("--locator", default=UNKNOWN, help="path, URL, or citation")
    ingest.add_argument("--type", dest="evidence_type", default="UNKNOWN")
    ingest.add_argument("--reliability", default="UNKNOWN")
    ingest.add_argument("--direction", default="UNKNOWN")
    ingest.add_argument("--materiality", default="UNKNOWN")
    ingest.add_argument("--freshness", default="UNKNOWN")
    ingest.add_argument("--clearly-readable", default=UNKNOWN)
    ingest.add_argument("--partially-readable", default=UNKNOWN)
    ingest.add_argument("--unreadable", default=UNKNOWN)
    ingest.add_argument("--client-id", help="caller idempotency key")
    ingest.add_argument(
        "--conflicts-with",
        action="append",
        default=[],
        metavar="EVIDENCE_ID",
    )
    ingest.add_argument(
        "--conflict-reason", default="Conflicting claims require resolution"
    )

    evidence = commands.add_parser("evidence", help="list a case's evidence ledger")
    evidence.add_argument("ticker")

    gate = commands.add_parser("gate", help="record an evidence-linked gate assessment")
    gate.add_argument("ticker")
    gate.add_argument(
        "gate_id",
        choices=(
            "identity_and_evidence",
            "survival",
            "edge",
            "valuation_and_asymmetry",
            "timing_and_execution",
            "portfolio_fit",
        ),
    )
    gate.add_argument("gate_state", choices=("PASS", "FAIL", "UNKNOWN"))
    gate.add_argument("--rationale", required=True)
    gate.add_argument("--evidence", action="append", default=[], metavar="EVIDENCE_ID")

    update = commands.add_parser("update", help="update validated case-state fields")
    update.add_argument("ticker")
    update.add_argument(
        "--set",
        dest="assignments",
        action="append",
        required=True,
        metavar="PATH=VALUE",
        help="use validated dot paths, e.g. scenario_probabilities.base=50",
    )
    update.add_argument("--reason", required=True)
    update.add_argument("--thesis-change", action="store_true")

    quick = commands.add_parser("quick", help="run deterministic rapid triage")
    quick.add_argument("ticker")
    quick.add_argument("--target-state", default="READY")

    state = commands.add_parser("state", help="export the portable case state")
    state.add_argument("ticker")
    state.add_argument("--format", choices=("yaml", "json"), default="yaml")

    history = commands.add_parser("history", help="show append-only case revisions")
    history.add_argument("ticker")

    archive = commands.add_parser("archive", help="archive while preserving history")
    archive.add_argument("ticker")
    archive.add_argument("--reason", required=True)

    size = commands.add_parser(
        "size", help="calculate long common-stock sizing from saved risk settings"
    )
    size.add_argument("ticker")
    size.add_argument("--entry", required=True)
    size.add_argument("--stop", required=True)
    size.add_argument("--slippage-and-fees", default="0")
    size.add_argument(
        "--share-cap",
        action="append",
        default=[],
        metavar="NAME=SHARES",
        help="optional deterministic cap such as liquidity=500",
    )

    dashboard = commands.add_parser(
        "dashboard", help="open the read-only local research dashboard"
    )
    dashboard.add_argument("--api-port", type=int, default=8765)
    dashboard.add_argument("--ui-port", type=int, default=3000)
    dashboard.add_argument(
        "--no-open", action="store_true", help="do not open the browser automatically"
    )

    return parser


def _normalize_argv(argv: Sequence[str]) -> list[str]:
    result = list(argv)
    index = 0
    while index < len(result):
        token = result[index]
        if token == "--db":
            index += 2
            continue
        if token.startswith("--db="):
            index += 1
            continue
        if token.upper() in SLASH_ALIASES:
            result[index] = SLASH_ALIASES[token.upper()]
        break
    return result


def _parse_config_changes(assignments: list[str]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for assignment in assignments:
        key, raw = parse_assignment(assignment)
        changes[key] = coerce_config_value(key, parse_jsonish(raw))
    return changes


def _parse_state_changes(assignments: list[str]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for assignment in assignments:
        path, raw = parse_assignment(assignment)
        changes[path] = parse_state_value(path, raw)
    return changes


def _read_evidence_text(args: argparse.Namespace) -> tuple[str, str]:
    file_text: str | None = None
    if args.file:
        file_text = args.file.read_text(encoding="utf-8")
    claim = args.claim or file_text
    raw_text = args.raw_text or file_text or claim
    if not claim or not claim.strip():
        raise DomainError("provide --claim or a non-empty --file")
    if not raw_text or not raw_text.strip():
        raise DomainError("raw evidence text cannot be empty")
    return claim.strip(), raw_text


def _ingest_payload(args: argparse.Namespace) -> dict[str, Any]:
    claim, raw_text = _read_evidence_text(args)
    if not args.source.strip():
        raise DomainError("source cannot be empty")
    return {
        "source": args.source.strip(),
        "source_type": args.source_type,
        "source_date": args.source_date,
        "event_date": args.event_date,
        "period_covered": args.period_covered,
        "claim": claim,
        "raw_text": raw_text,
        "evidence_type": _choice(
            EvidenceType, args.evidence_type, "evidence_type"
        ),
        "reliability": _choice(Reliability, args.reliability, "reliability"),
        "thesis_direction": _choice(
            ThesisDirection, args.direction, "thesis_direction"
        ),
        "materiality": _choice(Materiality, args.materiality, "materiality"),
        "freshness": _choice(Freshness, args.freshness, "freshness"),
        "locator": args.locator,
        "readability": {
            "clearly_readable": args.clearly_readable,
            "partially_readable": args.partially_readable,
            "unreadable": args.unreadable,
        },
    }


def _parse_share_caps(assignments: list[str]) -> dict[str, int]:
    caps: dict[str, int] = {}
    for assignment in assignments:
        name, raw = parse_assignment(assignment)
        try:
            shares = int(raw)
        except ValueError as exc:
            raise DomainError(f"share cap {name!r} must be an integer") from exc
        if shares < 0:
            raise DomainError(f"share cap {name!r} cannot be negative")
        if name in caps:
            raise DomainError(f"duplicate share cap {name!r}")
        caps[name] = shares
    return caps


def _case_summary(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": state["ticker"],
        "company": state["company"],
        "status": state["status"],
        "thesis_version": state["thesis_version"],
        "evidence_count": len(state["evidence_ids"]),
        "as_of": state["as_of"],
    }


def run(args: argparse.Namespace) -> tuple[str, int]:
    store = MosaicStore(args.db)

    if args.command == "init":
        return to_json(store.initialize()), 0
    if args.command == "config":
        if args.config_action in {None, "show"}:
            return to_json({"configuration": store.get_config()}), 0
        changes = _parse_config_changes(args.assignments)
        config = store.update_config(changes, reason=args.reason)
        return to_json({"configuration": config, "changed": sorted(changes)}), 0
    if args.command == "new":
        state = store.create_case(
            args.ticker,
            company=args.company,
            exchange=args.exchange,
            security_type=args.security_type,
            horizon=args.horizon,
            as_of=args.as_of,
        )
        return to_json({"case": _case_summary(state)}), 0
    if args.command == "cases":
        states = store.list_cases()
        payload = states if args.all_fields else [_case_summary(item) for item in states]
        return to_json({"cases": payload}), 0
    if args.command == "ingest":
        evidence, created = store.add_evidence(
            args.ticker,
            _ingest_payload(args),
            client_id=args.client_id,
            conflicts_with=args.conflicts_with,
            conflict_reason=args.conflict_reason,
        )
        return to_json({"created": created, "evidence": evidence}), 0
    if args.command == "evidence":
        return to_json({"evidence_ledger": store.list_evidence(args.ticker)}), 0
    if args.command == "gate":
        state = store.assess_gate(
            args.ticker,
            args.gate_id,
            args.gate_state,
            rationale=args.rationale,
            evidence_ids=args.evidence,
        )
        return to_json(
            {
                "ticker": state["ticker"],
                "gate": state["gate_assessments"][args.gate_id],
                "status": state["status"],
                "as_of": state["as_of"],
            }
        ), 0
    if args.command == "update":
        state = store.update_case(
            args.ticker,
            _parse_state_changes(args.assignments),
            reason=args.reason,
            thesis_change=args.thesis_change,
        )
        return to_json({"case": _case_summary(state)}), 0
    if args.command == "quick":
        return to_json(
            assess_case(store.get_case(args.ticker), target_state=args.target_state)
        ), 0
    if args.command == "state":
        return render_state(store.get_case(args.ticker), format_name=args.format), 0
    if args.command == "history":
        return to_json({"history": store.get_history(args.ticker)}), 0
    if args.command == "archive":
        state = store.archive_case(args.ticker, reason=args.reason)
        return to_json({"case": _case_summary(state)}), 0
    if args.command == "size":
        result = calculate_position_size(
            store.get_case(args.ticker),
            store.get_config(),
            entry_price=args.entry,
            stop_price=args.stop,
            slippage_and_fees=args.slippage_and_fees,
            share_caps=_parse_share_caps(args.share_cap),
        )
        return to_json(result), 0
    if args.command == "dashboard":
        from .dashboard import run_local_dashboard

        run_local_dashboard(
            store,
            api_port=args.api_port,
            ui_port=args.ui_port,
            open_browser=not args.no_open,
        )
        return to_json({"dashboard": "stopped"}), 0
    raise AssertionError(f"unhandled command {args.command}")


def main(argv: Sequence[str] | None = None) -> int:
    actual_argv = _normalize_argv(sys.argv[1:] if argv is None else argv)
    parser = _parser()
    args = parser.parse_args(actual_argv)
    try:
        output, status = run(args)
    except (ArithmeticError, ValueError, TypeError, OSError, sqlite3.Error) as exc:
        print(to_json({"error": str(exc), "type": type(exc).__name__}), file=sys.stderr)
        return 2
    print(output)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
