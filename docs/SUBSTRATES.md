# Execution Substrates Reference

## 1. `darkos-cvm` (`~/darkos` + `~/src/ai/projects/cvm`)

Default profile for prose specs when both `darkos` and `cvm` are available. Invokes:
```text
darkos make --from <spec_file> --into <workspace_dir> --name <slug> --executor cvm --llm-cli claude --yes
```

## 2. `bilterm-claude` / `bilterm-agy` (`~/src/ai/bilterm` + `cvm`)

Spawns isolated `cvm` runs inside observable `bilterm` split panes (`:vsplit`, `:agent enable on`, `:agent name`) with `--agent claude` or `--agent agy`.

## 3. `mad-routed` (`~/src/inter/mad` + `~/src/meso/mads`)

Routes tasks across flat-rate subscriptions (`claude` vs `agy`) using `.active_context/` pruning, `.opengsd_handoff.md` batons, and `mads` SQLite WAL state inside the target repo.

## 4. `devvm` (`~/src/infra/prov-vms`, `win-devvm`, `lin-devvm`, `fedora-vms`, `freebsd-kvm`)

Maps idea tags (`windows`/`msvc`, `freebsd`/`bsd`, `fedora`/`rpm`, `godot`/`game`, default `ubuntu`) to `prov-vm exec <profile> -- <cmd>` for cross-OS compilation and verification.

## 5. `om1-remote` (`om1` Arch/Omarchy Linux Build Host)

Offloads heavy Linux/Docker/KVM builds away from the local workstation to `om1`:
- Uses `buildwatch run --host om1 --name <slug> --spec <spec_file>` when `buildwatch` is resolved on `PATH`.
- Otherwise uses `ssh om1 darkos make --name <slug> --executor cvm --yes` (with host details read from `~/.ssh/config` or `~/.config/buildwatch/hosts.toml`).
