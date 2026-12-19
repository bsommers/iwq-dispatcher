"""VM (`prov-vm` / `*-devvm`) and `om1` remote Linux build-host argv builders."""

from __future__ import annotations

from ..models import sanitize_slug


KNOWN_VM_PROFILES: frozenset[str] = frozenset({
    "ubuntu",
    "fedora-dev",
    "freebsd-dev",
    "game-dev",
    "win11-dev",
})


def select_vm_profile(tags: list[str]) -> str:
    """Choose a prov-vm profile from idea tags."""
    tag_set = {t.lower().strip() for t in tags}
    if "windows" in tag_set or "win11" in tag_set or "msvc" in tag_set:
        return "win11-dev"
    if "freebsd" in tag_set or "bsd" in tag_set:
        return "freebsd-dev"
    if "fedora" in tag_set or "rpm" in tag_set:
        return "fedora-dev"
    if "godot" in tag_set or "game" in tag_set:
        return "game-dev"
    return "ubuntu"


def build_devvm_argv(
    *,
    executable: str,
    vm_profile: str,
    remote_cmd: str,
) -> list[str]:
    """Construct safe argv for `prov-vm exec <profile> -- <cmd>`."""
    exe = executable or "prov-vm"
    profile = vm_profile if vm_profile in KNOWN_VM_PROFILES else "ubuntu"
    return [
        exe,
        "exec",
        profile,
        "--",
        remote_cmd,
    ]


def build_om1_argv(
    *,
    workspace_slug: str,
    spec_file: str,
    host_alias: str = "om1",
    buildwatch_exe: str = "",
) -> list[str]:
    """Construct safe argv for offloading a build onto the `om1` Arch/Omarchy Linux build host."""
    slug = sanitize_slug(workspace_slug)
    if buildwatch_exe:
        return [
            buildwatch_exe,
            "run",
            "--host",
            host_alias,
            "--name",
            slug,
            "--spec",
            spec_file,
        ]
    return [
        "ssh",
        host_alias,
        "darkos",
        "make",
        "--name",
        slug,
        "--executor",
        "cvm",
        "--yes",
    ]
