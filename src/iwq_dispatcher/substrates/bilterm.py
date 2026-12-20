"""Bilterm TOML playbook renderer and loopback JSON-RPC HTTP client (127.0.0.1:8088)."""

from __future__ import annotations

import json
import os
import shlex
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from ..http_util import urlopen_loopback_safe
from ..models import DispatcherError


def _toml_escape(value: str) -> str:
    return json.dumps(value)


def render_bilterm_playbook(
    *,
    idea_id: str,
    worker_id: str,
    workspace_slug: str,
    command_argv: Sequence[str],
) -> str:
    """Render a deterministic bilterm TOML playbook for worker execution and observability."""
    cmd_str = shlex.join(command_argv)
    agent_name = f"iwq-{workspace_slug}"[:32]
    lines = [
        f"name = {_toml_escape(f'iwq-{workspace_slug}')}",
        "",
        "[[steps]]",
        'action = "colon"',
        'command = ":vsplit"',
        "",
        "[[steps]]",
        'action = "colon"',
        'command = ":agent enable on"',
        "",
        "[[steps]]",
        'action = "colon"',
        f"command = {_toml_escape(f':agent name 1 {worker_id}')}",
        "",
        "[[steps]]",
        'action = "colon"',
        f"command = {_toml_escape(f':agent name 2 {agent_name}')}",
        "",
        "[[steps]]",
        'action = "colon"',
        'command = ":focus 2"',
        "",
        "[[steps]]",
        'action = "feed_output"',
        "pane_id = 1",
        f"data = {_toml_escape(f'\\u001b]133;C\\u0007[iwq-dispatcher] idea={idea_id} worker={worker_id}\\r\\n\\u001b]133;D;0\\u0007')}",
        "",
        "[[steps]]",
        'action = "exec"',
        "pane_id = 2",
        f"command = {_toml_escape(cmd_str)}",
        "",
    ]
    return "\n".join(lines)


def default_bilterm_token_path() -> Path:
    """Return standard runtime path for the bilterm HTTP daemon Bearer token."""
    env_path = os.environ.get("BILTERM_TOKEN_FILE", "").strip()
    if env_path:
        return Path(os.path.expanduser(env_path))
    xdg = os.environ.get("XDG_RUNTIME_DIR", "").strip()
    if xdg:
        return Path(xdg) / "bilterm" / "bilterm-http.token"
    return Path.home() / ".local" / "share" / "bilterm" / "bilterm-http.token"


class BiltermHttpClient:
    """Authenticated JSON-RPC 2.0 HTTP client for bilterm daemon (default 127.0.0.1:8088)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        token: str | None = None,
        token_path: Path | None = None,
        timeout: float = 3.0,
    ) -> None:
        self.base_url = (base_url or os.environ.get("BILTERM_HTTP_URL") or "http://127.0.0.1:8088").rstrip("/")
        self._explicit_token = token
        self.token_path = token_path or default_bilterm_token_path()
        self.timeout = timeout

    def load_token(self) -> str:
        if self._explicit_token:
            return self._explicit_token
        if self.token_path.is_file():
            return self.token_path.read_text(encoding="utf-8").strip()
        raise DispatcherError(f"bilterm bearer token not found at {self.token_path}")

    def is_available(self) -> bool:
        """Return True iff bearer token loads and workspace.status succeeds without RPC error."""
        try:
            self.load_token()
            resp = self.rpc("workspace.status")
        except (DispatcherError, ValueError, json.JSONDecodeError):
            return False
        return isinstance(resp, dict) and "error" not in resp

    def rpc(self, method: str, params: dict[str, Any] | None = None, req_id: int = 1) -> dict[str, Any]:
        """Call POST /rpc on bilterm daemon with Bearer token."""
        token = self.load_token()
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
        ).encode("utf-8")
        req = urllib.request.Request(f"{self.base_url}/rpc", data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {token}")
        try:
            with urlopen_loopback_safe(req, timeout=self.timeout) as resp:
                return dict(json.loads(resp.read().decode("utf-8")))
        except urllib.error.HTTPError as err:
            try:
                raw = err.read().decode("utf-8", errors="replace")
            finally:
                err.close()
            raise DispatcherError(f"bilterm RPC failed ({method}): HTTP {err.code}: {raw}") from err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise DispatcherError(f"bilterm RPC failed ({method}): {exc}") from exc
