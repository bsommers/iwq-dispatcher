# ADR-001: `bilterm` as the Operator Cockpit and Agent PTY Control Plane

- **Status**: Accepted
- **Date**: 2026-12-19

## Decision

Treat `bilterm` as the primary terminal/agent cockpit for spawned workers, generating declarative TOML playbooks (`bilterm run`) and driving live daemons over authenticated loopback JSON-RPC (`127.0.0.1:8088/rpc`).

## Rationale

`bilterm` natively supports split-pane layouts, OSC 133 command blocks, `!ECHO` password safety, inter-agent mailboxes (`:agent`), remote `:ssh-tmux`, and `bilterm-discord-bridge` alerts — avoiding custom PTY supervisors.
