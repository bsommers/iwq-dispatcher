# Changelog

All notable changes to `iwq-dispatcher` are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-19

### Added
- Dual `iwq` queue client (`HttpIwqClient` for `127.0.0.1:8796` and `CliIwqClient` for local `--iwq-db`).
- Registry-first `ToolRegistryClient` querying `dboot-mcp` (`http://127.0.0.1:8795/mcp`) with automatic JSON catalog and `PATH` fallbacks.
- Pluggable substrate planners for `darkos-cvm`, `bilterm-claude`, `bilterm-agy`, `mad-routed`, `devvm` (`prov-vm` / `*-devvm`), and `om1-remote` (`buildwatch` / SSH).
- Deterministic `bilterm` TOML playbook renderer and authenticated JSON-RPC 2.0 `BiltermHttpClient`.
- Supervised `DispatcherEngine` (`doctor`, `plan`, `render-playbook`, `once`, `daemon`) with `lease_epoch` heartbeat renewal, `.tracker/` Gantt event emission, and consecutive-failure circuit breaker.
- Smoke, unit, and integration tests plus `scripts/verify.sh`.
