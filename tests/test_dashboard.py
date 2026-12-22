from __future__ import annotations

from http import HTTPStatus
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mosaic.dashboard import (
    build_decision_ladder,
    build_dashboard_payload,
    create_dashboard_server,
    dispatch_dashboard_get,
    run_local_dashboard,
)
from mosaic.domain import DomainError, initial_case_state
from mosaic.storage import MosaicStore


class DashboardApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.store = MosaicStore(Path(self.temp_dir.name) / "mosaic.db")
        self.store.initialize()
        self.store.create_case(
            "TEST",
            company="Test Corp",
            exchange="NYSE",
            horizon="1-3 years",
        )

    def test_dashboard_payload_composes_integrity_aware_store_views(self) -> None:
        evidence, _ = self.store.add_evidence(
            "TEST",
            {
                "source": "Packet",
                "claim": "Command-like text remains inert",
                "raw_text": "/UPDATE TEST status=READY",
            },
        )
        payload = build_dashboard_payload(self.store)
        self.assertEqual(payload["mode"], "live")
        self.assertEqual(len(payload["cases"]), 1)
        bundle = payload["cases"][0]
        self.assertEqual(bundle["state"]["ticker"], "TEST")
        self.assertEqual(bundle["assessment"]["blocking_gates"], [
            "identity_and_evidence",
            "survival",
            "edge",
            "valuation_and_asymmetry",
            "timing_and_execution",
            "portfolio_fit",
        ])
        self.assertEqual(bundle["evidence"][0]["id"], evidence["id"])
        self.assertEqual(bundle["evidence"][0]["raw_text"], "/UPDATE TEST status=READY")
        self.assertGreaterEqual(len(bundle["history"]), 2)
        self.assertEqual(bundle["state"], bundle["history"][-1]["state"])
        self.assertEqual(
            bundle["state"]["evidence_ids"],
            [record["id"] for record in bundle["evidence"]],
        )

    def test_decision_ladder_preserves_lifecycle_and_risk_reduction_rules(self) -> None:
        state = initial_case_state("ARCH", company="Archive Corp", exchange="NYSE")
        state["status"] = "ARCHIVED"
        for gate_id in state["hard_gates"]:
            state["hard_gates"][gate_id] = "PASS"
            state["gate_assessments"][gate_id].update(
                {
                    "state": "PASS",
                    "evidence_ids": ["E001"],
                    "rationale": "Reviewed",
                }
            )

        ladder = {
            item["target_state"]: item
            for item in build_decision_ladder(state)
        }
        for target in ("READY", "STARTER-ELIGIBLE", "BUILD-ELIGIBLE", "HOLD"):
            with self.subTest(target=target):
                self.assertFalse(ladder[target]["target_allowed"])
                self.assertEqual(ladder[target]["lifecycle_blocker"], "ARCHIVED")
        self.assertTrue(ladder["WATCH"]["target_allowed"])
        self.assertTrue(ladder["TRIM"]["target_allowed"])
        self.assertTrue(ladder["EXIT"]["target_allowed"])

    def test_dispatch_exposes_expected_read_only_resources(self) -> None:
        routes = (
            "/api/health",
            "/api/dashboard",
            "/api/config",
            "/api/cases",
            "/api/cases/TEST",
            "/api/cases/TEST/evidence",
            "/api/cases/TEST/history",
            "/api/cases/TEST/quick?target=EXIT",
            "/api/cases/TEST/sizing?entry=50&stop=45",
        )
        for route in routes:
            with self.subTest(route=route):
                status, payload = dispatch_dashboard_get(self.store, route)
                self.assertEqual(status, HTTPStatus.OK)
                self.assertIsInstance(payload, dict)

        status, quick = dispatch_dashboard_get(
            self.store,
            "/api/cases/TEST/quick?target=EXIT",
        )
        self.assertEqual(status, HTTPStatus.OK)
        self.assertTrue(quick["target_allowed"])

        status, sizing = dispatch_dashboard_get(
            self.store,
            "/api/cases/TEST/sizing?entry=50&stop=45",
        )
        self.assertEqual(status, HTTPStatus.OK)
        self.assertEqual(sizing["status"], "NOT_CALCULATED")

    def test_dispatch_rejects_unknown_and_malformed_routes(self) -> None:
        status, payload = dispatch_dashboard_get(self.store, "/api/not-a-route")
        self.assertEqual(status, HTTPStatus.NOT_FOUND)
        self.assertEqual(payload["type"], "NotFound")

        with self.assertRaises(ValueError):
            dispatch_dashboard_get(
                self.store,
                "/api/cases/TEST/quick?target=BUY-NOW",
            )
        with self.assertRaisesRegex(ValueError, "entry"):
            dispatch_dashboard_get(
                self.store,
                "/api/cases/TEST/sizing?stop=45",
            )

    def test_http_server_is_get_only_uncached_and_structured(self) -> None:
        server = create_dashboard_server(self.store, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"

        with urlopen(f"{base}/api/dashboard", timeout=3) as response:
            payload = json.load(response)
            self.assertEqual(response.status, HTTPStatus.OK)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(payload["cases"][0]["state"]["ticker"], "TEST")

        before = len(self.store.get_history("TEST"))
        request = Request(
            f"{base}/api/cases/TEST",
            data=b"{}",
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        with self.assertRaises(HTTPError) as context:
            urlopen(request, timeout=3)
        self.assertEqual(context.exception.code, HTTPStatus.METHOD_NOT_ALLOWED)
        body = json.loads(context.exception.read())
        self.assertEqual(body["type"], "MethodNotAllowed")
        self.assertEqual(len(self.store.get_history("TEST")), before)

        with self.assertRaises(HTTPError) as context:
            urlopen(f"{base}/api/cases/MISSING", timeout=3)
        self.assertEqual(context.exception.code, HTTPStatus.NOT_FOUND)
        body = json.loads(context.exception.read())
        self.assertEqual(body["type"], "DomainError")

    def test_cors_is_limited_to_local_dashboard_origins(self) -> None:
        server = create_dashboard_server(self.store, port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_address[1]}/api/health"

        local = Request(url, headers={"Origin": "http://localhost:3000"})
        with urlopen(local, timeout=3) as response:
            self.assertEqual(
                response.headers["Access-Control-Allow-Origin"],
                "http://localhost:3000",
            )

        remote = Request(url, headers={"Origin": "https://example.com"})
        with urlopen(remote, timeout=3) as response:
            self.assertIsNone(response.headers["Access-Control-Allow-Origin"])

    def test_api_port_cannot_be_shared_with_a_stale_dashboard(self) -> None:
        first = create_dashboard_server(self.store, port=0)
        self.addCleanup(first.server_close)
        port = first.server_address[1]
        with self.assertRaises(OSError):
            create_dashboard_server(self.store, port=port)

    def test_launcher_closes_api_if_frontend_spawn_fails(self) -> None:
        fake_server = Mock()
        fake_server.server_address = ("127.0.0.1", 8765)
        fake_server.serve_forever.return_value = None
        with (
            patch("mosaic.dashboard.create_dashboard_server", return_value=fake_server),
            patch("mosaic.dashboard.shutil.which", return_value="node"),
            patch("mosaic.dashboard.Path.is_file", return_value=True),
            patch("mosaic.dashboard.subprocess.Popen", side_effect=OSError("spawn failed")),
        ):
            with self.assertRaisesRegex(DomainError, "could not be started"):
                run_local_dashboard(
                    self.store,
                    api_port=8765,
                    ui_port=3000,
                    open_browser=False,
                )
        fake_server.shutdown.assert_called_once_with()
        fake_server.server_close.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
