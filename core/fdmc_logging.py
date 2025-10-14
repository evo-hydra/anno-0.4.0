"""
Utilities for writing FDMC-compliant logs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Tuple


def append_log(
    log_path: Path,
    agent_id: str,
    action: str,
    summary: str,
    details: Iterable[Tuple[str, str]],
) -> None:
    """
    Append a structured FDMC log entry to the given file.

    Args:
        log_path: Target Markdown log file.
        agent_id: Identifier for the agent recording the event.
        action: Short name of the command or operation executed.
        summary: Human-readable description of what occurred.
        details: Sequence of (label, value) tuples with supporting metadata.
    """

    timestamp = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S %Z")
    if not log_path.exists():
        log_path.write_text("# System Log\n\n", encoding="utf-8")
    lines = [
        f"### [fdmc][{agent_id}][{timestamp}]",
        f"{action}: {summary}",
    ]
    for label, value in details:
        lines.append(f"  - {label}: {value}")
    lines.append("")  # newline separator
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
