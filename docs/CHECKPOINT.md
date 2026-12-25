# Checkpoint — `iwq-dispatcher` (`v0.1.1`)

- **Repository**: `https://github.com/bsommers/iwq-dispatcher`
- **Status**: `v0.1.1` (`53b96ef`) — stdlib dispatcher, registry client, substrate planners, supervised engine, loopback proxy bypass, `BILTERM_HTTP_URL` / `BILTERM_TOKEN_FILE` env defaults, and `--mode live-bilterm` soak harness
- **Live Verification** (2026-12-23):
  - `iwq-bilterm-daemon.service` (`http://127.0.0.1:8089`, `host_ptys: true`; port `8088` is nginx)
  - `soak_test.py --jobs 10 --concurrency 4 --mode mock-bilterm`: `ok: true`, `completed: 10`, `resource_warnings: 0`
  - `soak_test.py --jobs 10 --concurrency 4 --mode live-bilterm`: `ok: true`, `completed: 10`, `bilterm_rpc_calls: 10`, `lineage_nodes: 32`, `lineage_edges: 66`, `resource_warnings: 0`
  - `./scripts/verify.sh` + `14` unit tests (`-W error::ResourceWarning`): PASS
- **Verify Command**: `./scripts/verify.sh`
- **Docs**: [SPEC.md](../SPEC.md), [GETTING_STARTED.md](GETTING_STARTED.md), [BILTERM_PLAYBOOKS.md](BILTERM_PLAYBOOKS.md), [CHANGELOG.md](CHANGELOG.md)
- **Next Phase**: Wait for `bilterm` upstream receiver for `--iwq-lease` (`origin/main` intentionally reverted `09ab97e` until a receiver reads it; draft kept on `feat/iwq-lease` `9bfc662`).
