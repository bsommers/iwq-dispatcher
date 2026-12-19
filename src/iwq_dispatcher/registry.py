"""Registry-first tool discovery via dboot-mcp HTTP, local JSON catalogs, and PATH."""

from __future__ import annotations

import json
import os
import re
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from .http_util import urlopen_loopback_safe
from .models import RegistryError, ToolCoordinate

DEFAULT_DBOOT_MCP_URL = "http://127.0.0.1:8795/mcp"
DEFAULT_TOOLS: tuple[str, ...] = (
    "bilterm",
    "cvm",
    "darkos",
    "mad",
    "mads",
    "prov-vm",
    "win-devvm",
    "lin-devvm",
    "buildwatch",
    "gantt-swarm-tracker",
    "aibterm",
    "coordinator",
)
_UNSAFE_PATH_RE = re.compile(r"[;&|`$><\n\r]")

_BINARY_ALIASES: dict[str, tuple[str, ...]] = {
    "prov-vms": ("prov-vm",),
    "prov-vm": ("prov-vm",),
    "gantt-swarm-tracker": ("gantt-tracker", "gantt-track"),
    "win-devvm": ("prov-vm",),
    "lin-devvm": ("prov-vm",),
}


def validate_safe_path(value: str) -> str:
    """Reject paths containing shell metacharacters."""
    if _UNSAFE_PATH_RE.search(value):
        raise RegistryError(f"unsafe characters in tool path: {value!r}")
    return value


class ToolRegistryClient:
    """Resolves local/remote tool coordinates via dboot-mcp with local JSON and PATH fallbacks."""

    def __init__(
        self,
        *,
        dboot_mcp_url: str = DEFAULT_DBOOT_MCP_URL,
        dboot_catalog_path: Path | None = None,
        swe_registry_path: Path | None = None,
        timeout: float = 2.0,
    ) -> None:
        self.dboot_mcp_url = dboot_mcp_url
        self.dboot_catalog_path = dboot_catalog_path or (
            Path.home() / ".local" / "share" / "dboot" / "catalog.json"
        )
        self.swe_registry_path = swe_registry_path or (
            Path.home() / ".local" / "share" / "swe-skills" / "tool-registry.json"
        )
        self.timeout = timeout

    def ping_dboot_mcp(self) -> bool:
        """Return True if dboot-mcp responds to tools/list within timeout."""
        payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}).encode("utf-8")
        req = urllib.request.Request(self.dboot_mcp_url, data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urlopen_loopback_safe(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return "result" in data
        except urllib.error.HTTPError as err:
            err.close()
            return False
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            return False

    def _query_dboot_mcp(self, name: str) -> dict[str, Any] | None:
        payload = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "catalog_search", "arguments": {"query": name, "top": 5}},
        }).encode("utf-8")
        req = urllib.request.Request(self.dboot_mcp_url, data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urlopen_loopback_safe(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            err.close()
            return None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            return None
        matches = data.get("result", {}).get("structuredContent", {}).get("matches", [])
        for m in matches:
            if str(m.get("name", "")).lower() == name.lower():
                return dict(m)
        return None

    def _load_json_records(self, path: Path) -> dict[str, dict[str, Any]]:
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        records = data.get("repos") or data.get("tools") or []
        out: dict[str, dict[str, Any]] = {}
        for rec in records:
            if isinstance(rec, dict) and rec.get("name"):
                out[str(rec["name"]).lower()] = rec
        return out

    def _resolve_executable(self, name: str, local_path: str) -> str:
        candidates = (name, *_BINARY_ALIASES.get(name, ()))
        for bin_name in candidates:
            found = shutil.which(bin_name)
            if found:
                return validate_safe_path(found)
        if local_path:
            expanded = Path(os.path.expanduser(local_path))
            for bin_name in candidates:
                for sub in (expanded / "bin" / bin_name, expanded / bin_name):
                    if sub.is_file() and os.access(sub, os.X_OK):
                        return validate_safe_path(str(sub))
        return ""

    def resolve_tool(self, name: str) -> ToolCoordinate:
        """Resolve one tool coordinate across dboot-mcp, local catalogs, and PATH."""
        lookup_name = "prov-vms" if name == "prov-vm" else name
        rec = self._query_dboot_mcp(lookup_name)
        source = "dboot-mcp" if rec is not None else "local-catalog"

        if rec is None:
            dboot_map = self._load_json_records(self.dboot_catalog_path)
            swe_map = self._load_json_records(self.swe_registry_path)
            rec = dboot_map.get(lookup_name.lower()) or swe_map.get(lookup_name.lower())
            if rec is None:
                source = "path"
                rec = {}

        raw_path = str(rec.get("local_path") or rec.get("path") or "").strip()
        if not raw_path and rec.get("local_relpath"):
            raw_path = f"~/src/{rec['local_relpath']}"
        if raw_path:
            validate_safe_path(raw_path)

        exe = self._resolve_executable(name, raw_path)
        local_exists = bool(raw_path and Path(os.path.expanduser(raw_path)).exists())
        available = bool(exe or rec.get("local_present") or rec.get("available") or local_exists)

        return ToolCoordinate(
            name=name,
            available=available,
            executable=exe,
            local_path=raw_path,
            remote=str(rec.get("remote") or ""),
            capabilities=list(rec.get("capabilities") or []),
            source=source,
        )

    def resolve_all(self, names: Sequence[str] = DEFAULT_TOOLS) -> dict[str, ToolCoordinate]:
        """Resolve a batch of tools keyed by name."""
        return {n: self.resolve_tool(n) for n in names}
