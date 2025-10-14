"""
Telemetry collection for Halcyon Core.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@dataclass
class TaskResultTelemetry:
    project_id: str
    task_id: str
    command: str
    status: str
    runtime_sec: Optional[float]
    token_estimate: Optional[int]
    agent: Optional[str]
    model: Optional[str]
    timestamp: str


class TelemetryRecorder:
    """Persists telemetry events to disk."""

    def __init__(self, log_path: Path) -> None:
        self.log_path = log_path
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._file = None

    def record_task_result(
        self,
        project_id: str,
        result_payload: Dict[str, Any],
    ) -> None:
        metrics = result_payload.get("metrics", {})
        provenance = result_payload.get("provenance", {})
        event = TaskResultTelemetry(
            project_id=project_id,
            task_id=result_payload["task_id"],
            command=result_payload.get("command", ""),
            status=result_payload.get("status", ""),
            runtime_sec=metrics.get("runtime_sec"),
            token_estimate=metrics.get("token_estimate"),
            agent=provenance.get("agent"),
            model=provenance.get("model"),
            timestamp=_now_iso(),
        )
        self._append_event(asdict(event))

    def _append_event(self, data: Dict[str, Any]) -> None:
        line = json.dumps(data)
        with self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
