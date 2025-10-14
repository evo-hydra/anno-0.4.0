"""
Telemetry aggregation utilities for PM dashboards.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List


@dataclass
class TaskEvent:
    timestamp: datetime
    project_id: str
    task_id: str
    command: str
    status: str
    agent: str
    model: str | None
    summary: str | None


class TelemetryDashboard:
    """
    Reads telemetry log artifacts and provides aggregates for PM dashboards.
    """

    def __init__(self, telemetry_log: Path, task_log: Path) -> None:
        self.telemetry_log = telemetry_log
        self.task_log = task_log

    def iter_task_events(self) -> Iterable[TaskEvent]:
        if self.task_log.exists():
            with self.task_log.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    data = json.loads(line)
                    yield TaskEvent(
                        timestamp=datetime.fromisoformat(data["timestamp"]),
                        project_id=data["project_id"],
                        task_id=data["task_id"],
                        command=data["command"],
                        status=data["status"],
                        agent=data.get("agent", "unknown"),
                        model=data.get("model"),
                        summary=data.get("summary"),
                    )

    def summary(self) -> Dict[str, Dict[str, int]]:
        """
        Produce aggregated counts by status and command.
        """
        by_status: Dict[str, int] = {}
        by_command: Dict[str, int] = {}
        for event in self.iter_task_events():
            by_status[event.status] = by_status.get(event.status, 0) + 1
            by_command[event.command] = by_command.get(event.command, 0) + 1
        return {"status": by_status, "command": by_command}

    def latest(self, limit: int = 10) -> List[TaskEvent]:
        events = list(self.iter_task_events())
        events.sort(key=lambda e: e.timestamp, reverse=True)
        return events[:limit]
