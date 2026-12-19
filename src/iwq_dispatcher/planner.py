"""Dispatch planner selecting substrates from idea metadata and live tool registry."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .models import DispatchPlan, ToolCoordinate, sanitize_slug
from .registry import ToolRegistryClient
from .substrates import (
    build_cvm_argv,
    build_darkos_argv,
    build_devvm_argv,
    build_mad_argv,
    build_om1_argv,
    render_bilterm_playbook,
)
from .substrates.devvm import select_vm_profile


def default_projects_root() -> Path:
    """Return base root for newly built projects."""
    env = os.environ.get("IWQ_PROJECTS_ROOT", "").strip()
    if env:
        return Path(os.path.expanduser(env))
    return Path.home() / "darkos-projects"


class DispatchPlanner:
    """Synthesizes a DispatchPlan and bilterm playbook for an IdeaItem."""

    def __init__(
        self,
        *,
        registry: ToolRegistryClient | None = None,
        projects_root: Path | None = None,
    ) -> None:
        self.registry = registry or ToolRegistryClient()
        self.projects_root = projects_root or default_projects_root()

    def choose_profile(
        self,
        idea: dict[str, Any],
        tools: dict[str, ToolCoordinate],
        override_profile: str | None = None,
    ) -> str:
        """Select concrete dispatch profile honoring override, idea hint, tags, and registry."""
        requested = (override_profile or idea.get("target_profile") or "auto").strip()
        if requested != "auto":
            return requested

        caps = {str(c).lower() for c in idea.get("capabilities_required") or []}
        tags = {str(t).lower() for t in idea.get("tags") or []}
        combined = caps | tags

        if "om1" in combined or "remote-linux" in combined:
            return "om1-remote"
        if combined & {"windows", "win11", "msvc", "freebsd", "bsd", "fedora", "godot", "devvm"}:
            if tools.get("prov-vm") and tools["prov-vm"].available:
                return "devvm"
        if tools.get("darkos") and tools["darkos"].available and tools.get("cvm") and tools["cvm"].available:
            return "darkos-cvm"
        if tools.get("mad") and tools["mad"].available:
            return "mad-routed"
        if tools.get("cvm") and tools["cvm"].available:
            return "bilterm-claude"
        return "darkos-cvm"

    def build_plan(
        self,
        idea: dict[str, Any],
        *,
        worker_id: str,
        lease_epoch: int,
        override_profile: str | None = None,
        spec_dir: Path | None = None,
    ) -> DispatchPlan:
        """Build a deterministic DispatchPlan without mutating remote state."""
        idea_id = str(idea["idea_id"])
        title = str(idea.get("title") or idea_id)
        tags = [str(t) for t in idea.get("tags") or []]
        slug = sanitize_slug(title, fallback=sanitize_slug(idea_id))

        repo_target = str(idea.get("repo_target") or "").strip()
        workspace_dir = (
            os.path.expanduser(repo_target)
            if repo_target
            else str(self.projects_root / slug)
        )
        run_spec_dir = spec_dir or (self.projects_root / ".iwq-specs")
        spec_file = str(run_spec_dir / f"{idea_id}.md")

        tools = self.registry.resolve_all()
        profile = self.choose_profile(idea, tools, override_profile=override_profile)

        if profile == "darkos-cvm":
            substrate = "darkos"
            argv = build_darkos_argv(
                executable=tools["darkos"].executable or "darkos",
                spec_file=spec_file,
                workspace_dir=workspace_dir,
                workspace_slug=slug,
                executor="cvm" if tools["cvm"].available else "subprocess",
                llm_cli="claude",
            )
        elif profile in ("bilterm-claude", "bilterm-agy"):
            substrate = "cvm" if tools["cvm"].available else "bilterm"
            agent = "agy" if profile == "bilterm-agy" else "claude"
            argv = build_cvm_argv(
                executable=tools["cvm"].executable or "cvm",
                agent=agent,
                workspace_dir=workspace_dir,
                out_dir=str(Path(workspace_dir) / "output"),
                task_prompt=f"Implement specification in {spec_file} with full local verification.",
            )
        elif profile == "mad-routed":
            substrate = "mad"
            argv = build_mad_argv(
                executable=tools["mad"].executable or "mad",
                spec_file=spec_file,
                workspace_dir=workspace_dir,
            )
        elif profile == "devvm":
            substrate = "prov-vm"
            vm_profile = select_vm_profile(tags)
            argv = build_devvm_argv(
                executable=tools["prov-vm"].executable or "prov-vm",
                vm_profile=vm_profile,
                remote_cmd=f"darkos make --name {slug} --yes",
            )
        elif profile == "om1-remote":
            substrate = "om1-ssh"
            argv = build_om1_argv(
                workspace_slug=slug,
                spec_file=spec_file,
                buildwatch_exe=tools["buildwatch"].executable,
            )
        else:
            substrate = "darkos"
            argv = build_darkos_argv(
                executable=tools["darkos"].executable or "darkos",
                spec_file=spec_file,
                workspace_dir=workspace_dir,
                workspace_slug=slug,
            )

        playbook = render_bilterm_playbook(
            idea_id=idea_id,
            worker_id=worker_id,
            workspace_slug=slug,
            command_argv=argv,
        )
        resolved = {
            name: (coord.executable or coord.local_path or coord.remote)
            for name, coord in tools.items()
            if coord.available
        }
        return DispatchPlan(
            idea_id=idea_id,
            worker_id=worker_id,
            lease_epoch=max(1, int(lease_epoch)),
            profile=profile,
            substrate=substrate,
            workspace_slug=slug,
            workspace_dir=workspace_dir,
            spec_file=spec_file,
            command_argv=argv,
            bilterm_playbook_toml=playbook,
            resolved_tools=resolved,
        )
