"""Loopback-safe urllib helpers bypassing HTTP(S)_PROXY for local hosts."""

from __future__ import annotations

import urllib.parse
import urllib.request
from typing import Any

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


def urlopen_loopback_safe(req: urllib.request.Request, timeout: float) -> Any:
    """Open URL bypassing configured proxies when targeting a loopback host."""
    hostname = urllib.parse.urlparse(req.full_url).hostname
    if hostname is not None and hostname.lower() in LOOPBACK_HOSTS:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)
