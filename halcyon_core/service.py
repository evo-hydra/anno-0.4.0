"""
Implementation of the Halcyon Core Service daemon.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, Iterable, Optional

from .anno_bridge import AnnoIngestionBridge
from .config import HalcyonSettings
from .capsules import CapsuleManager
from .telemetry import TelemetryRecorder

LOGGER = logging.getLogger("halcyon.core")


class HalcyonCoreService:
    """Central orchestrator accepting adapter attachments and issuing tasks."""

    def __init__(self, settings: Optional[HalcyonSettings] = None) -> None:
        self.settings = settings or HalcyonSettings()
        self.settings.prepare()
        self.capsules = CapsuleManager(self.settings.paths.capsules_dir)
        self.telemetry = TelemetryRecorder(self.settings.paths.logs_dir / "telemetry.log")
        self.task_log_path = self.settings.paths.logs_dir / "task_events.jsonl"
        self.anno_bridge = AnnoIngestionBridge(
            self.settings,
            self.capsules,
            self.telemetry,
            Path("system_log.md"),
        )
        self._server: Optional[asyncio.AbstractServer] = None
        self._projects: Dict[str, "ProjectSession"] = {}
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        """Start listening for adapter connections."""
        await self._start_server()
        LOGGER.info("Halcyon Core Service listening on %s", self._describe_endpoint())
        await self._stop_event.wait()

    async def stop(self) -> None:
        """Signal the server to shut down."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        self._stop_event.set()
        LOGGER.info("Halcyon Core Service stopped.")

    async def _start_server(self) -> None:
        """Configure listener based on transport mode."""
        transport = self.settings.transport
        if transport.mode == "unix":
            endpoint = str(transport.socket_path)
            self._server = await asyncio.start_unix_server(
                self._handle_client, path=endpoint
            )
        else:
            self._server = await asyncio.start_server(
                self._handle_client, host=transport.host, port=transport.port
            )

    async def _handle_client(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Handle lifecycle for a single adapter connection."""
        peer_info = writer.get_extra_info("peername")
        LOGGER.debug("Connection opened from %s", peer_info)
        session: Optional[ProjectSession] = None
        try:
            raw = await self._read_message(reader)
            message = json.loads(raw)
            kind = message.get("type")
            if kind == "AttachRequest":
                session = await self._handle_attach(message, writer)
                if not session:
                    return
                await session.event_loop(reader, writer)
            elif kind == "ControlRequest":
                await self._handle_control_request(message, writer)
            else:
                await self._send_error(writer, f"Unsupported initial message type: {kind}")
                return
        except asyncio.CancelledError:  # pragma: no cover - runtime cancel path
            LOGGER.info("Client connection cancelled.")
        except Exception as exc:  # pragma: no cover - defensive catch
            LOGGER.exception("Error while handling client: %s", exc)
        finally:
            writer.close()
            await writer.wait_closed()
            LOGGER.debug("Connection closed for %s", peer_info)
            if session:
                await session.close()
                self._update_session_manifest(session.project_id, {"detached_at": iso_now()})
                self._projects.pop(session.project_id, None)

    async def _handle_attach(
        self, message: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> Optional["ProjectSession"]:
        """Process an attach request and register the project session."""
        project_id = message["payload"]["project_id"]
        LOGGER.info("Adapter attach request for project '%s'", project_id)
        capsules = self.capsules.list_capsules(project_id)
        session = ProjectSession(
            project_id=project_id,
            session_token=create_session_token(project_id),
            config_hash=message["payload"].get("config_hash"),
            metadata=message["payload"],
            on_task_result=self._handle_task_result,
        )
        self._projects[project_id] = session
        self._persist_session_manifest(session)
        response = {
            "type": "AttachResponse",
            "payload": {
                "session_token": session.session_token,
                "policy_version": "0.1-draft",
                "policy_delta": {},
                "capsule_manifest": [capsule.__dict__ for capsule in capsules],
                "tasks_supported": [
                    "TODO_INJECT",
                    "RUN_TESTS",
                    "APPLY_PATCH",
                    "COMMIT",
                ],
                "heartbeat_interval_sec": self.settings.heartbeat_interval_sec,
                "timestamp": iso_now(),
            },
        }
        await self._write_message(writer, response)
        return session

    async def _send_error(self, writer: asyncio.StreamWriter, message: str) -> None:
        LOGGER.warning("Error sent to client: %s", message)
        payload = {"type": "Error", "payload": {"message": message}}
        await self._write_message(writer, payload)

    async def _read_message(self, reader: asyncio.StreamReader) -> str:
        """Read a length-prefixed message from the stream."""
        length_prefix = await reader.readline()
        if not length_prefix:
            raise ConnectionError("Stream closed while reading length prefix")
        length = int(length_prefix.strip())
        data = await reader.readexactly(length)
        return data.decode("utf-8")

    async def _write_message(self, writer: asyncio.StreamWriter, message: Dict[str, Any]) -> None:
        """Write a JSON message with a length prefix."""
        data = json.dumps(message).encode("utf-8")
        writer.write(f"{len(data)}\n".encode("ascii") + data)
        await writer.drain()

    def _describe_endpoint(self) -> str:
        transport = self.settings.transport
        if transport.mode == "unix":
            return f"unix://{transport.socket_path}"
        return f"tcp://{transport.host}:{transport.port}"

    async def _handle_task_result(self, project_id: str, payload: Dict[str, Any]) -> None:
        """Record telemetry for completed tasks."""
        self.telemetry.record_task_result(project_id, payload)
        self._append_task_event(project_id, payload)

    def _persist_session_manifest(self, session: "ProjectSession") -> None:
        """Write session metadata to storage."""
        manifest = {
            "project_id": session.project_id,
            "session_token": session.session_token,
            "config_hash": session.config_hash,
            "attached_at": iso_now(),
            "adapter_id": session.metadata.get("adapter_id"),
            "root_path": session.metadata.get("root_path"),
        }
        path = self.settings.paths.sessions_dir / f"{session.project_id}.json"
        path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    def _update_session_manifest(self, project_id: str, updates: Dict[str, Any]) -> None:
        path = self.settings.paths.sessions_dir / f"{project_id}.json"
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        data.update(updates)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _append_task_event(self, project_id: str, payload: Dict[str, Any]) -> None:
        event = {
            "timestamp": iso_now(),
            "project_id": project_id,
            "task_id": payload.get("task_id"),
            "command": payload.get("command"),
            "status": payload.get("status"),
            "summary": payload.get("summary"),
            "agent": payload.get("provenance", {}).get("agent"),
            "model": payload.get("provenance", {}).get("model"),
        }
        self.task_log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.task_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event) + "\n")

    def ingest_anno_events(
        self,
        project_id: str,
        source_url: str,
        events: Iterable[str],
        tool_status: Optional[Dict[str, object]] = None,
    ) -> None:
        """
        Convert an Anno NDJSON stream into a capsule plus log/telemetry record.
        """

        result = self.anno_bridge.ingest_stream(
            project_id=project_id,
            source_url=source_url,
            events=events,
            tool_status=tool_status,
        )
        LOGGER.info(
            "Anno ingestion complete for project %s: %s nodes captured in capsule %s",
            project_id,
            result.node_count,
            result.capsule.capsule_id,
        )

    async def _handle_control_request(
        self, message: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> None:
        """Handle control plane messages such as dispatching tasks."""
        payload = message.get("payload", {})
        action = payload.get("action")
        if action == "DISPATCH_TASK":
            await self._handle_dispatch_task(payload, writer)
            return
        response = {
            "type": "ControlResponse",
            "payload": {"status": "ERROR", "message": f"Unknown control action: {action}"},
        }
        await self._write_message(writer, response)

    async def _handle_dispatch_task(
        self, payload: Dict[str, Any], writer: asyncio.StreamWriter
    ) -> None:
        project_id = payload.get("project_id")
        task = payload.get("task") or {}
        task_id = task.get("task_id")
        if not project_id or not task_id:
            response = {
                "type": "ControlResponse",
                "payload": {"status": "ERROR", "message": "project_id and task.task_id required"},
            }
            await self._write_message(writer, response)
            return
        session = self._projects.get(project_id)
        if not session or not session.is_active:
            response = {
                "type": "ControlResponse",
                "payload": {"status": "NOT_ATTACHED", "task_id": task_id},
            }
            await self._write_message(writer, response)
            return
        try:
            await session.send_task(task)
            response = {
                "type": "ControlResponse",
                "payload": {"status": "DISPATCHED", "task_id": task_id},
            }
        except Exception as exc:  # pragma: no cover - defensive logging
            LOGGER.exception("Failed to dispatch task %s: %s", task_id, exc)
            response = {
                "type": "ControlResponse",
                "payload": {"status": "ERROR", "task_id": task_id, "message": str(exc)},
            }
        await self._write_message(writer, response)


def iso_now() -> str:
    """Return a UTC ISO timestamp."""
    return datetime.now(tz=timezone.utc).isoformat()


def create_session_token(project_id: str) -> str:
    """Create a simple session token placeholder."""
    timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    return f"halcyon-{project_id}-{timestamp}"


@dataclass
class ProjectSession:
    """State for an attached project adapter connection."""

    project_id: str
    session_token: str
    config_hash: Optional[str]
    metadata: Dict[str, Any]
    on_task_result: Optional[
        Callable[[str, Dict[str, Any]], Awaitable[None]]
    ] = field(default=None, repr=False)
    last_heartbeat: Optional[str] = None
    writer: Optional[asyncio.StreamWriter] = field(default=None, repr=False)
    _write_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    @property
    def is_active(self) -> bool:
        return self.writer is not None and not self.writer.is_closing()

    async def close(self) -> None:
        """Clean up session state."""
        self.writer = None

    async def event_loop(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        """Loop receiving messages until detach or disconnect."""
        self.writer = writer
        while True:
            try:
                raw = await reader.readline()
                if not raw:
                    LOGGER.info("Adapter '%s' closed connection.", self.project_id)
                    break
                length = int(raw.strip())
                data = await reader.readexactly(length)
                message = json.loads(data.decode("utf-8"))
                await self._handle_message(message)
            except ConnectionError:
                LOGGER.warning("Connection lost with project '%s'", self.project_id)
                break
            except Exception as exc:
                LOGGER.exception("Error in session loop for '%s': %s", self.project_id, exc)
                break

    async def _handle_message(self, message: Dict[str, Any]) -> None:
        """Dispatch message based on type."""
        kind = message.get("type")
        if kind == "HealthBeat":
            self.last_heartbeat = message["payload"]["timestamp"]
            LOGGER.debug("Heartbeat from %s at %s", self.project_id, self.last_heartbeat)
            ack = {"type": "Ack", "payload": {"received": kind, "timestamp": iso_now()}}
            await self._write(ack)
        elif kind == "TaskResult":
            summary = message["payload"].get("summary", "")
            LOGGER.info("TaskResult from %s: %s", self.project_id, summary)
            if self.on_task_result:
                await self.on_task_result(self.project_id, message["payload"])
            ack = {
                "type": "Ack",
                "payload": {"received": kind, "task_id": message["payload"]["task_id"]},
            }
            await self._write(ack)
        elif kind == "Detach":
            LOGGER.info("Adapter '%s' detaching: %s", self.project_id, message["payload"]["reason"])
            goodbye = {
                "type": "Ack",
                "payload": {"received": kind, "timestamp": iso_now()},
            }
            await self._write(goodbye)
        else:
            LOGGER.warning("Unknown message type '%s' from project '%s'", kind, self.project_id)
            error = {
                "type": "Error",
                "payload": {"message": f"Unknown message type: {kind}"},
            }
            await self._write(error)

    async def _write(self, message: Dict[str, Any]) -> None:
        if not self.writer:
            return
        data = json.dumps(message).encode("utf-8")
        async with self._write_lock:
            self.writer.write(f"{len(data)}\n".encode("ascii") + data)
            await self.writer.drain()

    async def send_task(self, task: Dict[str, Any]) -> None:
        """Send a task request to the adapter."""
        payload = {
            "type": "TaskRequest",
            "payload": {
                **task,
                "timestamp": iso_now(),
            },
        }
        await self._write(payload)
