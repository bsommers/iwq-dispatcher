"""Unit tests for ToolRegistryClient, BiltermHttpClient, and DispatcherEngine circuit breaker."""

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from unittest import mock

from iwq_dispatcher.engine import DispatcherEngine  # noqa: E402
from iwq_dispatcher.models import DispatcherError, RegistryError, ToolCoordinate  # noqa: E402
from iwq_dispatcher.planner import DispatchPlanner  # noqa: E402
from iwq_dispatcher.registry import DEFAULT_TOOLS, ToolRegistryClient, validate_safe_path  # noqa: E402
from iwq_dispatcher.substrates.bilterm import BiltermHttpClient, default_bilterm_token_path  # noqa: E402


class _MockMcpHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        if body.get("method") == "tools/list":
            resp = {"jsonrpc": "2.0", "id": body.get("id"), "result": {"tools": []}}
        else:
            q = body["params"]["arguments"]["query"]
            resp = {
                "jsonrpc": "2.0",
                "id": body.get("id"),
                "result": {
                    "structuredContent": {
                        "matches": [
                            {
                                "name": q,
                                "remote": f"github.com/bsommers/{q}",
                                "local_path": f"~/src/{q}",
                                "local_present": True,
                                "capabilities": ["mcp-test"],
                            }
                        ]
                    }
                },
            }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class _BiltermOnlyRegistry(ToolRegistryClient):
    def resolve_all(self, names=DEFAULT_TOOLS):
        return {
            n: ToolCoordinate(
                name=n,
                available=(n == "bilterm"),
                executable="/mock/bilterm" if n == "bilterm" else "",
                source="unit-mock",
            )
            for n in names
        }


def _make_mock_bilterm_handler(expected_token: str):
    class _MockBiltermRpcHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def _send(self, status: int, payload: dict) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:
            if self.headers.get("Authorization") != f"Bearer {expected_token}":
                self._send(401, {"error": "unauthorized"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            req_id = body.get("id", 1)
            method = body.get("method")
            params = body.get("params") or {}
            if method == "workspace.status":
                self._send(200, {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                return
            if method == "playbook.run":
                if "fail" in str(params.get("name", "")):
                    self._send(
                        200,
                        {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": "playbook failed"}},
                    )
                    return
                self._send(
                    200,
                    {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True, "name": params.get("name")}},
                )
                return
            self._send(200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "not found"}})

    return _MockBiltermRpcHandler


class _OneShotIwqClient:
    def __init__(self, idea: dict) -> None:
        self._idea = idea
        self._claimed = False
        self.completed: list[dict] = []
        self.failed: list[dict] = []

    def health(self):
        return {"ok": True}

    def get_idea(self, idea_id: str):
        return dict(self._idea)

    def claim(self, *, worker_id: str, ttl_sec: int = 300, profiles=None):
        if self._claimed:
            return {"claimed": False, "idea": None, "lease_epoch": 0}
        self._claimed = True
        return {"claimed": True, "lease_epoch": 1, "idea": dict(self._idea)}

    def heartbeat(self, **kwargs):
        return {"ok": True}

    def complete(self, **kwargs):
        self.completed.append(kwargs)
        return {"idea": {"idea_id": kwargs["idea_id"], "status": "completed"}}

    def fail(self, **kwargs):
        self.failed.append(kwargs)
        return {"idea": {"idea_id": kwargs["idea_id"], "status": "pending"}}


class _FailingClient:
    def __init__(self) -> None:
        self.calls = 0
        self.failed_ids: list[str] = []

    def health(self):
        return {"ok": True}

    def get_idea(self, idea_id: str):
        return {"idea_id": idea_id, "title": "Fail Job", "spec_markdown": "x"}

    def claim(self, *, worker_id: str, ttl_sec: int = 300, profiles=None):
        self.calls += 1
        return {
            "claimed": True,
            "lease_epoch": self.calls,
            "idea": {
                "idea_id": f"idea-fail-{self.calls}",
                "title": "Broken",
                "spec_markdown": "x",
                "target_profile": "darkos-cvm",
                "tags": [],
                "capabilities_required": [],
            },
        }

    def heartbeat(self, **kwargs):
        raise RuntimeError("boom")

    def complete(self, **kwargs):
        return {}

    def fail(self, *, idea_id: str, **kwargs):
        self.failed_ids.append(idea_id)
        return {"idea": {"idea_id": idea_id, "status": "pending"}}


class RegistryAndSubstratesTest(unittest.TestCase):
    def test_dboot_mcp_and_json_fallback(self) -> None:
        srv = HTTPServer(("127.0.0.1", 0), _MockMcpHandler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            reg = ToolRegistryClient(dboot_mcp_url=f"http://127.0.0.1:{port}/mcp")
            self.assertTrue(reg.ping_dboot_mcp())
            coord = reg.resolve_tool("darkos")
            self.assertEqual(coord.source, "dboot-mcp")
            self.assertEqual(coord.remote, "github.com/bsommers/darkos")
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)

        with tempfile.TemporaryDirectory() as tmp:
            cat_file = Path(tmp) / "catalog.json"
            cat_file.write_text(
                json.dumps({"repos": [{"name": "cvm", "remote": "github.com/bsommers/cvm", "local_present": True}]}),
                encoding="utf-8",
            )
            reg_fb = ToolRegistryClient(
                dboot_mcp_url="http://127.0.0.1:1/mcp",
                dboot_catalog_path=cat_file,
                swe_registry_path=Path(tmp) / "missing.json",
                timeout=0.2,
            )
            coord = reg_fb.resolve_tool("cvm")
            self.assertEqual(coord.source, "local-catalog")
            self.assertTrue(coord.available)

    def test_bilterm_env_var_defaults(self) -> None:
        with mock.patch.dict(
            "os.environ",
            {
                "BILTERM_HTTP_URL": "http://127.0.0.1:8089/",
                "BILTERM_TOKEN_FILE": "~/custom/bilterm.token",
            },
            clear=False,
        ):
            self.assertEqual(
                default_bilterm_token_path(),
                Path("~/custom/bilterm.token").expanduser(),
            )
            client = BiltermHttpClient()
            self.assertEqual(client.base_url, "http://127.0.0.1:8089")
            self.assertEqual(client.token_path, Path("~/custom/bilterm.token").expanduser())

    def test_unsafe_path_rejected_and_bilterm_token(self) -> None:
        with self.assertRaises(RegistryError):
            validate_safe_path("/tmp/foo;rm -rf /")

        with tempfile.TemporaryDirectory() as tmp:
            tok = Path(tmp) / "bilterm-http.token"
            tok.write_text("secret-token-123\n", encoding="utf-8")
            client = BiltermHttpClient(token_path=tok)
            self.assertEqual(client.load_token(), "secret-token-123")

    def test_circuit_breaker_trips_after_consecutive_failures(self) -> None:
        fc = _FailingClient()
        engine = DispatcherEngine(client=fc, max_consecutive_failures=3)
        stats = engine.run_daemon(worker_prefix="cb", concurrency=1, poll_sec=0.01, dry_run=True)
        self.assertTrue(stats["circuit_tripped"])
        self.assertEqual(stats["failed"], 4)
        self.assertEqual(len(fc.failed_ids), 4)

    def test_bilterm_http_client_auth_and_availability(self) -> None:
        token = "valid-bearer-token-xyz"
        srv = HTTPServer(("127.0.0.1", 0), _make_mock_bilterm_handler(token))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tok_file = Path(tmp) / "bilterm.token"
                tok_file.write_text(f"{token}\n", encoding="utf-8")
                good = BiltermHttpClient(base_url=f"http://127.0.0.1:{port}", token_path=tok_file)
                self.assertTrue(good.is_available())
                res = good.rpc("playbook.run", {"name": "iwq-ok", "toml": "name = 'x'"})
                self.assertTrue(res["result"]["ok"])

                bad = BiltermHttpClient(base_url=f"http://127.0.0.1:{port}", token="wrong-token")
                self.assertFalse(bad.is_available())
                with self.assertRaises(DispatcherError) as ctx:
                    bad.rpc("playbook.run", {"name": "iwq-unauth"})
                self.assertIn("401", str(ctx.exception))

                missing = BiltermHttpClient(
                    base_url=f"http://127.0.0.1:{port}",
                    token_path=Path(tmp) / "missing.token",
                )
                self.assertFalse(missing.is_available())
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)

    def test_engine_bilterm_rpc_execution_and_error(self) -> None:
        token = "engine-rpc-token"
        srv = HTTPServer(("127.0.0.1", 0), _make_mock_bilterm_handler(token))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_path = Path(tmp)
                b_client = BiltermHttpClient(base_url=f"http://127.0.0.1:{port}", token=token)
                reg = _BiltermOnlyRegistry()
                planner = DispatchPlanner(registry=reg, projects_root=tmp_path / "projects")

                ok_client = _OneShotIwqClient(
                    {
                        "idea_id": "idea-ok-1",
                        "title": "Good Job",
                        "spec_markdown": "spec",
                        "target_profile": "bilterm-claude",
                        "tags": [],
                        "capabilities_required": [],
                    }
                )
                engine = DispatcherEngine(
                    client=ok_client,
                    registry=reg,
                    planner=planner,
                    tracker_root=tmp_path / "tracker",
                    bilterm_client=b_client,
                )
                outcome = engine.run_once(worker_id="b-1", dry_run=False)
                self.assertTrue(outcome["ok"])
                self.assertEqual(ok_client.completed[0]["result_summary"]["transport"], "bilterm-rpc")

                err_client = _OneShotIwqClient(
                    {
                        "idea_id": "idea-fail-1",
                        "title": "Fail Rpc Job",
                        "spec_markdown": "spec",
                        "target_profile": "bilterm-claude",
                        "tags": [],
                        "capabilities_required": [],
                    }
                )
                err_engine = DispatcherEngine(
                    client=err_client,
                    registry=reg,
                    planner=planner,
                    tracker_root=tmp_path / "tracker",
                    bilterm_client=b_client,
                )
                err_outcome = err_engine.run_once(worker_id="b-2", dry_run=False)
                self.assertFalse(err_outcome["ok"])
                self.assertIn("playbook failed", err_outcome["error"])
                self.assertEqual(len(err_client.failed), 1)
        finally:
            srv.shutdown()
            srv.server_close()
            th.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
