#!/usr/bin/env python3
"""Ephemeral loopback soak harness for iwq + iwq-dispatcher."""

from __future__ import annotations

import argparse
import contextlib
import gc
import json
import os
import secrets
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Sequence

DISP_ROOT = Path(__file__).resolve().parents[1]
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
    """Forces bilterm available and cvm/darkos unavailable for RPC soak routing."""

    def resolve_all(self, names: Sequence[str] = DEFAULT_TOOLS) -> dict[str, ToolCoordinate]:
        out: dict[str, ToolCoordinate] = {}
        for name in names:
            if name == "bilterm":
                out[name] = ToolCoordinate(
                    name=name,
                    available=True,
                    executable="/mock/bilterm",
                    source="soak-mock",
                )
            else:
                out[name] = ToolCoordinate(
                    name=name,
                    available=False,
                    source="soak-mock",
                )
        return out


def _start_mock_bilterm(expected_token: str) -> tuple[ThreadingHTTPServer, threading.Thread, dict[str, Any]]:
    state: dict[str, Any] = {"lock": threading.Lock(), "playbook_calls": 0}

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self) -> None:  # noqa: N802
            if self.headers.get("Authorization") != f"Bearer {expected_token}":
                self._send_json(401, {"error": "unauthorized"})
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            req_id = body.get("id", 1)
            method = body.get("method")
            if method == "workspace.status":
                self._send_json(200, {"jsonrpc": "2.0", "id": req_id, "result": {"ok": True}})
                return
            if method == "playbook.run":
                with state["lock"]:
                    state["playbook_calls"] += 1
                self._send_json(
                    200,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"ok": True, "name": (body.get("params") or {}).get("name", "")},
                    },
                )
                return
            self._send_json(
                200,
                {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"unknown method: {method}"}},
            )

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, th, state


def _verify_stale_complete_409(base_url: str, idea_id: str, worker_id: str, stale_epoch: int) -> bool:
    payload = json.dumps(
        {"worker_id": worker_id, "lease_epoch": stale_epoch, "result_summary": {}}
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/v1/ideas/{idea_id}/complete",
        data=payload,
        method="POST",
    )
    req.add_header("Content-Type", "application/json")
    try:
        with urlopen_loopback_safe(req, timeout=5.0) as resp:
            resp.read()
            return False
    except urllib.error.HTTPError as err:
        try:
            err.read()
            return err.code == 409
        finally:
            err.close()


class _CountingBiltermClient(BiltermHttpClient):
    """Wraps a live BiltermHttpClient to count playbook.run RPCs and use a safe no-spawn playbook."""

    def __init__(self, inner: BiltermHttpClient) -> None:
        super().__init__(
            base_url=inner.base_url,
            token=inner._explicit_token,
            token_path=inner.token_path,
            timeout=inner.timeout,
        )
        self._lock = threading.Lock()
        self.playbook_calls = 0

    def rpc(self, method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
        call_params = dict(params or {})
        if method == "playbook.run":
            pb_name = str(call_params.get("name") or "iwq-live-soak")
            call_params["toml"] = (
                f"name = {json.dumps(pb_name)}\n\n"
                "[[steps]]\n"
                'action = "colon"\n'
                'command = ":agent enable on"\n'
            )
        resp = super().rpc(method, call_params, req_id=req_id)
        if method == "playbook.run" and "error" not in resp:
            with self._lock:
                self.playbook_calls += 1
        return resp


def _write_token_0600(path: Path, token: str) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, f"{token}\n".encode("utf-8"))
    finally:
        os.close(fd)


def run_soak(*, jobs: int, concurrency: int, ttl: int, mode: str) -> dict[str, Any]:
    started = time.monotonic()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            db_path = tmp_path / "soak.db"
            srv = create_server(bind="127.0.0.1:0", db_path=db_path)
            port = srv.server_address[1]
            iwq_url = f"http://127.0.0.1:{port}"
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()

            bilterm_srv: ThreadingHTTPServer | None = None
            bilterm_th: threading.Thread | None = None
            bilterm_state: dict[str, Any] = {"playbook_calls": 0}
            bilterm_client: BiltermHttpClient | None = None
            registry: ToolRegistryClient | None = None

            try:
                store = IdeaStore(db_path)
                store.init_db()

                if mode == "mock-bilterm":
                    token = secrets.token_hex(16)
                    token_path = tmp_path / "bilterm-http.token"
                    _write_token_0600(token_path, token)
                    bilterm_srv, bilterm_th, bilterm_state = _start_mock_bilterm(token)
                    b_port = bilterm_srv.server_address[1]
                    bilterm_client = BiltermHttpClient(
                        base_url=f"http://127.0.0.1:{b_port}",
                        token_path=token_path,
                    )
                    registry = _BiltermOnlyRegistry()
                elif mode == "live-bilterm":
                    live_client = BiltermHttpClient()
                    if not live_client.is_available():
                        raise RuntimeError(
                            f"live bilterm daemon unavailable at {live_client.base_url} (token: {live_client.token_path})"
                        )
                    bilterm_client = _CountingBiltermClient(live_client)
                    registry = _BiltermOnlyRegistry()

                # Expired-lease fencing check on an isolated sentinel idea
                sentinel, _ = store.enqueue(
                    title="Soak Fencing Sentinel",
                    spec_markdown="Verify lease reaping and stale epoch 409 fencing.",
                    priority=100,
                    target_profile="bilterm-claude",
                )
                first_claim = store.claim(worker_id="soak-stale", ttl_sec=ttl)
                with contextlib.closing(sqlite3.connect(str(db_path))) as conn:
                    conn.execute(
                        "UPDATE ideas SET lease_expires_at = ? WHERE idea_id = ?",
                        ("2020-01-01T00:00:00Z", sentinel.idea_id),
                    )
                    conn.commit()
                reaped = store.reap_expired(actor="soak-reaper")
                second_claim = store.claim(worker_id="soak-fresh", ttl_sec=ttl)
                stale_rejected = _verify_stale_complete_409(
                    iwq_url,
                    sentinel.idea_id,
                    "soak-stale",
                    first_claim.lease_epoch,
                )
                fencing_verified = (
                    sentinel.idea_id in reaped["requeued"]
                    and second_claim.claimed
                    and second_claim.lease_epoch == first_claim.lease_epoch + 1
                    and stale_rejected
                )
                store.cancel(idea_id=sentinel.idea_id, reason="soak fencing check complete", actor="soak")

                # Enqueue N unique ideas + 1 duplicate submission
                profiles = (
                    ("bilterm-claude", "darkos-cvm", "auto")
                    if mode == "dry-run"
                    else ("bilterm-claude", "bilterm-agy")
                )
                job_ids: list[str] = []
                first_payload: tuple[str, str, str] | None = None
                for idx in range(jobs):
                    title = f"Soak Idea {idx + 1}"
                    spec = f"Implement deterministic soak artifact {idx + 1}."
                    profile = profiles[idx % len(profiles)]
                    item, dedup = store.enqueue(
                        title=title,
                        spec_markdown=spec,
                        priority=50 + (idx % 40),
                        target_profile=profile,
                        tags=["soak", mode],
                    )
                    if dedup:
                        raise RuntimeError(f"unexpected dedup on unique job {idx + 1}")
                    job_ids.append(item.idea_id)
                    if first_payload is None:
                        first_payload = (title, spec, profile)

                dedup_verified = False
                if first_payload is not None:
                    dup_item, is_dup = store.enqueue(
                        title=first_payload[0],
                        spec_markdown=first_payload[1],
                        target_profile=first_payload[2],
                    )
                    dedup_verified = is_dup and dup_item.idea_id == job_ids[0]

                client = HttpIwqClient(base_url=iwq_url)
                planner = DispatchPlanner(
                    registry=registry,
                    projects_root=tmp_path / "projects",
                )
                engine = DispatcherEngine(
                    client=client,
                    registry=registry,
                    planner=planner,
                    tracker_root=tmp_path / "tracker",
                    bilterm_client=bilterm_client,
                )
                stats = engine.run_daemon(
                    worker_prefix="soak",
                    concurrency=concurrency,
                    poll_sec=0.05,
                    max_jobs=jobs,
                    ttl_sec=ttl,
                    dry_run=(mode == "dry-run"),
                )

                completed = 0
                zero_duplicate_claims = True
                ledger_verified = True
                for idea_id in job_ids:
                    item = store.get_idea(idea_id)
                    if item.status == "completed":
                        completed += 1
                    evs = store.list_events(idea_id=idea_id, limit=100)
                    ev_types = [e.event_type for e in evs]
                    if ev_types.count("claimed") != 1:
                        zero_duplicate_claims = False
                    if not {"enqueued", "claimed", "completed"}.issubset(set(ev_types)):
                        ledger_verified = False

                all_ideas = store.list_ideas(limit=max(100, jobs + 20))
                zero_stuck_leases = all(i.status not in ACTIVE_LEASE_STATUSES for i in all_ideas)

                lineage_nodes = 0
                lineage_edges = 0
                try:
                    from iwq.lineage import build_lineage_graph
                except ImportError:
                    build_lineage_graph = None
                if build_lineage_graph is not None:
                    graph, _ = build_lineage_graph(store)
                    lineage_nodes = len(graph.nodes)
                    lineage_edges = len(graph.edges)
            finally:
                if bilterm_srv is not None:
                    bilterm_srv.shutdown()
                    bilterm_srv.server_close()
                if bilterm_th is not None:
                    bilterm_th.join(timeout=3)
                srv.shutdown()
                srv.server_close()
                th.join(timeout=3)

        gc.collect()
        resource_warnings = sum(1 for w in caught if issubclass(w.category, ResourceWarning))

    bilterm_rpc_calls = (
        bilterm_client.playbook_calls
        if isinstance(bilterm_client, _CountingBiltermClient)
        else int(bilterm_state.get("playbook_calls", 0))
    )
    ok = (
        completed == jobs
        and stats.get("failed", 0) == 0
        and not stats.get("circuit_tripped", False)
        and dedup_verified
        and fencing_verified
        and zero_duplicate_claims
        and zero_stuck_leases
        and ledger_verified
        and (mode not in {"mock-bilterm", "live-bilterm"} or bilterm_rpc_calls == jobs)
    )
    return {
        "ok": ok,
        "mode": mode,
        "jobs": jobs,
        "concurrency": concurrency,
        "completed": completed,
        "dedup_verified": dedup_verified,
        "fencing_verified": fencing_verified,
        "bilterm_rpc_calls": bilterm_rpc_calls,
        "lineage_nodes": lineage_nodes,
        "lineage_edges": lineage_edges,
        "resource_warnings": resource_warnings,
        "elapsed_sec": round(time.monotonic() - started, 4),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ephemeral iwq + dispatcher soak test.")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--ttl", type=int, default=10)
    parser.add_argument("--mode", choices=("dry-run", "mock-bilterm", "live-bilterm"), default="dry-run")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    report = run_soak(
        jobs=max(1, args.jobs),
        concurrency=max(1, args.concurrency),
        ttl=max(1, args.ttl),
        mode=args.mode,
    )
    print(json.dumps(report, indent=2 if args.as_json else None))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
