import asyncio
import json
from pathlib import Path

import pytest

from halcyon_adapter.adapter import HalcyonAdapter, _infer_comment_prefix


class FakeWriter:
    def __init__(self) -> None:
        self.messages = []

    def write(self, data: bytes) -> None:
        self.messages.append(data)

    async def drain(self) -> None:
        return

    def close(self) -> None:  # pragma: no cover - interface compatibility
        return

    async def wait_closed(self) -> None:  # pragma: no cover
        return

    def decoded_messages(self):
        for entry in self.messages:
            length_str, json_bytes = entry.split(b"\n", 1)
            assert int(length_str) == len(json_bytes)
            yield json.loads(json_bytes.decode("utf-8"))


class StubProcess:
    def __init__(self, returncode=0, stdout=b"", stderr=b"") -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self.input = None

    async def communicate(self, input=None):
        self.input = input
        await asyncio.sleep(0)
        return self._stdout, self._stderr


@pytest.mark.asyncio
async def test_todo_inject_inserts_comment(tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")
    target_file = tmp_path / "module.py"
    target_file.write_text("def foo():\n    pass\n", encoding="utf-8")

    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "test-session"

    payload = {
        "task_id": "task-123",
        "command": "TODO_INJECT",
        "parameters": {
            "todo": "ensure foo handles errors",
            "file": "module.py",
            "line": 2,
        },
    }
    writer = FakeWriter()
    await adapter._execute_todo_inject(payload, writer)

    updated = target_file.read_text(encoding="utf-8")
    assert "# TODO: ensure foo handles errors" in updated

    messages = list(writer.decoded_messages())
    assert messages
    response = messages[-1]
    assert response["payload"]["status"] == "SUCCESS"
    assert response["payload"]["outputs"]["files_changed"][0]["path"] == "module.py"

    system_log = (tmp_path / "system_log.md").read_text(encoding="utf-8")
    assert "TODO_INJECT" in system_log
    assert "Inserted TODO into module.py" in system_log


@pytest.mark.asyncio
async def test_todo_inject_rejects_escape(tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")

    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "test-session"

    payload = {
        "task_id": "task-escape",
        "command": "TODO_INJECT",
        "parameters": {
            "todo": "malicious",
            "file": "../outside.py",
        },
    }
    writer = FakeWriter()
    await adapter._execute_todo_inject(payload, writer)

    response = list(writer.decoded_messages())[-1]
    assert response["payload"]["status"] == "FAILED"
    assert "escapes project root" in response["payload"]["summary"]


def test_infer_comment_prefix():
    assert _infer_comment_prefix(Path("file.py")) == "#"
    assert _infer_comment_prefix(Path("script.js")) == "//"
    assert _infer_comment_prefix(Path("unknown.ext")) == "#"


@pytest.mark.asyncio
async def test_run_tests_success(monkeypatch, tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")
    venv_python = tmp_path / ".venv" / "bin" / "python"
    venv_python.parent.mkdir(parents=True, exist_ok=True)
    venv_python.write_text("#!/usr/bin/env python3\n", encoding="utf-8")

    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "session"
    fake_process = StubProcess(returncode=0, stdout=b"ok", stderr=b"")

    async def fake_create_subprocess_exec(*cmd, **kwargs):
        fake_create_subprocess_exec.last_call = (cmd, kwargs)
        return fake_process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    payload = {
        "task_id": "run-1",
        "command": "RUN_TESTS",
        "parameters": {"env": {"HALCYON_MODE": "test"}},
    }
    writer = FakeWriter()
    await adapter._execute_run_tests(payload, writer)

    response = list(writer.decoded_messages())[-1]
    assert response["payload"]["status"] == "SUCCESS"
    assert "stdout" in response["payload"]["outputs"]
    cmd, kwargs = fake_create_subprocess_exec.last_call
    assert "HALCYON_MODE" in kwargs["env"]


@pytest.mark.asyncio
async def test_run_tests_dry_run(monkeypatch, tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")
    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "session"

    payload = {
        "task_id": "dry-1",
        "command": "RUN_TESTS",
        "parameters": {"dry_run": True},
    }
    writer = FakeWriter()
    await adapter._execute_run_tests(payload, writer)

    response = list(writer.decoded_messages())[-1]
    assert response["payload"]["status"] == "SKIPPED"
    assert response["payload"]["outputs"]["dry_run"] is True


@pytest.mark.asyncio
async def test_apply_patch_success(monkeypatch, tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")
    target_file = tmp_path / "module.py"
    target_file.write_text("print('hi')\n", encoding="utf-8")

    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "session"
    fake_process = StubProcess(returncode=0, stdout=b"patching file module.py\n")

    async def fake_create_subprocess_exec(*cmd, **kwargs):
        fake_create_subprocess_exec.last_call = (cmd, kwargs)
        return fake_process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    patch_text = """--- a/module.py\n+++ b/module.py\n@@\n-print('hi')\n+print('hello')\n"""
    payload = {
        "task_id": "patch-1",
        "command": "APPLY_PATCH",
        "parameters": {"patch": patch_text},
    }
    writer = FakeWriter()
    await adapter._execute_apply_patch(payload, writer)

    response = list(writer.decoded_messages())[-1]
    assert response["payload"]["status"] == "SUCCESS"
    assert "stdout" in response["payload"]["outputs"]
    assert fake_process.input == patch_text.encode("utf-8")


@pytest.mark.asyncio
async def test_apply_patch_forbidden_pattern(tmp_path: Path):
    config_path = tmp_path / ".halcyon_config.yaml"
    config_path.write_text("project:\n  id: test\n", encoding="utf-8")
    adapter = HalcyonAdapter(project_root=tmp_path, core_transport={"mode": "unix"})
    adapter._session_token = "session"

    payload = {
        "task_id": "patch-evil",
        "command": "APPLY_PATCH",
        "parameters": {"patch": "print('safe')\n+eval('bad')"},
    }
    writer = FakeWriter()
    await adapter._execute_apply_patch(payload, writer)

    response = list(writer.decoded_messages())[-1]
    assert response["payload"]["status"] == "FAILED"
    assert "forbidden pattern" in response["payload"]["summary"].lower()
