"""Unified client for Part 1 (iwq) via loopback HTTP or local CLI/DB."""

from __future__ import annotations

import json
import subprocess
import urllib.error
import urllib.request
from typing import Any, Protocol, Sequence

from .http_util import urlopen_loopback_safe
from .models import DispatcherError


class IwqClient(Protocol):
    """Queue client interface consumed by DispatcherEngine."""

    def health(self) -> dict[str, Any]: ...

    def get_idea(self, idea_id: str) -> dict[str, Any]: ...

    def claim(
        self,
        *,
        worker_id: str,
        ttl_sec: int = 300,
        profiles: Sequence[str] | None = None,
    ) -> dict[str, Any]: ...

    def heartbeat(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        ttl_sec: int = 300,
        status: str | None = None,
    ) -> dict[str, Any]: ...

    def complete(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        result_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]: ...

    def fail(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        error_detail: str,
        retryable: bool = True,
    ) -> dict[str, Any]: ...


class HttpIwqClient:
    """Talks to iwq-httpd over loopback HTTP (default http://127.0.0.1:8796)."""

    def __init__(self, base_url: str = "http://127.0.0.1:8796", timeout: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        if payload is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urlopen_loopback_safe(req, timeout=self.timeout) as resp:
                return dict(json.loads(resp.read().decode("utf-8")))
        except urllib.error.HTTPError as err:
            try:
                raw = err.read().decode("utf-8", errors="replace")
            finally:
                err.close()
            raise DispatcherError(f"iwq HTTP {err.code} on {path}: {raw}") from err
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise DispatcherError(f"iwq HTTP unreachable ({url}): {exc}") from exc

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/health")

    def get_idea(self, idea_id: str) -> dict[str, Any]:
        res = self._request("GET", f"/v1/ideas/{idea_id}")
        return dict(res["idea"])

    def claim(
        self,
        *,
        worker_id: str,
        ttl_sec: int = 300,
        profiles: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"worker_id": worker_id, "ttl_sec": ttl_sec}
        if profiles:
            payload["profiles"] = list(profiles)
        return self._request("POST", "/v1/ideas/claim", payload)

    def heartbeat(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        ttl_sec: int = 300,
        status: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "worker_id": worker_id,
            "lease_epoch": lease_epoch,
            "ttl_sec": ttl_sec,
        }
        if status:
            payload["status"] = status
        return self._request("POST", f"/v1/ideas/{idea_id}/heartbeat", payload)

    def complete(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        result_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/ideas/{idea_id}/complete",
            {
                "worker_id": worker_id,
                "lease_epoch": lease_epoch,
                "result_summary": result_summary or {},
            },
        )

    def fail(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        error_detail: str,
        retryable: bool = True,
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/v1/ideas/{idea_id}/fail",
            {
                "worker_id": worker_id,
                "lease_epoch": lease_epoch,
                "error_detail": error_detail,
                "retryable": retryable,
            },
        )


class CliIwqClient:
    """Talks to local `iwq` CLI binary directly using `--db` and `--json`."""

    def __init__(self, iwq_bin: str = "iwq", db_path: str | None = None) -> None:
        self.iwq_bin = iwq_bin
        self.db_path = db_path

    def _run(self, *args: str) -> dict[str, Any]:
        cmd = [self.iwq_bin, *args]
        if self.db_path:
            cmd.extend(["--db", self.db_path])
        cmd.append("--json")
        res = subprocess.run(cmd, text=True, capture_output=True, check=False)
        if res.returncode != 0:
            raise DispatcherError(f"iwq CLI failed ({' '.join(cmd)}): {res.stderr.strip()}")
        return dict(json.loads(res.stdout))

    def health(self) -> dict[str, Any]:
        return self._run("doctor")

    def get_idea(self, idea_id: str) -> dict[str, Any]:
        return dict(self._run("show", idea_id)["idea"])

    def claim(
        self,
        *,
        worker_id: str,
        ttl_sec: int = 300,
        profiles: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        args = ["claim", "--worker", worker_id, "--ttl", str(ttl_sec)]
        if profiles:
            args.extend(["--profiles", ",".join(profiles)])
        return self._run(*args)

    def heartbeat(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        ttl_sec: int = 300,
        status: str | None = None,
    ) -> dict[str, Any]:
        args = [
            "heartbeat",
            idea_id,
            "--worker",
            worker_id,
            "--epoch",
            str(lease_epoch),
            "--ttl",
            str(ttl_sec),
        ]
        if status:
            args.extend(["--status", status])
        return self._run(*args)

    def complete(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        result_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._run(
            "complete",
            idea_id,
            "--worker",
            worker_id,
            "--epoch",
            str(lease_epoch),
            "--result-json",
            json.dumps(result_summary or {}),
        )

    def fail(
        self,
        *,
        idea_id: str,
        worker_id: str,
        lease_epoch: int,
        error_detail: str,
        retryable: bool = True,
    ) -> dict[str, Any]:
        return self._run(
            "fail",
            idea_id,
            "--worker",
            worker_id,
            "--epoch",
            str(lease_epoch),
            "--error",
            error_detail,
            "--retryable" if retryable else "--no-retry",
        )
