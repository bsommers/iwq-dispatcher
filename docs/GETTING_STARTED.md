# Getting Started — `iwq-dispatcher`

## Prerequisites

- Python 3.11+ (stdlib only)
- Access to `iwq` (either `iwq-httpd` on `http://127.0.0.1:8796` or local `iwq` CLI + `--iwq-db`)

## Quick Examples

```bash
# 1. Inspect resolved local tools and dboot-mcp connectivity
./bin/iwq-dispatch doctor --iwq-db /tmp/iwq-demo.db --iwq-bin ../iwq/bin/iwq --json

# 2. Preview a DispatchPlan without claiming or executing
./bin/iwq-dispatch plan <idea_id> --iwq-db /tmp/iwq-demo.db --iwq-bin ../iwq/bin/iwq --json

# 3. Render a bilterm TOML playbook
./bin/iwq-dispatch render-playbook --idea-id <idea_id> --iwq-db /tmp/iwq-demo.db --iwq-bin ../iwq/bin/iwq

# 4. Claim and dry-run one queued idea
./bin/iwq-dispatch once --iwq-db /tmp/iwq-demo.db --iwq-bin ../iwq/bin/iwq --worker w1 --dry-run --json
```
