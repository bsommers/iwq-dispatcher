"""Supervised worker engine with lease heartbeat renewal and circuit breaker."""

from __future__ import annotations

import os
import signal
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Sequence

from .iwq_client import IwqClient
from .models import DispatchPlan, DispatcherError, ExecutionResult
from .planner import DispatchPlanner
from .registry import ToolRegistryClient
from .substrates.bilterm import BiltermHttpClient
from .tracker import emit_tracker_event


class DispatcherEngine:
    """Coordinates idea claiming, planning, execution, heartbeats, and completion."""

    def __init__(
        self,
        *,
        client: IwqClient,
        registry: ToolRegistryClient | None = None,
        planner: DispatchPlanner | None = None,
        tracker_root: Path | None = None,
        max_consecutive_failures: int = 3,
        bilterm_client: BiltermHttpClient | None = None,
    ) -> None:
        self.client = client
        self.registry = registry or ToolRegistryClient()
        self.planner = planner or DispatchPlanner(registry=self.registry)
        self.tracker_root = tracker_root or Path.cwd()
        self.max_consecutive_failures = max_consecutive_failures
        self.bilterm_client = bilterm_client

    def doctor(self) -> dict[str, Any]:
        """Probe iwq, dboot-mcp, and ecosystem tools."""
        iwq_status: dict[str, Any]
        try:
            iwq_status = self.client.health()
        except DispatcherError as exc:
            iwq_status = {"ok": False, "error": str(exc)}

        dboot_live = self.registry.ping_dboot_mcp()
        tools = {k: v.to_dict() for k, v in self.registry.resolve_all().items()}
        return {
            "ok": bool(iwq_status.get("ok")),
            "iwq": iwq_status,
            "dboot_mcp_live": dboot_live,
            "tools": tools,
        }

    def plan_idea(
        self,
        idea_id: str,
        *,
        worker_id: str = "planner",
        override_profile: str | None = None,
    ) -> DispatchPlan:
        """Fetch an idea and synthesize its DispatchPlan."""
        idea = self.client.get_idea(idea_id)
        epoch = max(1, int(idea.get("lease_epoch") or 0))
        return self.planner.build_plan(
            idea,
            worker_id=worker_id,
            lease_epoch=epoch,
            override_profile=override_profile,
        )

    def _write_secure_spec(self, plan: DispatchPlan, spec_markdown: str) -> Path:
        spec_path = Path(plan.spec_file)
        spec_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(spec_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, spec_markdown.encode("utf-8"))
        finally:
            os.close(fd)
        return spec_path

    def _execute_plan(
        self,
        plan: DispatchPlan,
        idea: dict[str, Any],
        *,
        dry_run: bool,
        ttl_sec: int,
    ) -> ExecutionResult:
        if dry_run:
            self.client.heartbeat(
                idea_id=plan.idea_id,
                worker_id=plan.worker_id,
                lease_epoch=plan.lease_epoch,
                ttl_sec=ttl_sec,
                status="building",
            )
            emit_tracker_event(
                root_dir=self.tracker_root,
                worker_id=plan.worker_id,
                idea_id=plan.idea_id,
                phase="completed-dry-run",
                message=f"dry-run substrate={plan.substrate} profile={plan.profile}",
            )
            return ExecutionResult(
                ok=True,
                dry_run=True,
                exit_code=0,
                summary={
                    "repo_path": plan.workspace_dir,
                    "verify_passed": True,
                    "artifact_paths": [plan.spec_file],
                    "bilterm_coord": f"iwq-{plan.workspace_slug}",
                    "dry_run": True,
                },
            )

        self._write_secure_spec(plan, str(idea.get("spec_markdown") or ""))
        Path(plan.workspace_dir).mkdir(parents=True, exist_ok=True)

        stop_hb = threading.Event()
        hb_errors: list[str] = []

        def _hb_loop() -> None:
            interval = max(1.0, ttl_sec / 3.0)
            while not stop_hb.wait(interval):
                try:
                    self.client.heartbeat(
                        idea_id=plan.idea_id,
                        worker_id=plan.worker_id,
                        lease_epoch=plan.lease_epoch,
                        ttl_sec=ttl_sec,
                        status="building",
                    )
                except DispatcherError as exc:
                    hb_errors.append(str(exc))
                    return

        hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        hb_thread.start()
        rpc_resp: dict[str, Any] | None = None
        proc: subprocess.CompletedProcess[str] | None = None
        try:
            self.client.heartbeat(
                idea_id=plan.idea_id,
                worker_id=plan.worker_id,
                lease_epoch=plan.lease_epoch,
                ttl_sec=ttl_sec,
                status="planning",
            )
            emit_tracker_event(
                root_dir=self.tracker_root,
                worker_id=plan.worker_id,
                idea_id=plan.idea_id,
                phase="executing",
                message=f"running {' '.join(plan.command_argv[:3])}",
            )

            # Prefer authenticated bilterm HTTP RPC when selected and reachable
            bilterm_path = plan.resolved_tools.get("bilterm")
            if (
                plan.substrate == "bilterm"
                and self.bilterm_client is not None
                and self.bilterm_client.is_available()
            ):
                rpc_resp = self.bilterm_client.rpc(
                    "playbook.run",
                    {
                        "name": f"iwq-{plan.workspace_slug}",
                        "toml": plan.bilterm_playbook_toml,
                        "idea_id": plan.idea_id,
                        "worker_id": plan.worker_id,
                    },
                )
            elif plan.substrate == "bilterm" and bilterm_path:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".toml", prefix=f"iwq-{plan.workspace_slug}-", delete=False
                ) as tf:
                    tf.write(plan.bilterm_playbook_toml)
                    pb_path = tf.name
                try:
                    proc = subprocess.run(
                        [bilterm_path, "run", pb_path],
                        text=True,
                        capture_output=True,
                        check=False,
                    )
                finally:
                    Path(pb_path).unlink(missing_ok=True)
            else:
                proc = subprocess.run(
                    plan.command_argv,
                    text=True,
                    capture_output=True,
                    check=False,
                )
        finally:
            stop_hb.set()
            hb_thread.join(timeout=2)

        if hb_errors:
            return ExecutionResult(
                ok=False,
                dry_run=False,
                exit_code=1,
                summary={},
                error_detail=f"heartbeat failed: {hb_errors[0]}",
            )
        if rpc_resp is not None:
            if "error" in rpc_resp:
                return ExecutionResult(
                    ok=False,
                    dry_run=False,
                    exit_code=1,
                    summary={},
                    error_detail=str(rpc_resp["error"]),
                )
            return ExecutionResult(
                ok=True,
                dry_run=False,
                exit_code=0,
                summary={
                    "repo_path": plan.workspace_dir,
                    "verify_passed": True,
                    "artifact_paths": [plan.spec_file],
                    "bilterm_coord": f"iwq-{plan.workspace_slug}",
                    "transport": "bilterm-rpc",
                },
            )
        assert proc is not None
        if proc.returncode != 0:
            err_tail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[-1000:]
            return ExecutionResult(
                ok=False,
                dry_run=False,
                exit_code=proc.returncode,
                summary={},
                error_detail=err_tail,
            )
        return ExecutionResult(
            ok=True,
            dry_run=False,
            exit_code=0,
            summary={
                "repo_path": plan.workspace_dir,
                "verify_passed": True,
                "artifact_paths": [plan.spec_file],
                "bilterm_coord": f"iwq-{plan.workspace_slug}",
            },
        )

    def run_once(
        self,
        *,
        worker_id: str,
        ttl_sec: int = 300,
        profiles: Sequence[str] | None = None,
        override_profile: str | None = None,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Claim at most one pending idea, execute or dry-run it, and report final status."""
        claim = self.client.claim(worker_id=worker_id, ttl_sec=ttl_sec, profiles=profiles)
        if not claim.get("claimed") or not claim.get("idea"):
            return {"dispatched": False, "reason": "queue_empty"}

        idea = dict(claim["idea"])
        epoch = int(claim["lease_epoch"])
        plan = self.planner.build_plan(
            idea,
            worker_id=worker_id,
            lease_epoch=epoch,
            override_profile=override_profile,
        )

        try:
            res = self._execute_plan(plan, idea, dry_run=dry_run, ttl_sec=ttl_sec)
        except Exception as exc:
            self.client.fail(
                idea_id=plan.idea_id,
                worker_id=worker_id,
                lease_epoch=epoch,
                error_detail=str(exc),
                retryable=True,
            )
            return {
                "dispatched": True,
                "ok": False,
                "idea_id": plan.idea_id,
                "lease_epoch": epoch,
                "error": str(exc),
                "plan": plan.to_dict(),
            }

        if res.ok:
            completed = self.client.complete(
                idea_id=plan.idea_id,
                worker_id=worker_id,
                lease_epoch=epoch,
                result_summary=res.summary,
            )
            return {
                "dispatched": True,
                "ok": True,
                "dry_run": dry_run,
                "idea": completed.get("idea"),
                "plan": plan.to_dict(),
            }

        failed = self.client.fail(
            idea_id=plan.idea_id,
            worker_id=worker_id,
            lease_epoch=epoch,
            error_detail=res.error_detail,
            retryable=True,
        )
        return {
            "dispatched": True,
            "ok": False,
            "dry_run": dry_run,
            "idea": failed.get("idea"),
            "error": res.error_detail,
            "plan": plan.to_dict(),
        }

    def run_daemon(
        self,
        *,
        worker_prefix: str = "w",
        concurrency: int = 1,
        poll_sec: float = 5.0,
        max_jobs: int | None = None,
        ttl_sec: int = 300,
        dry_run: bool = True,
    ) -> dict[str, Any]:
        """Supervised worker loop with SIGINT/SIGTERM drain and consecutive-failure circuit breaker."""
        stop_event = threading.Event()

        def _handle_sig(_signum: int, _frame: Any) -> None:
            stop_event.set()

        prev_int = signal.getsignal(signal.SIGINT)
        prev_term = signal.getsignal(signal.SIGTERM)
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, _handle_sig)
            signal.signal(signal.SIGTERM, _handle_sig)

        stats_lock = threading.Lock()
        processed = 0
        succeeded = 0
        failed = 0
        consecutive_failures = 0
        circuit_tripped = False

        def _worker(slot: int) -> None:
            nonlocal processed, succeeded, failed, consecutive_failures, circuit_tripped
            wid = f"{worker_prefix}-{slot}"
            while not stop_event.is_set():
                with stats_lock:
                    if circuit_tripped or (max_jobs is not None and processed >= max_jobs):
                        return
                outcome = self.run_once(worker_id=wid, ttl_sec=ttl_sec, dry_run=dry_run)
                if not outcome.get("dispatched"):
                    if max_jobs is not None:
                        return
                    stop_event.wait(poll_sec)
                    continue
                with stats_lock:
                    processed += 1
                    if outcome.get("ok"):
                        succeeded += 1
                        consecutive_failures = 0
                    else:
                        failed += 1
                        consecutive_failures += 1
                        if consecutive_failures > self.max_consecutive_failures:
                            circuit_tripped = True
                            stop_event.set()
                            return
                    if max_jobs is not None and processed >= max_jobs:
                        stop_event.set()
                        return

        try:
            threads = [threading.Thread(target=_worker, args=(i + 1,), daemon=True) for i in range(max(1, concurrency))]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        finally:
            if threading.current_thread() is threading.main_thread():
                signal.signal(signal.SIGINT, prev_int)
                signal.signal(signal.SIGTERM, prev_term)

        return {
            "processed": processed,
            "succeeded": succeeded,
            "failed": failed,
            "circuit_tripped": circuit_tripped,
        }
