"""Best-effort .tracker/ event emitter compatible with gantt-swarm-tracker."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def emit_tracker_event(
    *,
    root_dir: Path,
    worker_id: str,
    idea_id: str,
    phase: str,
    message: str,
) -> None:
    """Append a structured JSONL event into `<root_dir>/.tracker/events.jsonl` safely."""
    try:
        tracker_dir = root_dir / ".tracker"
        tracker_dir.mkdir(parents=True, exist_ok=True)
        entry: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "agent": worker_id,
            "idea_id": idea_id,
            "phase": phase,
            "message": message,
        }
        with (tracker_dir / "events.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError:
        # Telemetry must never fail a worker run.
        return
