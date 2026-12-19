"""CVM (Code Virtual Machine) sandbox argv builder."""

from __future__ import annotations


def build_cvm_argv(
    *,
    executable: str,
    agent: str,
    workspace_dir: str,
    out_dir: str,
    task_prompt: str,
    backend: str = "docker",
    network: str = "restricted",
) -> list[str]:
    """Construct safe argv for `cvm` sandboxed agent execution."""
    exe = executable or "cvm"
    return [
        exe,
        "--backend",
        backend,
        "--agent",
        agent,
        "--dir",
        workspace_dir,
        "--network",
        network,
        "-o",
        out_dir,
        task_prompt,
    ]
