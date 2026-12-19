# iwq-dispatcher — Idea Work Queue Dispatcher (Part 2)

Autonomous worker spawner and execution orchestrator for the **Idea Work Queue (`iwq`)**. Resolves capabilities dynamically via `dboot-mcp` (`127.0.0.1:8795`) and dispatches builds across `bilterm`, `darkos`, `cvm`, `mad`/`mads`, `prov-vm` (`*-devvm`), and remote Linux build host `om1`.

- **Status**: `v0.1.0` operational stdlib core
- **License**: Apache-2.0
- **Repository**: `https://github.com/bsommers/iwq-dispatcher`
- **Umbrella Spec**: [`../iwq-umbrella`](https://github.com/bsommers/iwq-umbrella)
- **Part 1 Queue**: [`../iwq`](https://github.com/bsommers/iwq)

## Features

- **Dual Queue Transport**: Connects to `iwq-httpd` (`127.0.0.1:8796`) over HTTP or directly to `iwq --db ... --json` CLI.
- **Registry-First Tool Resolution**: Queries live `dboot-mcp` (`http://127.0.0.1:8795/mcp` `catalog_search`) with automatic fallback to `~/.local/share/dboot/catalog.json`, `~/.local/share/swe-skills/tool-registry.json`, and `PATH`.
- **Pluggable Execution Substrates**: `darkos-cvm`, `bilterm-claude`, `bilterm-agy`, `mad-routed`, `devvm` (`prov-vm` over `win-devvm`/`lin-devvm`/`freebsd-kvm`), and `om1-remote` (Arch/Omarchy Linux build offloading via `buildwatch` / SSH).
- **`bilterm` Control Plane**: Generates deterministic TOML playbooks (`bilterm run`) and integrates with `bilterm` HTTP RPC (`127.0.0.1:8088`, Bearer auth).
- **Safe Supervision**: Explicit `argv` lists (never `shell=True`), `0600` spec files, background `lease_epoch` heartbeat renewal, `.tracker/` Gantt event emission, and consecutive-failure circuit breaker (`> 3` failures).

## Quickstart

```bash
# Run verification suite (smoke, unit, integration)
./scripts/verify.sh

# Probe iwq, dboot-mcp, and host substrate tools
./bin/iwq-dispatch doctor --json

# Dry-run one leased idea
./bin/iwq-dispatch once --iwq-url http://127.0.0.1:8796 --worker w1 --dry-run --json
```

## Documentation

- [SPEC.md](SPEC.md) — Part 2 Detailed Build Specification
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Dispatcher pipeline & supervision design
- [docs/SUBSTRATES.md](docs/SUBSTRATES.md) — Substrate integration contracts (`bilterm`, `cvm`, `darkos`, `mad`/`mads`, `prov-vm`, `om1`)
- [docs/BILTERM_PLAYBOOKS.md](docs/BILTERM_PLAYBOOKS.md) — TOML playbook generation & HTTP RPC guide
- [docs/GETTING_STARTED.md](docs/GETTING_STARTED.md) — Setup and end-to-end examples
- [docs/CHANGELOG.md](docs/CHANGELOG.md) — Version history
- [docs/CHECKPOINT.md](docs/CHECKPOINT.md) — Baseline checkpoint
- [AGENTS.md](AGENTS.md) — Agent rules and verify gate
