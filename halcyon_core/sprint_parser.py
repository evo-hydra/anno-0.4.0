"""
Parser for sprint card Markdown files to extract TODO entries.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import List

from .todo_tracker import TodoItem

TODO_PATTERN = re.compile(r"^- \[( |x|X)\]\s+(.*)$")


def parse_sprint_cards(cards_dir: Path) -> List[TodoItem]:
    """
    Parse sprint card Markdown files and return TODO items.
    """

    items: List[TodoItem] = []
    if not cards_dir.exists():
        return items

    for card_path in sorted(cards_dir.glob("*.md")):
        card_id = card_path.stem.lower().replace(" ", "_")
        lines = card_path.read_text(encoding="utf-8").splitlines()
        for index, line in enumerate(lines):
            match = TODO_PATTERN.match(line.strip())
            if not match:
                continue
            checked = match.group(1).strip().lower() == "x"
            description = match.group(2).strip()
            todo_id = _build_todo_id(card_id, description)
            status = "DONE" if checked else "PENDING"
            items.append(
                TodoItem(
                    id=todo_id,
                    description=description,
                    status=status,
                    source=str(card_path),
                    file=None,
                    line=index + 1,
                    hardened=False,
                )
            )
    return items


def _build_todo_id(card_id: str, description: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", description.lower()).strip("-")[:40]
    digest = hashlib.sha1(description.encode("utf-8")).hexdigest()[:6]
    return f"{card_id}-{slug}-{digest}"
