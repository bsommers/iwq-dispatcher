# Part 2 Detailed Build Specification — `iwq-dispatcher`

- **Version**: `0.1.0`
- **Repository**: `https://github.com/bsommers/iwq-dispatcher`
- **Role**: Part 2 of the two-part Idea Work Queue architecture defined in `../iwq-umbrella/SPEC.md`

---

## 1. Purpose & Responsibility Boundary

`iwq-dispatcher` consumes leased `IdeaItem` records from Part 1 (`iwq`), selects the optimal local or remote execution substrate via the **Local Tool Registry** (`dboot-mcp` + JSON catalogs), renders deterministic `bilterm` control-plane playbooks, executes workers safely without `shell=True`, renews `lease_epoch` heartbeats, and commits `complete` or `fail` transitions back to `iwq`.

## 2. Architecture Components

1. **Queue Clients (`src/iwq_dispatcher/iwq_client.py`)**:
   - `HttpIwqClient` (`http://127.0.0.1:8796`) and `CliIwqClient` (`iwq --db ... --json`).
   - Uniform `claim`, `heartbeat`, `complete`, `fail`, `get_idea`, `health` contract.
2. **Registry Client (`src/iwq_dispatcher/registry.py`)**:
   - Calls `POST http://127.0.0.1:8795/mcp` (`catalog_search`) with a `2.0s` timeout.
   - Falls back to `~/.local/share/dboot/catalog.json`, `~/.local/share/swe-skills/tool-registry.json`, and `shutil.which`.
   - Rejects paths containing shell metacharacters (`[;&|\`$><\n\r]`).
3. **Substrate Drivers (`src/iwq_dispatcher/substrates/`)**:
   - `bilterm.py`: TOML playbook generator + authenticated JSON-RPC 2.0 client (`127.0.0.1:8088`, Bearer token `$XDG_RUNTIME_DIR/bilterm/bilterm-http.token`).
   - `darkos.py`: Safe `argv` builder for `darkos make --from <spec> --into <dir> --name <slug> --executor cvm --llm-cli <cli> --yes`.
   - `cvm.py`: Safe `argv` builder for `cvm --backend <backend> --agent <agent> --dir <dir> --network <policy> -o <out> <prompt>`.
   - `mad.py`: Safe `argv` builder for `mad run --file <spec> --dir <dir>`.
   - `devvm.py`: VM profile mapping (`ubuntu`, `fedora-dev`, `freebsd-dev`, `game-dev`, `win11-dev`) for `prov-vm exec` plus `om1` remote Linux build offloading (`buildwatch run` or `ssh om1 darkos make ...`).
4. **Planner (`src/iwq_dispatcher/planner.py`)**:
   - Evaluates explicit `target_profile`, `capabilities_required`, `tags`, and live tool availability to output a deterministic `DispatchPlan`.
5. **Supervision Engine (`src/iwq_dispatcher/engine.py`)**:
   - Writes untrusted `spec_markdown` to `0600` files safely.
   - Spawns a daemon heartbeat thread renewing leases every `ttl_sec / 3` seconds.
   - Trips circuit breaker after `> 3` consecutive non-convergent failures.
   - Supports `--dry-run` (default for safe planning/CI) and `--execute`.

## 3. Acceptance & Verification Gates

- `tests/smoke/test_cli_smoke.py`: Verifies `bin/iwq-dispatch --help` and `doctor` execution.
- `tests/unit/test_planner_and_playbooks.py`: Verifies all 6 dispatch profiles (`darkos-cvm`, `bilterm-claude`, `bilterm-agy`, `mad-routed`, `devvm`, `om1-remote`), TOML playbook parsing/structure, slug sanitization, and zero `shell=True` usage.
- `tests/unit/test_registry_and_substrates.py`: Verifies live/mock `dboot-mcp` queries, JSON fallback resolution, unsafe path rejection, `BiltermHttpClient` Bearer header, and consecutive-failure circuit breaker tripping.
- `tests/integration/test_dispatch_with_iwq.py`: Runs live end-to-end dispatch against `../iwq` (`enqueue -> claim -> plan -> render-playbook -> heartbeat -> complete` and failure/retry path).
