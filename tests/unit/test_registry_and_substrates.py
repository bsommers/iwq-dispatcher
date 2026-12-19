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

from iwq_dispatcher.engine import DispatcherEngine  # noqa: E402
from iwq_dispatcher.models import RegistryError  # noqa: E402
from iwq_dispatcher.registry import ToolRegistryClient, validate_safe_path  # noqa: E402
from iwq_dispatcher.substrates.bilterm import BiltermHttpClient  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
