"""Read-only local HTTP surface and launcher for the MOSAIC dashboard."""

from __future__ import annotations

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time
from typing import Any
from urllib.error import URLError
from urllib.parse import parse_qs, unquote, urlsplit
from urllib.request import urlopen
import webbrowser

from .domain import DomainError, now_iso
from .services import assess_case, calculate_position_size
from .storage import MosaicStore


DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8765
DEFAULT_UI_HOST = "localhost"
DEFAULT_UI_PORT = 3000
DEFAULT_ALLOWED_ORIGINS = frozenset(
    {
        "http://127.0.0.1:3000",
        "http://localhost:3000",
    }
)


class LocalDashboardServer(ThreadingHTTPServer):
    """Use an exclusive Windows listener so stale previews cannot shadow live data."""

    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_EXCLUSIVEADDRUSE,
                1,
            )
        super().server_bind()

DASHBOARD_DECISION_STATES = (
    "WATCH",
    "READY",
    "STARTER-ELIGIBLE",
    "BUILD-ELIGIBLE",
    "HOLD",
    "TRIM",
    "EXIT",
)


def build_decision_ladder(state: dict[str, Any]) -> list[dict[str, Any]]:
    """Return authoritative gate and lifecycle eligibility for every UI rung."""

    ladder: list[dict[str, Any]] = []
    for target_state in DASHBOARD_DECISION_STATES:
        assessment = assess_case(state, target_state=target_state)
        ladder.append(
            {
                "target_state": assessment["target_state"],
                "target_allowed": assessment["target_allowed"],
                "blocking_gates": assessment["blocking_gates"],
                "lifecycle_blocker": assessment["lifecycle_blocker"],
            }
        )
    return ladder


def _case_bundle(
    store: MosaicStore,
    ticker: str,
) -> dict[str, Any]:
    snapshot = store.get_workspace_snapshot(ticker)
    return _enrich_case_bundle(snapshot["cases"][0])


def _enrich_case_bundle(snapshot: dict[str, Any]) -> dict[str, Any]:
    current = snapshot["state"]
    return {
        "state": current,
        "assessment": assess_case(current, target_state="READY"),
        "decision_ladder": build_decision_ladder(current),
        "evidence": snapshot["evidence"],
        "history": snapshot["history"],
    }


def build_dashboard_payload(store: MosaicStore) -> dict[str, Any]:
    """Return every current, integrity-aware data surface used by the dashboard."""

    snapshot = store.get_workspace_snapshot()
    return {
        "mode": "live",
        "generated_at": now_iso(),
        "configuration": snapshot["configuration"],
        "cases": [
            _enrich_case_bundle(case_snapshot)
            for case_snapshot in snapshot["cases"]
        ],
    }


def _case_summary(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "ticker": state["ticker"],
        "company": state["company"],
        "exchange": state["exchange"],
        "security_type": state["security_type"],
        "horizon": state["horizon"],
        "status": state["status"],
        "preliminary_decision": state["preliminary_decision"],
        "thesis_version": state["thesis_version"],
        "evidence_count": len(state["evidence_ids"]),
        "open_conflict_count": len(state["open_conflicts"]),
        "as_of": state["as_of"],
        "hard_gates": state["hard_gates"],
    }


def _single_query_value(
    query: dict[str, list[str]],
    field: str,
    *,
    required: bool = False,
    default: str | None = None,
) -> str | None:
    values = query.get(field)
    if not values:
        if required:
            raise DomainError(f"query parameter {field!r} is required")
        return default
    if len(values) != 1 or not values[0].strip():
        raise DomainError(f"query parameter {field!r} must have one non-empty value")
    return values[0]


def dispatch_dashboard_get(
    store: MosaicStore,
    raw_path: str,
) -> tuple[int, dict[str, Any]]:
    """Pure GET route dispatcher used by both the handler and unit tests."""

    parsed = urlsplit(raw_path)
    path = parsed.path.rstrip("/") or "/"
    query = parse_qs(parsed.query, keep_blank_values=True)

    if path == "/api/health":
        store.get_config()
        return HTTPStatus.OK, {
            "status": "ok",
            "service": "MOSAIC",
            "read_only": True,
            "as_of": now_iso(),
        }
    if path == "/api/dashboard":
        return HTTPStatus.OK, build_dashboard_payload(store)
    if path == "/api/config":
        return HTTPStatus.OK, {"configuration": store.get_config()}
    if path == "/api/cases":
        return HTTPStatus.OK, {
            "cases": [_case_summary(state) for state in store.list_cases()]
        }

    segments = [unquote(item) for item in path.split("/") if item]
    if len(segments) < 3 or segments[:2] != ["api", "cases"]:
        return HTTPStatus.NOT_FOUND, {"error": "route not found", "type": "NotFound"}

    ticker = segments[2]
    if len(segments) == 3:
        return HTTPStatus.OK, _case_bundle(store, ticker)
    if len(segments) != 4:
        return HTTPStatus.NOT_FOUND, {"error": "route not found", "type": "NotFound"}

    resource = segments[3]
    if resource == "evidence":
        return HTTPStatus.OK, {"evidence": store.list_evidence(ticker)}
    if resource == "history":
        return HTTPStatus.OK, {"history": store.get_history(ticker)}
    if resource == "quick":
        target = _single_query_value(query, "target", default="READY")
        return HTTPStatus.OK, assess_case(
            store.get_case(ticker),
            target_state=target or "READY",
        )
    if resource == "sizing":
        entry = _single_query_value(query, "entry", required=True)
        stop = _single_query_value(query, "stop", required=True)
        slippage = _single_query_value(query, "slippage", default="0")
        share_caps: dict[str, int] = {}
        for field, values in query.items():
            if not field.startswith("cap."):
                continue
            cap_name = field.removeprefix("cap.").strip()
            if not cap_name or len(values) != 1:
                raise DomainError("share caps must use cap.NAME=SHARES once")
            try:
                shares = int(values[0])
            except ValueError as exc:
                raise DomainError(f"share cap {cap_name!r} must be an integer") from exc
            if shares < 0:
                raise DomainError(f"share cap {cap_name!r} cannot be negative")
            share_caps[cap_name] = shares
        snapshot = store.get_workspace_snapshot(ticker)
        return HTTPStatus.OK, calculate_position_size(
            snapshot["cases"][0]["state"],
            snapshot["configuration"],
            entry_price=entry or "",
            stop_price=stop or "",
            slippage_and_fees=slippage or "0",
            share_caps=share_caps,
        )
    return HTTPStatus.NOT_FOUND, {"error": "route not found", "type": "NotFound"}


def make_dashboard_handler(
    store: MosaicStore,
    *,
    allowed_origins: frozenset[str] = DEFAULT_ALLOWED_ORIGINS,
) -> type[BaseHTTPRequestHandler]:
    """Build a GET-only request handler bound to one store instance."""

    class DashboardHandler(BaseHTTPRequestHandler):
        server_version = "MOSAICDashboard/1"
        protocol_version = "HTTP/1.1"

        def _origin(self) -> str | None:
            origin = self.headers.get("Origin")
            return origin if origin in allowed_origins else None

        def _send_json(
            self,
            status: int,
            payload: dict[str, Any],
            *,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            encoded = (
                b""
                if status == HTTPStatus.NO_CONTENT
                else json.dumps(
                    payload,
                    ensure_ascii=False,
                    sort_keys=True,
                    allow_nan=False,
                ).encode("utf-8")
            )
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Connection", "close")
            origin = self._origin()
            if origin is not None:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            for header, value in (extra_headers or {}).items():
                self.send_header(header, value)
            self.end_headers()
            if self.command != "HEAD" and status != HTTPStatus.NO_CONTENT:
                self.wfile.write(encoded)

        def do_GET(self) -> None:  # noqa: N802
            try:
                status, payload = dispatch_dashboard_get(store, self.path)
            except DomainError as exc:
                status = (
                    HTTPStatus.NOT_FOUND
                    if "does not exist" in str(exc)
                    else HTTPStatus.BAD_REQUEST
                )
                payload = {"error": str(exc), "type": type(exc).__name__}
            except (ArithmeticError, TypeError, ValueError) as exc:
                status = HTTPStatus.BAD_REQUEST
                payload = {"error": str(exc), "type": type(exc).__name__}
            except Exception:
                status = HTTPStatus.INTERNAL_SERVER_ERROR
                payload = {
                    "error": "dashboard data could not be loaded",
                    "type": "InternalError",
                }
            self._send_json(int(status), payload)

        def do_HEAD(self) -> None:  # noqa: N802
            self.do_GET()

        def do_OPTIONS(self) -> None:  # noqa: N802
            origin = self._origin()
            headers = {
                "Allow": "GET, HEAD, OPTIONS",
                "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
                "Access-Control-Allow-Headers": "Content-Type",
            }
            if origin is not None:
                headers["Access-Control-Allow-Origin"] = origin
                headers["Vary"] = "Origin"
            self._send_json(HTTPStatus.NO_CONTENT, {}, extra_headers=headers)

        def _method_not_allowed(self) -> None:
            self._send_json(
                HTTPStatus.METHOD_NOT_ALLOWED,
                {
                    "error": "dashboard API is read-only",
                    "type": "MethodNotAllowed",
                },
                extra_headers={"Allow": "GET, HEAD, OPTIONS"},
            )

        do_POST = _method_not_allowed
        do_PUT = _method_not_allowed
        do_PATCH = _method_not_allowed
        do_DELETE = _method_not_allowed

        def log_message(self, format: str, *args: object) -> None:
            return

    return DashboardHandler


def create_dashboard_server(
    store: MosaicStore,
    *,
    host: str = DEFAULT_API_HOST,
    port: int = DEFAULT_API_PORT,
) -> ThreadingHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise DomainError("dashboard API must bind to localhost")
    if isinstance(port, bool) or not 0 <= port <= 65535:
        raise DomainError("dashboard API port must be between 0 and 65535")
    return LocalDashboardServer(
        (host, port),
        make_dashboard_handler(store),
    )


def _wait_for_url(url: str, process: subprocess.Popen[bytes], timeout: float = 45) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise DomainError("dashboard frontend stopped before it became ready")
        try:
            with urlopen(url, timeout=1) as response:
                if 200 <= response.status < 500:
                    return
        except (OSError, URLError):
            time.sleep(0.2)
    raise DomainError("dashboard frontend did not become ready in time")


def run_local_dashboard(
    store: MosaicStore,
    *,
    api_port: int = DEFAULT_API_PORT,
    ui_port: int = DEFAULT_UI_PORT,
    open_browser: bool = True,
) -> None:
    """Run the local API and Sites frontend until interrupted."""

    if isinstance(ui_port, bool) or not 1 <= ui_port <= 65535:
        raise DomainError("dashboard UI port must be between 1 and 65535")
    store.get_config()
    project_root = Path(__file__).resolve().parents[2]
    ui_directory = project_root / "dashboard"
    if not (ui_directory / "package.json").is_file():
        raise DomainError("dashboard frontend is missing from this project checkout")

    node = shutil.which("node.exe") or shutil.which("node")
    vinext = ui_directory / "node_modules" / "vinext" / "dist" / "cli.js"
    if node is None or not vinext.is_file():
        raise DomainError(
            "Node.js and installed dashboard dependencies are required; "
            "run 'npm --prefix dashboard install'"
        )

    api_server = create_dashboard_server(store, port=api_port)
    api_thread = threading.Thread(
        target=api_server.serve_forever,
        name="mosaic-dashboard-api",
        daemon=True,
    )
    api_thread.start()

    environment = os.environ.copy()
    environment["MOSAIC_API_PORT"] = str(api_server.server_address[1])
    command = [
        node,
        str(vinext),
        "dev",
        "--host",
        DEFAULT_UI_HOST,
        "--port",
        str(ui_port),
    ]
    url = f"http://{DEFAULT_UI_HOST}:{ui_port}/"
    frontend: subprocess.Popen[bytes] | None = None
    try:
        frontend = subprocess.Popen(command, cwd=ui_directory, env=environment)
        _wait_for_url(url, frontend)
        print(f"MOSAIC dashboard: {url}")
        print("Read-only local data connection active. Press Ctrl+C to stop.")
        if open_browser:
            webbrowser.open(url)
        return_code = frontend.wait()
        if return_code:
            raise DomainError(f"dashboard frontend exited with status {return_code}")
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        raise DomainError("dashboard frontend could not be started") from exc
    finally:
        api_server.shutdown()
        api_server.server_close()
        api_thread.join(timeout=5)
        if frontend is not None and frontend.poll() is None:
            frontend.terminate()
            try:
                frontend.wait(timeout=5)
            except subprocess.TimeoutExpired:
                frontend.kill()
                frontend.wait(timeout=5)


__all__ = [
    "build_decision_ladder",
    "build_dashboard_payload",
    "create_dashboard_server",
    "dispatch_dashboard_get",
    "make_dashboard_handler",
    "run_local_dashboard",
]
