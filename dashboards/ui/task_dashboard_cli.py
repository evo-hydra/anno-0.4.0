"""
Text-mode PM dashboard combining telemetry and task logs.
"""

from __future__ import annotations

import curses
import json
from pathlib import Path
from typing import List

from dashboards.telemetry import TelemetryDashboard
from dashboards.task_board import TaskDashboard, TaskSummary


class TaskDashboardUI:
    def __init__(self, telemetry_log: Path, task_log: Path) -> None:
        self.telemetry_dashboard = TelemetryDashboard(telemetry_log, task_log)
        self.task_board = TaskDashboard(task_log)
        self.statuses: List[str] = []
        self.selected_status = 0

    def run(self) -> None:
        curses.wrapper(self._main)

    def _main(self, stdscr) -> None:
        curses.curs_set(0)
        stdscr.nodelay(True)
        stdscr.timeout(2000)
        while True:
            stdscr.clear()
            self._render(stdscr)
            key = stdscr.getch()
            if key == ord("q"):
                break
            elif key in (curses.KEY_DOWN, ord("j")):
                self.selected_status = min(self.selected_status + 1, max(0, len(self.statuses) - 1))
            elif key in (curses.KEY_UP, ord("k")):
                self.selected_status = max(self.selected_status - 1, 0)
        stdscr.refresh()

    def _render(self, stdscr) -> None:
        height, width = stdscr.getmaxyx()
        summary = self.telemetry_dashboard.summary()
        statuses = sorted(summary["status"].keys())
        self.statuses = statuses or ["NO DATA"]
        stdscr.addstr(0, 0, "Halcyon PM Dashboard (press q to quit)")
        stdscr.addstr(1, 0, "Status Summary:")
        for idx, status in enumerate(self.statuses):
            prefix = ">" if idx == self.selected_status else " "
            count = summary["status"].get(status, 0)
            stdscr.addstr(2 + idx, 0, f"{prefix} {status}: {count}")

        stdscr.addstr(2 + len(self.statuses) + 1, 0, "Recent Events:")
        for idx, event in enumerate(self.telemetry_dashboard.latest(limit=5)):
            row = 4 + len(self.statuses) + idx
            line = f"{event.timestamp} {event.project_id} {event.command} {event.status}"
            stdscr.addstr(row, 0, line[: width - 1])

        selected_status = self.statuses[self.selected_status]
        stdscr.addstr(10 + len(self.statuses), 0, f"Tasks in status {selected_status}:")
        tasks = self.task_board.by_status().get(selected_status, [])
        for idx, task in enumerate(tasks[: height - (12 + len(self.statuses))]):
            row = 12 + len(self.statuses) + idx
            summary = task.summary or ""
            stdscr.addstr(row, 0, f"{task.task_id} [{task.command}] {summary}"[: width - 1])


def launch_dashboard() -> None:
    settings_dir = Path.home() / ".halcyon" / "storage" / "logs"
    telemetry_log = settings_dir / "telemetry.log"
    task_log = settings_dir / "task_events.jsonl"
    ui = TaskDashboardUI(telemetry_log, task_log)
    ui.run()
