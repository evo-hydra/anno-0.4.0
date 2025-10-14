import json
from pathlib import Path

from halcyon_core.capsules import CapsuleManager
from halcyon_core.telemetry import TelemetryRecorder
from halcyon_cli import _extract_coverage_percent


def test_capsule_manager_creates_manifest(tmp_path: Path):
    manager = CapsuleManager(tmp_path)
    capsule = manager.create_capsule(
        project_id="demo",
        summary="Test capsule",
        source_paths=["file.py"],
        tags=["unit"],
    )
    assert capsule.project_id == "demo"
    manifest = tmp_path / "demo" / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    assert data[0]["capsule_id"] == capsule.capsule_id
    capsules = manager.list_capsules("demo")
    assert capsules[0].summary == "Test capsule"


def test_telemetry_recorder_appends(tmp_path: Path):
    log_path = tmp_path / "telemetry.log"
    recorder = TelemetryRecorder(log_path)
    recorder.record_task_result(
        "demo",
        {
            "task_id": "task-1",
            "command": "TODO_INJECT",
            "status": "SUCCESS",
            "metrics": {"runtime_sec": 0.5, "token_estimate": 42},
            "provenance": {"agent": "adapter-demo", "model": "n/a"},
        },
    )
    lines = log_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["project_id"] == "demo"
    assert event["agent"] == "adapter-demo"
    assert event["command"] == "TODO_INJECT"


def test_extract_coverage_percent():
    sample = """
    ---------- coverage: platform linux, python 3.12.3-final-0 -----------
    Name      Stmts   Miss  Cover
    -----------------------------
    a.py          2      0   100%
    TOTAL         2      0   100%
    """
    assert _extract_coverage_percent(sample) == 100.0
    assert _extract_coverage_percent("no coverage here") is None
