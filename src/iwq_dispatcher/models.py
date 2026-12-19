"""Data models, slug sanitizer, and error types for iwq-dispatcher."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


_NON_SLUG_RE = re.compile(r"[^a-z0-9]+")


class DispatcherError(Exception):
    """Base exception for dispatcher operations."""


class RegistryError(DispatcherError):
    """Raised on unsafe or invalid tool coordinates."""


def sanitize_slug(raw: str, fallback: str = "idea-work") -> str:
    """Normalize arbitrary title/id into a safe workspace slug matching ^[a-z0-9][a-z0-9-]{0,62}$."""
    lowered = _NON_SLUG_RE.sub("-", raw.strip().lower()).strip("-")
    if not lowered:
        lowered = fallback
    if not lowered[0].isalnum():
        lowered = f"p-{lowered}"
    return lowered[:63].rstrip("-") or fallback


@dataclass(slots=True)
class ToolCoordinate:
    """Resolved coordinate and availability for a local or remote ecosystem tool."""

    name: str
    available: bool
    executable: str = ""
    local_path: str = ""
    remote: str = ""
    capabilities: list[str] = field(default_factory=list)
    source: str = "unknown"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "available": self.available,
            "executable": self.executable,
            "local_path": self.local_path,
            "remote": self.remote,
            "capabilities": list(self.capabilities),
            "source": self.source,
        }


@dataclass(slots=True)
class DispatchPlan:
    """Deterministic execution plan produced for a leased IdeaItem."""

    idea_id: str
    worker_id: str
    lease_epoch: int
    profile: str
    substrate: str
    workspace_slug: str
    workspace_dir: str
    spec_file: str
    command_argv: list[str]
    bilterm_playbook_toml: str
    resolved_tools: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "idea_id": self.idea_id,
            "worker_id": self.worker_id,
            "lease_epoch": self.lease_epoch,
            "profile": self.profile,
            "substrate": self.substrate,
            "workspace_slug": self.workspace_slug,
            "workspace_dir": self.workspace_dir,
            "spec_file": self.spec_file,
            "command_argv": list(self.command_argv),
            "bilterm_playbook_toml": self.bilterm_playbook_toml,
            "resolved_tools": dict(self.resolved_tools),
        }


@dataclass(slots=True)
class ExecutionResult:
    """Outcome from running or dry-running a DispatchPlan."""

    ok: bool
    dry_run: bool
    exit_code: int
    summary: dict[str, Any]
    error_detail: str = ""
