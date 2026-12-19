# AGENTS.md — iwq-dispatcher

Repository guidance for AI coding agents working in `iwq-dispatcher` (`https://github.com/bsommers/iwq-dispatcher`).

## Scope

Part 2 of the Idea Work Queue system (master spec in `../iwq-umbrella/SPEC.md`). Consumes leased ideas from `iwq` and dispatches workers across `bilterm`, `darkos`, `cvm`, `mad`/`mads`, `prov-vm`, and `om1`.

## Constraints

1. Python 3.11+ standard library only (`dependencies = []`).
2. Never use `subprocess(..., shell=True)` anywhere in `src/`.
3. Never hardcode user-specific absolute paths or private host IPs/tokens in committed files.
4. Run `./scripts/verify.sh` locally and verify 100% pass before committing or pushing.
5. Keep `docs/CHANGELOG.md` updated on every change.
