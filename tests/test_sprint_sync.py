from pathlib import Path

from halcyon_core.sprint_parser import parse_sprint_cards
from halcyon_core.todo_tracker import TodoTracker


def test_parse_sprint_cards(tmp_path: Path):
    cards_dir = tmp_path / "sprint_cards"
    cards_dir.mkdir()
    card = cards_dir / "Sprint001.md"
    card.write_text(
        """
        # Sprint

        ## TODOs
        - [ ] First task
        - [x] Completed task
        """,
        encoding="utf-8",
    )

    items = parse_sprint_cards(cards_dir)
    assert len(items) == 2
    assert {item.status for item in items} == {"PENDING", "DONE"}


def test_todo_tracker_sync(tmp_path: Path):
    digest = tmp_path / "todo_digest.json"
    tracker = TodoTracker(digest)
    cards_dir = tmp_path / "sprint_cards"
    cards_dir.mkdir()
    (cards_dir / "Card.md").write_text(
        """
        ## TODOs
        - [ ] Sync feature
        - [x] Old feature
        """,
        encoding="utf-8",
    )

    new_items = parse_sprint_cards(cards_dir)
    updated = tracker.sync(new_items)
    assert updated == 2
    stored = tracker.load()
    assert len(stored) == 2
    assert sorted(item.status for item in stored) == ["DONE", "PENDING"]

    # Re-run sync should update changed status only
    (cards_dir / "Card.md").write_text(
        """
        ## TODOs
        - [x] Sync feature
        - [x] Old feature
        """,
        encoding="utf-8",
    )
    updated_again = tracker.sync(parse_sprint_cards(cards_dir))
    assert updated_again == 1
    assert all(item.status == "DONE" for item in tracker.load())
