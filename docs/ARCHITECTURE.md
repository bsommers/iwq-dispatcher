# Architecture — `iwq-dispatcher`

## Pipeline Flow

```
iwq-httpd (:8796) / iwq CLI
         │ claim (worker_id, ttl) -> IdeaItem + lease_epoch
         ▼
DispatchPlanner ◄── ToolRegistryClient ◄── dboot-mcp (:8795) / local catalogs / PATH
         │ DispatchPlan (profile, substrate, argv, bilterm TOML)
         ▼
DispatcherEngine
   ├── Heartbeat Thread (every ttl / 3 -> iwq heartbeat with lease_epoch)
   ├── Telemetry (best-effort .tracker/events.jsonl for gantt-swarm-tracker :4780)
   └── Execution Substrate (darkos / cvm / bilterm / mad / prov-vm / om1-ssh)
         │ exit 0 / non-zero
         ▼
iwq complete / fail (fenced by worker_id + lease_epoch)
```

## Fault & Security Boundaries

- **No `shell=True`**: Every child process uses an explicit `argv` array.
- **Circuit Breaker**: `run_daemon` halts cleanly after `> 3` consecutive worker failures (`circuit_tripped: true`).
- **Signal Drain**: `SIGINT` and `SIGTERM` set `stop_event` so active workers finish heartbeating and close out leases cleanly.
