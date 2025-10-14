"""
Adapter pack bridge to the Halcyon Core Service.
"""

from __future__ import annotations

import asyncio
import asyncio.subprocess
import contextlib
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from core.fdmc_logging import append_log

LOGGER = logging.getLogger("halcyon.adapter")


class HalcyonAdapter:
    """Manages the lifecycle of an adapter connection to the core service."""

    def __init__(
        self,
        project_root: Path,
        core_transport: Optional[Dict[str, Any]] = None,
        adapter_id: Optional[str] = None,
    ) -> None:
        self.project_root = project_root
        self.config_path = project_root / ".halcyon_config.yaml"
        self.runtime_dir = project_root / ".halcyon"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir = self.runtime_dir / "logs"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir = self.runtime_dir / "tmp"
        self.tmp_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.runtime_dir / "manifest.json"
        self.system_log_path = self.project_root / "system_log.md"
        self.core_transport = core_transport or {"mode": "unix"}
        self.adapter_id = adapter_id or f"adapter-{project_root.name}"
        self._stop_event = asyncio.Event()
        self._writer: Optional[asyncio.StreamWriter] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._session_token: Optional[str] = None
        self._heartbeat_interval = 30
        self._configure_file_logging()

    def _configure_file_logging(self) -> None:
        """Ensure adapter logs are persisted to .halcyon/logs."""
        log_path = self.logs_dir / "adapter.log"
        if any(isinstance(handler, logging.FileHandler) and handler.baseFilename == str(log_path)
               for handler in LOGGER.handlers):
            return
        handler = logging.FileHandler(log_path, encoding="utf-8")
        formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        handler.setFormatter(formatter)
        LOGGER.addHandler(handler)
        LOGGER.setLevel(logging.INFO)
        LOGGER.propagate = False

    def load_config(self) -> Dict[str, Any]:
        """Load project configuration from YAML."""
        if not self.config_path.exists():
            raise FileNotFoundError(f"Missing .halcyon_config.yaml at {self.config_path}")
        with self.config_path.open("r", encoding="utf-8") as fh:
            return yaml.safe_load(fh) or {}

    async def run(self) -> None:
        """Connect to the core service and maintain session."""
        config = self.load_config()
        transport = self.core_transport

        reader: asyncio.StreamReader
        writer: asyncio.StreamWriter
        if transport["mode"] == "unix":
            socket_path = transport.get("socket_path") or Path.home() / ".halcyon" / "core.sock"
            LOGGER.info("Connecting to Halcyon Core via unix socket %s", socket_path)
            reader, writer = await asyncio.open_unix_connection(path=str(socket_path))
        else:
            host = transport.get("host", "127.0.0.1")
            port = transport.get("port", 8750)
            LOGGER.info("Connecting to Halcyon Core via tcp %s:%s", host, port)
            reader, writer = await asyncio.open_connection(host=host, port=port)

        self._writer = writer

        attach_payload = self._build_attach_payload(config)
        await self._send(writer, {"type": "AttachRequest", "payload": attach_payload})

        response = await self._receive(reader)
        if response.get("type") != "AttachResponse":
            raise RuntimeError(f"Unexpected response: {response}")

        attach_resp = response["payload"]
        self._session_token = attach_resp["session_token"]
        self._heartbeat_interval = attach_resp.get("heartbeat_interval_sec", self._heartbeat_interval)
        self._persist_manifest(attach_payload, attach_resp)
        LOGGER.info(
            "Attached to Halcyon Core. Session token %s. Policy version %s.",
            self._session_token,
            attach_resp.get("policy_version"),
        )

        self._heartbeat_task = asyncio.create_task(self._heartbeat_loop(writer))

        try:
            await self._listen_loop(reader, writer)
        finally:
            await self._cleanup(writer)

    def stop(self) -> None:
        """Signal the adapter to shut down."""
        self._stop_event.set()

    async def _listen_loop(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle messages from the core until stopped."""
        while not self._stop_event.is_set():
            try:
                message = await asyncio.wait_for(self._receive(reader), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            if not message:
                LOGGER.info("Core closed connection.")
                break
            msg_type = message.get("type")
            if msg_type == "TaskRequest":
                await self._handle_task(message["payload"], writer)
            elif msg_type == "Ack":
                LOGGER.debug("Ack received: %s", message["payload"])
            elif msg_type == "Error":
                LOGGER.error("Error from core: %s", message["payload"]["message"])
            else:
                LOGGER.warning("Unrecognized message type: %s", msg_type)

    async def _handle_task(self, payload: Dict[str, Any], writer: asyncio.StreamWriter) -> None:
        """Handle incoming TaskRequest messages."""
        command = (payload.get("command") or "").upper()
        task_id = payload["task_id"]
        LOGGER.info("Received task %s with command %s", task_id, command)
        if command == "TODO_INJECT":
            await self._execute_todo_inject(payload, writer)
        elif command == "RUN_TESTS":
            await self._execute_run_tests(payload, writer)
        elif command == "APPLY_PATCH":
            await self._execute_apply_patch(payload, writer)
        else:
            await self._send_task_result(
                writer=writer,
                task_id=task_id,
                command=command,
                status="SKIPPED",
                summary=f"Task {task_id} skipped (unsupported command {command}).",
                outputs={},
                metrics={"runtime_sec": 0.0, "token_estimate": 0},
            )

    async def _heartbeat_loop(self, writer: asyncio.StreamWriter) -> None:
        """Periodically send heartbeat messages."""
        interval = max(5, self._heartbeat_interval)
        while not self._stop_event.is_set():
            heartbeat = {
                "type": "HealthBeat",
                "payload": {
                    "session_token": self._session_token,
                    "timestamp": _iso_now(),
                    "status": "IDLE",
                    "todo_digest_state": {"open": 0, "completed": 0},
                    "coverage_snapshot": None,
                    "last_commit": self._latest_commit_hash(),
                    "alerts": [],
                },
            }
            await self._send(writer, heartbeat)
            await asyncio.sleep(interval)

    async def _cleanup(self, writer: asyncio.StreamWriter) -> None:
        """Send detach message and ensure heartbeat stopped."""
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._heartbeat_task
        detach = {
            "type": "Detach",
            "payload": {
                "session_token": self._session_token,
                "reason": "ADAPTER_SHUTDOWN",
                "timestamp": _iso_now(),
                "pending_tasks": [],
            },
        }
        try:
            await self._send(writer, detach)
        except Exception:  # pragma: no cover - best effort
            LOGGER.debug("Failed to send detach; connection likely closed.")
        writer.close()
        await writer.wait_closed()
        LOGGER.info("Adapter connection closed.")

    async def _execute_todo_inject(
        self, payload: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> None:
        """Insert a TODO comment into a target file."""
        task_id = payload["task_id"]
        params = payload.get("parameters") or {}
        todo_text = params.get("todo") or params.get("text")
        rel_path = params.get("file") or params.get("path")
        line_number = params.get("line")
        if not todo_text or not rel_path:
            await self._send_task_result(
                writer,
                task_id=task_id,
                command=payload.get("command"),
                status="FAILED",
                summary="TODO_INJECT missing required parameters 'todo' and/or 'file'.",
                outputs={},
                metrics={"runtime_sec": 0.0, "token_estimate": 0},
            )
            return

        project_root = self.project_root.resolve()
        target_path = (project_root / rel_path).resolve()
        if not str(target_path).startswith(str(project_root)):
            await self._send_task_result(
                writer,
                task_id=task_id,
                command=payload.get("command"),
                status="FAILED",
                summary="Target path escapes project root.",
                outputs={},
                metrics={"runtime_sec": 0.0, "token_estimate": 0},
            )
            return

        comment_prefix = _infer_comment_prefix(target_path)
        todo_line = f"{comment_prefix} TODO: {todo_text}".rstrip() + "\n"

        try:
            content = target_path.read_text(encoding="utf-8").splitlines(keepends=True)
        except FileNotFoundError:
            await self._send_task_result(
                writer,
                task_id=task_id,
                command=payload.get("command"),
                status="FAILED",
                summary=f"File '{rel_path}' not found.",
                outputs={},
                metrics={"runtime_sec": 0.0, "token_estimate": 0},
            )
            return

        insert_index = len(content)
        if line_number:
            try:
                line_idx = max(0, int(line_number) - 1)
            except ValueError:
                line_idx = insert_index
            insert_index = min(line_idx, len(content))

        content.insert(insert_index, todo_line)
        target_path.write_text("".join(content), encoding="utf-8")

        outputs = {
            "files_changed": [
                {
                    "path": rel_path,
                    "diff_summary": f"Inserted TODO at line {insert_index + 1}",
                }
            ]
        }
        await self._send_task_result(
            writer,
            task_id=task_id,
            command=payload.get("command"),
            status="SUCCESS",
            summary=f"Inserted TODO into {rel_path}",
            outputs=outputs,
            metrics={"runtime_sec": 0.0, "token_estimate": 0},
        )

    async def _execute_run_tests(
        self, payload: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> None:
        """Run project tests inside the adapter environment."""
        task_id = payload["task_id"]
        params = payload.get("parameters") or {}
        env = params.get("env") or {}
        dry_run = params.get("dry_run", False)

        if dry_run:
            summary = "Dry-run: tests not executed (dry_run=true)."
            await self._send_task_result(
                writer,
                task_id,
                payload.get("command"),
                "SKIPPED",
                summary,
                {"dry_run": True},
                {"runtime_sec": 0.0, "token_estimate": 0},
            )
            return

        venv_python = self.project_root / ".venv" / "bin" / "python"
        python_executable = venv_python if venv_python.exists() else Path("python3")
        pytest_command = [str(python_executable), "-m", "pytest"]

        combined_env = dict(os.environ)
        for key, value in env.items():
            combined_env[str(key)] = str(value)

        process = await asyncio.create_subprocess_exec(
            *pytest_command,
            cwd=str(self.project_root),
            env=combined_env,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        status = "SUCCESS" if process.returncode == 0 else "FAILED"
        summary = "Tests ran successfully." if status == "SUCCESS" else "Tests failed."
        outputs = {
            "stdout": stdout.decode("utf-8"),
            "stderr": stderr.decode("utf-8"),
            "command": " ".join(pytest_command),
        }
        await self._send_task_result(
            writer,
            task_id,
            payload.get("command"),
            status,
            summary,
            outputs,
            {"runtime_sec": 0.0, "token_estimate": 0},
        )

    async def _execute_apply_patch(
        self, payload: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> None:
        """Apply a unified diff patch to the repository after validation."""
        task_id = payload["task_id"]
        params = payload.get("parameters") or {}
        patch_text = params.get("patch")
        if not patch_text:
            await self._send_task_result(
                writer,
                task_id,
                payload.get("command"),
                "FAILED",
                "APPLY_PATCH missing 'patch' parameter.",
                {},
                {"runtime_sec": 0.0, "token_estimate": 0},
            )
            return

        for forbidden in ("eval(", "exec("):
            if forbidden in patch_text:
                await self._send_task_result(
                    writer,
                    task_id,
                    payload.get("command"),
                    "FAILED",
                    "Patch contains forbidden pattern.",
                    {},
                    {"runtime_sec": 0.0, "token_estimate": 0},
                )
                return

        process = await asyncio.create_subprocess_exec(
            "patch",
            "-p1",
            cwd=str(self.project_root),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate(input=patch_text.encode("utf-8"))
        status = "SUCCESS" if process.returncode == 0 else "FAILED"
        summary = "Patch applied successfully." if status == "SUCCESS" else "Failed to apply patch."
        outputs = {
            "stdout": stdout.decode("utf-8"),
            "stderr": stderr.decode("utf-8"),
        }
        await self._send_task_result(
            writer,
            task_id,
            payload.get("command"),
            status,
            summary,
            outputs,
            {"runtime_sec": 0.0, "token_estimate": 0},
        )

    async def _send_task_result(
        self,
        writer: asyncio.StreamWriter,
        task_id: str,
        command: Optional[str],
        status: str,
        summary: str,
        outputs: Dict[str, Any],
        metrics: Dict[str, Any],
    ) -> None:
        result = {
            "type": "TaskResult",
            "payload": {
                "task_id": task_id,
                "command": command,
                "status": status,
                "summary": summary,
                "outputs": outputs,
                "metrics": metrics,
                "provenance": {
                    "agent": self.adapter_id,
                    "model": None,
                },
            },
        }
        await self._send(writer, result)
        details = [
            ("Status", status),
            ("Task ID", task_id),
        ]
        if outputs.get("files_changed"):
            for file_change in outputs["files_changed"]:
                details.append(("File", f"{file_change.get('path')} :: {file_change.get('diff_summary')}"))
        append_log(
            log_path=self.system_log_path,
            agent_id=self.adapter_id,
            action=(command or "UNKNOWN"),
            summary=summary,
            details=details,
        )
        self._append_task_event(
            project_id=self.project_root.name,
            task_id=task_id,
            command=command or "UNKNOWN",
            status=status,
            summary=summary,
            agent=self.adapter_id,
            model="None",
        )

    def _append_task_event(
        self,
        project_id: str,
        task_id: str,
        command: str,
        status: str,
        summary: str,
        agent: str,
        model: str | None,
    ) -> None:
        event = {
            "timestamp": _iso_now(),
            "project_id": project_id,
            "task_id": task_id,
            "command": command,
            "status": status,
            "summary": summary,
            "agent": agent,
            "model": model,
        }
        task_log = self.runtime_dir / "logs" / "tasks.jsonl"
        task_log.parent.mkdir(parents=True, exist_ok=True)
        with task_log.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")

    def _persist_manifest(self, attach_payload: Dict[str, Any], attach_response: Dict[str, Any]) -> None:
        """Store the latest handshake details for local inspection."""
        manifest = {
            "adapter_id": self.adapter_id,
            "project_id": attach_payload.get("project_id"),
            "root_path": attach_payload.get("root_path"),
            "session_token": attach_response.get("session_token"),
            "policy_version": attach_response.get("policy_version"),
            "policy_delta": attach_response.get("policy_delta"),
            "tasks_supported": attach_response.get("tasks_supported"),
            "heartbeat_interval_sec": attach_response.get("heartbeat_interval_sec"),
            "capsule_manifest": attach_response.get("capsule_manifest", []),
            "attached_at": attach_response.get("timestamp"),
        }
        self.manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def _build_attach_payload(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """Construct attach payload from config."""
        project_info = config.get("project", {})
        project_id = project_info.get("id") or self.project_root.name
        payload = {
            "adapter_id": self.adapter_id,
            "project_id": project_id,
            "root_path": str(self.project_root),
            "config_hash": self._hash_config(),
            "capabilities": {
                "fs_read": True,
                "fs_write": True,
                "run_tests": True,
                "voice_proxy": False,
            },
            "lock_status": [],
            "client_version": "0.1-draft",
        }
        return payload

    def _hash_config(self) -> str:
        """Hash the project configuration file."""
        data = self.config_path.read_bytes()
        return hashlib.sha256(data).hexdigest()

    def _latest_commit_hash(self) -> Optional[str]:
        """Return latest Git commit hash if repo is under Git control."""
        git_dir = self.project_root / ".git"
        head = git_dir / "HEAD"
        if not head.exists():
            return None
        ref_line = head.read_text().strip()
        if ref_line.startswith("ref:"):
            ref_path = git_dir / ref_line.split(" ", 1)[1]
            if ref_path.exists():
                return ref_path.read_text().strip()
        return ref_line

    async def _receive(self, reader: asyncio.StreamReader) -> Dict[str, Any]:
        """Receive length-prefixed JSON message."""
        length_line = await reader.readline()
        if not length_line:
            return {}
        length = int(length_line.strip())
        data = await reader.readexactly(length)
        return json.loads(data.decode("utf-8"))

    async def _send(self, writer: asyncio.StreamWriter, message: Dict[str, Any]) -> None:
        """Send length-prefixed JSON message."""
        data = json.dumps(message).encode("utf-8")
        writer.write(f"{len(data)}\n".encode("ascii") + data)
        await writer.drain()


def _iso_now() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _infer_comment_prefix(path: Path) -> str:
    """Infer a simple comment prefix based on file extension."""
    ext = path.suffix.lower()
    if ext in {".py", ".sh", ".rb"}:
        return "#"
    if ext in {".js", ".ts", ".java", ".c", ".cpp", ".go", ".swift", ".rs"}:
        return "//"
    return "#"
