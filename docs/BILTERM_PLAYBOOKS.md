# Bilterm Playbooks & HTTP RPC Integration

## Generated TOML Playbooks

`iwq-dispatch render-playbook --idea-id <id>` outputs a `bilterm run` TOML playbook:

- Splits the workspace (`:vsplit`)
- Enables the agent traffic bus (`:agent enable on`)
- Names Pane 1 (`<worker_id>`) and Pane 2 (`iwq-<slug>`)
- Emits an OSC 133 `feed_output` status marker in Pane 1
- Executes the substrate command in Pane 2

## Running Against Live Bilterm Daemon (`127.0.0.1:8088`)

When `bilterm-daemon.service` is active:
1. `BiltermHttpClient` reads the Bearer token from `$XDG_RUNTIME_DIR/bilterm/bilterm-http.token`.
2. Sends JSON-RPC 2.0 calls to `http://127.0.0.1:8088/rpc` (`workspace.status`, `playbook.run`, `pane.exec`).
