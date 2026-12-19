# ADR-002: Registry-First Tool Discovery via `dboot-mcp`

- **Status**: Accepted
- **Date**: 2026-12-19

## Decision

Resolve all substrate binaries and repo coordinates dynamically through `dboot-mcp` (`http://127.0.0.1:8795/mcp`) with fallback to `~/.local/share/dboot/catalog.json`, `~/.local/share/swe-skills/tool-registry.json`, and `shutil.which`.

## Rationale

Prevents hardcoded machine paths inside committed code and adapts automatically as new tools or VMs are registered locally.
