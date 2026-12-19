"""DarkOS spec-to-ship argv builder."""

from __future__ import annotations

from ..models import sanitize_slug


def build_darkos_argv(
    *,
    executable: str,
    spec_file: str,
    workspace_dir: str,
    workspace_slug: str,
    executor: str = "cvm",
    llm_cli: str = "claude",
) -> list[str]:
    """Construct safe argv for `darkos make` without shell interpolation."""
    slug = sanitize_slug(workspace_slug)
    exe = executable or "darkos"
    return [
        exe,
        "make",
        "--from",
        spec_file,
        "--into",
        workspace_dir,
        "--name",
        slug,
        "--executor",
        executor,
        "--llm-cli",
        llm_cli,
        "--yes",
    ]
