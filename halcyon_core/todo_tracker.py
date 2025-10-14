"""
TODO tracking utilities that read/write FDMC-compliant digests.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class TodoItem:
    id: str
    description: str
    status: str
    source: str | None = None
    file: str | None = None
    line: int | None = None
    hardened: bool = False
    updated_at: str = datetime.now(timezone.utc).isoformat()


class TodoTracker:
    def __init__(self, digest_path: Path, markdown_path: Optional[Path] = None) -> None:
        self.digest_path = digest_path
        self.markdown_path = markdown_path

    def load(self) -> List[TodoItem]:
        if not self.digest_path.exists():
            return []
        data = json.loads(self.digest_path.read_text(encoding="utf-8"))
        return [TodoItem(**item) for item in data]

    def save(self, items: List[TodoItem]) -> None:
        self.digest_path.parent.mkdir(parents=True, exist_ok=True)
        data = [item.__dict__ for item in items]
        self.digest_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        if self.markdown_path:
            self.export_markdown(self.markdown_path, items)

    def mark_hardened(self, todo_id: str) -> bool:
        items = self.load()
        updated = False
        for item in items:
            if item.id == todo_id:
                if item.status != "DONE" or not item.hardened:
                    item.status = "DONE"
                    item.hardened = True
                    item.updated_at = datetime.now(timezone.utc).isoformat()
                    updated = True
        if updated:
            self.save(items)
        return updated

    def sync(self, new_items: List[TodoItem]) -> int:
        """
        Merge sprint card TODOs into the digest, returning the number of updates.
        """

        existing = {item.id: item for item in self.load()}
        updates = 0
        for new_item in new_items:
            if new_item.id in existing:
                old = existing[new_item.id]
                if (
                    old.description != new_item.description
                    or old.status != new_item.status
                    or old.source != new_item.source
                ):
                    existing[new_item.id] = TodoItem(
                        id=new_item.id,
                        description=new_item.description,
                        status=new_item.status,
                        source=new_item.source,
                        file=new_item.file,
                        line=new_item.line,
                        hardened=old.hardened,
                        updated_at=datetime.now(timezone.utc).isoformat(),
                    )
                    updates += 1
            else:
                existing[new_item.id] = TodoItem(
                    id=new_item.id,
                    description=new_item.description,
                    status=new_item.status,
                    source=new_item.source,
                    file=new_item.file,
                    line=new_item.line,
                    hardened=False,
                    updated_at=datetime.now(timezone.utc).isoformat(),
                )
                updates += 1
        self.save(list(existing.values()))
        return updates

    def export_markdown(self, markdown_path: Path, items: Optional[List[TodoItem]] = None) -> None:
        """
        Render the digest as Markdown grouped by status for FDMC audit trails.
        """

        records = items or self.load()
        status_groups: Dict[str, List[TodoItem]] = {"PENDING": [], "IN_PROGRESS": [], "DONE": []}
        for item in records:
            key = item.status.upper()
            if key not in status_groups:
                status_groups[key] = []
            status_groups[key].append(item)

        lines = [
            "# TODO Digest",
            "",
            "This ledger tracks injected TODOs and their lifecycle status.",
            "",
            "- _Pending_: Not yet executed.",
            "- _In Progress_: Assigned to an agent.",
            "- _Done_: Completed and verified.",
            "",
        ]

        for status in ("PENDING", "IN_PROGRESS", "DONE"):
            group = status_groups.get(status) or []
            heading = status.replace("_", " ").title()
            lines.append(f"## {heading}")
            lines.append("")
            if not group:
                lines.append("_None_")
                lines.append("")
                continue
            for item in sorted(group, key=lambda value: value.id):
                details = f"- **{item.id}** — {item.description}"
                if item.source:
                    details += f" _(source: {item.source})_"
                lines.append(details)
            lines.append("")

        markdown_path.write_text("\n".join(lines), encoding="utf-8")
