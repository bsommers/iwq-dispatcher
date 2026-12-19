"""Integration tests wiring dispatcher directly to sibling iwq queue."""

import contextlib
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DISP_ROOT = Path(__file__).resolve().parents[2]
IWQ_SRC = DISP_ROOT.parent / "iwq" / "src"
sys.path.insert(0, str(DISP_ROOT / "src"))
if IWQ_SRC.is_dir():
    sys.path.insert(0, str(IWQ_SRC))

from iwq.httpd import create_server  # noqa: E402
from iwq.models import ACTIVE_LEASE_STATUSES  # noqa: E402
from iwq.store import IdeaStore  # noqa: E402
from iwq_dispatcher.engine import DispatcherEngine  # noqa: E402
from iwq_dispatcher.http_util import urlopen_loopback_safe  # noqa: E402
from iwq_dispatcher.iwq_client import HttpIwqClient  # noqa: E402
from iwq_dispatcher.models import ToolCoordinate  # noqa: E402
from iwq_dispatcher.planner import DispatchPlanner  # noqa: E402
from iwq_dispatcher.registry import DEFAULT_TOOLS, ToolRegistryClient  # noqa: E402
from iwq_dispatcher.substrates.bilterm import BiltermHttpClient  # noqa: E402


class _BiltermOnlyRegistry(ToolRegistryClient):
    def resolve_all(self, names=DEFAULT_TOOLS):
        return {
            n: ToolCoordinate(
                name=n,
                available=(n == "bilterm"),
                executable="/mock/bilterm" if n == "bilterm" else "",
                source="integ-mock",
            )
            for n in names
        }


class DispatchWithIwqIntegrationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "integ.db"
        self.srv = create_server(bind="127.0.0.1:0", db_path=self.db_path)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()
        self.store = IdeaStore(self.db_path)

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.th.join(timeout=3)
        self.tmp.cleanup()

    def test_end_to_end_enqueue_dispatch_complete(self) -> None:
        item, _ = self.store.enqueue(
            title="Integration Build Idea",
            spec_markdown="Build a verified integration test project.",
            priority=95,
            target_profile="darkos-cvm",
        )
        client = HttpIwqClient(base_url=f"http://127.0.0.1:{self.port}")
        planner = DispatchPlanner(projects_root=Path(self.tmp.name) / "projects")
        engine = DispatcherEngine(
            client=client,
            planner=planner,
            tracker_root=Path(self.tmp.name) / "tracker",
        )

        outcome = engine.run_once(worker_id="integ-w1", dry_run=True)
        self.assertTrue(outcome["dispatched"])
        self.assertTrue(outcome["ok"])
        self.assertEqual(outcome["idea"]["status"], "completed")

        updated = self.store.get_idea(item.idea_id)
        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.lease_epoch, 1)
        events = [e.event_type for e in self.store.list_events(idea_id=item.idea_id)]
        self.assertIn("claimed", events)
        self.assertIn("phase_changed", events)
        self.assertIn("completed", events)
        self.assertTrue((Path(self.tmp.name) / "tracker" / ".tracker" / "events.jsonl").is_file())

    def test_concurrent_soak_dedup_reap_and_fencing(self) -> None:
        sentinel, _ = self.store.enqueue(
            title="Sentinel Reap Fencing",
            spec_markdown="Check expired lease reap and HTTP 409 fencing.",
            priority=100,
            target_profile="bilterm-claude",
        )
        c1 = self.store.claim(worker_id="stale-w", ttl_sec=10)
        with contextlib.closing(sqlite3.connect(str(self.db_path))) as conn:
            conn.execute(
                "UPDATE ideas SET lease_expires_at = ? WHERE idea_id = ?",
                ("2020-01-01T00:00:00Z", sentinel.idea_id),
            )
            conn.commit()
        reaped = self.store.reap_expired(actor="test-reaper")
        self.assertIn(sentinel.idea_id, reaped["requeued"])
        c2 = self.store.claim(worker_id="fresh-w", ttl_sec=10)
        self.assertEqual(c2.lease_epoch, c1.lease_epoch + 1)

        stale_payload = json.dumps(
            {"worker_id": "stale-w", "lease_epoch": c1.lease_epoch, "result_summary": {}}
        ).encode("utf-8")
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/v1/ideas/{sentinel.idea_id}/complete",
            data=stale_payload,
            method="POST",
        )
        req.add_header("Content-Type", "application/json")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urlopen_loopback_safe(req, timeout=3.0)
        try:
            self.assertEqual(ctx.exception.code, 409)
        finally:
            ctx.exception.close()
        self.store.cancel(idea_id=sentinel.idea_id, reason="fencing verified")

        profiles = ("bilterm-claude", "darkos-cvm", "auto")
        job_ids: list[str] = []
        for idx in range(6):
            item, dedup = self.store.enqueue(
                title=f"Soak Job {idx + 1}",
                spec_markdown=f"Spec body {idx + 1}",
                priority=60 + idx,
                target_profile=profiles[idx % len(profiles)],
            )
            self.assertFalse(dedup)
            job_ids.append(item.idea_id)

        dup_item, is_dup = self.store.enqueue(
            title="Soak Job 1",
            spec_markdown="Spec body 1",
            target_profile="bilterm-claude",
        )
        self.assertTrue(is_dup)
        self.assertEqual(dup_item.idea_id, job_ids[0])

        client = HttpIwqClient(base_url=f"http://127.0.0.1:{self.port}")
        planner = DispatchPlanner(projects_root=Path(self.tmp.name) / "projects")
        engine = DispatcherEngine(
            client=client,
            planner=planner,
            tracker_root=Path(self.tmp.name) / "tracker",
        )
        stats = engine.run_daemon(
            worker_prefix="soak",
            concurrency=3,
            max_jobs=6,
            poll_sec=0.02,
            ttl_sec=10,
            dry_run=True,
        )
        self.assertEqual(stats["succeeded"], 6)
        self.assertEqual(stats["failed"], 0)
        for idea_id in job_ids:
            updated = self.store.get_idea(idea_id)
            self.assertEqual(updated.status, "completed")
            evs = [e.event_type for e in self.store.list_events(idea_id=idea_id)]
            self.assertEqual(evs.count("claimed"), 1)
            self.assertIn("enqueued", evs)
            self.assertIn("completed", evs)
        for item in self.store.list_ideas(limit=50):
            self.assertNotIn(item.status, ACTIVE_LEASE_STATUSES)

    def test_mock_bilterm_rpc_end_to_end_dispatch(self) -> None:
        token = "integ-bilterm-token"
        lock = threading.Lock()
        playbook_calls = 0

        class _Handler(BaseHTTPRequestHandler):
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
                nonlocal playbook_calls
                if self.headers.get("Authorization") != f"Bearer {token}":
                    self._send(401, {"error": "unauthorized"})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                req_id = body.get("id", 1)
                if body.get("method") == "workspace.status":
                    self._send(200, {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                    return
                if body.get("method") == "playbook.run":
                    with lock:
                        playbook_calls += 1
                    self._send(200, {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                    return
                self._send(200, {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})

        tok_path = Path(self.tmp.name) / "bilterm-http.token"
        fd = os.open(str(tok_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, f"{token}\n".encode("utf-8"))
        finally:
            os.close(fd)

        b_srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        b_port = b_srv.server_address[1]
        b_th = threading.Thread(target=b_srv.serve_forever, daemon=True)
        b_th.start()
        try:
            ids = []
            for idx in range(2):
                item, _ = self.store.enqueue(
                    title=f"Bilterm RPC Job {idx + 1}",
                    spec_markdown=f"Run playbook {idx + 1}",
                    priority=80,
                    target_profile="bilterm-claude",
                )
                ids.append(item.idea_id)

            reg = _BiltermOnlyRegistry()
            b_client = BiltermHttpClient(base_url=f"http://127.0.0.1:{b_port}", token_path=tok_path)
            engine = DispatcherEngine(
                client=HttpIwqClient(base_url=f"http://127.0.0.1:{self.port}"),
                registry=reg,
                planner=DispatchPlanner(registry=reg, projects_root=Path(self.tmp.name) / "projects"),
                tracker_root=Path(self.tmp.name) / "tracker",
                bilterm_client=b_client,
            )
            stats = engine.run_daemon(
                worker_prefix="rpc",
                concurrency=2,
                max_jobs=2,
                poll_sec=0.02,
                ttl_sec=10,
                dry_run=False,
            )
            self.assertEqual(stats["succeeded"], 2)
            self.assertEqual(playbook_calls, 2)
            for idea_id in ids:
                updated = self.store.get_idea(idea_id)
                self.assertEqual(updated.status, "completed")
                self.assertEqual(updated.result_summary["transport"], "bilterm-rpc")
        finally:
            b_srv.shutdown()
            b_srv.server_close()
            b_th.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
