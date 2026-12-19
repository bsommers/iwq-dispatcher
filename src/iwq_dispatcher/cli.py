"""CLI entrypoint (`iwq-dispatch`) for Part 2 dispatcher."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import DispatcherEngine
from .iwq_client import CliIwqClient, HttpIwqClient, IwqClient
from .models import DispatcherError


def _make_client(args: argparse.Namespace) -> IwqClient:
    if args.iwq_db:
        return CliIwqClient(iwq_bin=args.iwq_bin, db_path=args.iwq_db)
    return HttpIwqClient(base_url=args.iwq_url)


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--iwq-url", default="http://127.0.0.1:8796", help="Loopback iwq-httpd URL")
    common.add_argument("--iwq-db", default=None, help="Optional SQLite DB path (uses iwq CLI directly)")
    common.add_argument("--iwq-bin", default="iwq", help="Path to iwq CLI binary when using --iwq-db")
    common.add_argument("--json", action="store_true", help="Emit JSON output")

    p = argparse.ArgumentParser(prog="iwq-dispatch", description="Idea Work Queue Part 2 Dispatcher")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor", parents=[common], help="Probe iwq, dboot-mcp, and substrate tools")

    p_plan = sub.add_parser("plan", parents=[common], help="Synthesize DispatchPlan for an idea")
    p_plan.add_argument("idea_id", help="Target idea_id")
    p_plan.add_argument("--worker", default="planner", help="Worker identifier")
    p_plan.add_argument("--profile", default=None, help="Override target dispatch profile")

    p_pb = sub.add_parser("render-playbook", parents=[common], help="Render bilterm TOML playbook")
    p_pb.add_argument("--idea-id", required=True, help="Target idea_id")
    p_pb.add_argument("--worker", default="worker-1", help="Worker identifier")
    p_pb.add_argument("--profile", default=None, help="Override target dispatch profile")
    p_pb.add_argument("--out", default=None, help="Write TOML playbook to FILE instead of stdout")

    p_once = sub.add_parser("once", parents=[common], help="Claim and dispatch one pending idea")
    p_once.add_argument("--worker", default="worker-1", help="Worker identifier")
    p_once.add_argument("--ttl", type=int, default=300, help="Lease TTL in seconds")
    p_once.add_argument("--profile", default=None, help="Override substrate profile")
    mode = p_once.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    mode.add_argument("--execute", dest="dry_run", action="store_false")

    p_daemon = sub.add_parser("daemon", parents=[common], help="Run supervised worker pool")
    p_daemon.add_argument("--worker-prefix", default="w", help="Worker ID prefix")
    p_daemon.add_argument("--concurrency", type=int, default=1, help="Worker thread count")
    p_daemon.add_argument("--poll-sec", type=float, default=5.0, help="Idle poll interval")
    p_daemon.add_argument("--max-jobs", type=int, default=None, help="Stop after N jobs")
    p_daemon.add_argument("--ttl", type=int, default=300, help="Lease TTL in seconds")
    dmode = p_daemon.add_mutually_exclusive_group()
    dmode.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    dmode.add_argument("--execute", dest="dry_run", action="store_false")

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    engine = DispatcherEngine(client=_make_client(args))

    try:
        if args.cmd == "doctor":
            print(json.dumps(engine.doctor(), indent=2))
            return 0
        if args.cmd == "plan":
            plan = engine.plan_idea(args.idea_id, worker_id=args.worker, override_profile=args.profile)
            print(json.dumps(plan.to_dict(), indent=2))
            return 0
        if args.cmd == "render-playbook":
            plan = engine.plan_idea(args.idea_id, worker_id=args.worker, override_profile=args.profile)
            if args.out:
                Path(args.out).write_text(plan.bilterm_playbook_toml, encoding="utf-8")
                if args.json:
                    print(json.dumps({"ok": True, "out": args.out, "idea_id": plan.idea_id}))
                else:
                    print(f"wrote {args.out}")
            else:
                print(plan.bilterm_playbook_toml)
            return 0
        if args.cmd == "once":
            res = engine.run_once(
                worker_id=args.worker,
                ttl_sec=args.ttl,
                override_profile=args.profile,
                dry_run=args.dry_run,
            )
            print(json.dumps(res, indent=2))
            return 0 if res.get("ok", True) else 1
        if args.cmd == "daemon":
            res = engine.run_daemon(
                worker_prefix=args.worker_prefix,
                concurrency=args.concurrency,
                poll_sec=args.poll_sec,
                max_jobs=args.max_jobs,
                ttl_sec=args.ttl,
                dry_run=args.dry_run,
            )
            print(json.dumps(res, indent=2))
            return 0 if not res.get("circuit_tripped") else 1
    except DispatcherError as exc:
        print(json.dumps({"error": str(exc)}) if args.json else f"iwq-dispatch error: {exc}", file=sys.stderr)
        return 1

    return 2
