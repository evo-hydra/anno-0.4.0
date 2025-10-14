import json
from pathlib import Path

from halcyon_cli import seed_telemetry, reset_telemetry, _prepare_settings


def test_seed_and_reset_telemetry(monkeypatch, tmp_path: Path):
    settings = _prepare_settings()
    monkeypatch.setattr("halcyon_cli._prepare_settings", lambda: settings)
    log_dir = settings.paths.logs_dir
    log_dir.mkdir(parents=True, exist_ok=True)

    seed_telemetry(count=1, project_id=["demo"], commands=["TODO_INJECT"])
    telemetry_log = log_dir / "telemetry.log"
    task_log = log_dir / "task_events.jsonl"
    assert telemetry_log.exists()
    assert task_log.exists()
    data = [json.loads(line) for line in telemetry_log.read_text().strip().splitlines()]
    assert len(data) == 1
    assert data[0]["project_id"] == "demo"

    reset_telemetry()
    assert not telemetry_log.exists()
    assert not task_log.exists()
