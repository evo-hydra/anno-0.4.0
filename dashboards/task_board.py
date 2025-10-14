"""
Task board utilities backed by telemetry/task JSONL logs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List


@dataclass
class TaskSummary:
    task_id: str
    command: str
    status: str
    summary: str | None
    agent: str
    model: str | None


class TaskDashboard:
    def __init__(self, task_log: Path) -> None:
        self.task_log = task_log

    def all(self) -> List[TaskSummary]:
        if not self.task_log.exists():
            return []
        summaries: List[TaskSummary] = []
        with self.task_log.open("r", encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                data = json.loads(line)
                summaries.append(
                    TaskSummary(
                        task_id=data.get("task_id", "unknown"),
                        command=data.get("command", "UNKNOWN"),
                        status=data.get("status", "UNKNOWN"),
                        summary=data.get("summary"),
                        agent=data.get("agent", "unknown"),
                        model=data.get("model"),
                    )
                )
        return summaries

    def by_status(self) -> Dict[str, List[TaskSummary]]:
        result: Dict[str, List[TaskSummary]] = {}
        for item in self.all():
            result.setdefault(item.status, []).append(item)
        return result
