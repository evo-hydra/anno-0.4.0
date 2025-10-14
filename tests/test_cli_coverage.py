import json
import subprocess
from pathlib import Path

from halcyon_cli import coverage_check


class DummyProcess:
    def __init__(self, returncode=0, stdout="", stderr="") -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_coverage_check_marks_coverage_todos(monkeypatch, tmp_path: Path):
    project_dir = tmp_path
    (project_dir / "rules").mkdir()
    (project_dir / "rules" / "halcyon_rules.json").write_text(
        json.dumps({"minimum_test_coverage": 0.85}),
        encoding="utf-8",
    )
    todo_digest = project_dir / "todo_digest.json"
    todo_digest.write_text(
        json.dumps(
            [
                {
                    "id": "todo-coverage",
                    "description": "improve coverage across modules",
                    "status": "PENDING",
                    "source": "sprint_cards/card.md",
                    "file": None,
                    "line": 3,
                    "hardened": False,
                    "updated_at": "2025-10-14T00:00:00+00:00",
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.chdir(project_dir)

    def fake_run(cmd, cwd, capture_output, text):
        return DummyProcess(
            returncode=0,
            stdout="TOTAL 2 0 100%",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("halcyon_cli._find_project_python", lambda: Path("python"))

    coverage_check(todo_id=["todo-coverage"], verbose=False)

    data = json.loads(todo_digest.read_text(encoding="utf-8"))
    assert data[0]["status"] == "DONE"
    assert data[0]["hardened"] is True
    system_log = (project_dir / "system_log.md").read_text(encoding="utf-8")
    assert "todo-coverage" in system_log


def test_coverage_check_keyword(monkeypatch, tmp_path: Path):
    project_dir = tmp_path
    (project_dir / "rules").mkdir()
    (project_dir / "rules" / "halcyon_rules.json").write_text(
        json.dumps({"minimum_test_coverage": 0.85}),
        encoding="utf-8",
    )
    todo_digest = project_dir / "todo_digest.json"
    todo_digest.write_text(
        json.dumps(
            [
                {
                    "id": "todo-keyword",
                    "description": "improve coverage metrics",
                    "status": "PENDING",
                    "source": "sprint_cards/card.md",
                    "file": None,
                    "line": 3,
                    "hardened": False,
                    "updated_at": "2025-10-14T00:00:00+00:00",
                }
            ],
            indent=2,
        ),
        encoding="utf-8",
    )

    monkeypatch.chdir(project_dir)

    def fake_run(cmd, cwd, capture_output, text):
        return DummyProcess(
            returncode=0,
            stdout="TOTAL 2 0 100%",
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr("halcyon_cli._find_project_python", lambda: Path("python"))
    coverage_check()

    data = json.loads(todo_digest.read_text(encoding="utf-8"))
    assert data[0]["hardened"] is True
    system_log = (project_dir / "system_log.md").read_text(encoding="utf-8")
    assert "todo-keyword" in system_log
