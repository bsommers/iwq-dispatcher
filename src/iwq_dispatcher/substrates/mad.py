"""MAD + MADS subscription-routing argv builder."""

from __future__ import annotations


def build_mad_argv(
    *,
    executable: str,
    spec_file: str,
    workspace_dir: str,
) -> list[str]:
    """Construct safe argv for `mad` subscription routing backed by `.mads/`."""
    exe = executable or "mad"
    return [
        exe,
        "run",
        "--file",
        spec_file,
        "--dir",
        workspace_dir,
    ]
