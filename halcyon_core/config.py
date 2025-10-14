"""
Configuration primitives for the Halcyon Core Service.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, validator


DEFAULT_SOCKET_PATH = Path.home() / ".halcyon" / "core.sock"
DEFAULT_STORAGE_PATH = Path.home() / ".halcyon" / "storage"


class TransportConfig(BaseModel):
    """Configuration for the adapter communication channel."""

    mode: str = Field(
        "unix", description="Transport mode: 'unix' for Unix socket or 'tcp' for localhost TCP."
    )
    socket_path: Path = Field(
        default=DEFAULT_SOCKET_PATH,
        description="Filesystem path for Unix domain socket when mode is 'unix'.",
    )
    host: str = Field(
        default="127.0.0.1",
        description="Loopback host when using TCP.",
    )
    port: int = Field(
        default=8750,
        description="TCP port when using TCP transport.",
    )

    @validator("mode")
    def validate_mode(cls, value: str) -> str:
        if value not in {"unix", "tcp"}:
            raise ValueError("mode must be either 'unix' or 'tcp'")
        return value


class HalcyonPaths(BaseModel):
    """Filesystem layout controlled by the core service."""

    storage_root: Path = Field(
        default=DEFAULT_STORAGE_PATH,
        description="Base directory for persistent storage (logs, capsules, policies).",
    )
    logs_dir: Optional[Path] = Field(
        default=None,
        description="Optional override for log directory; defaults under storage_root.",
    )
    capsules_dir: Optional[Path] = Field(
        default=None,
        description="Optional override for cached context capsules.",
    )
    policies_dir: Optional[Path] = Field(
        default=None,
        description="Optional override for policy snapshots.",
    )
    sessions_dir: Optional[Path] = Field(
        default=None,
        description="Optional override for session manifests.",
    )
    tools_dir: Optional[Path] = Field(
        default=None,
        description="Optional override for persistent tool activation artefacts.",
    )

    def ensure(self) -> None:
        """Ensure backing directories exist."""
        self.storage_root.mkdir(parents=True, exist_ok=True)
        if self.logs_dir is None:
            self.logs_dir = self.storage_root / "logs"
        if self.capsules_dir is None:
            self.capsules_dir = self.storage_root / "capsules"
        if self.policies_dir is None:
            self.policies_dir = self.storage_root / "policies"
        if self.sessions_dir is None:
            self.sessions_dir = self.storage_root / "sessions"
        if self.tools_dir is None:
            self.tools_dir = self.storage_root / "tools"
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.capsules_dir.mkdir(parents=True, exist_ok=True)
        self.policies_dir.mkdir(parents=True, exist_ok=True)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.tools_dir.mkdir(parents=True, exist_ok=True)


class HalcyonSettings(BaseModel):
    """High-level configuration object for the Halcyon core."""

    transport: TransportConfig = Field(default_factory=TransportConfig)
    paths: HalcyonPaths = Field(default_factory=HalcyonPaths)
    telemetry_enabled: bool = Field(
        default=True,
        description="Track aggregate agent metrics for routing optimizations.",
    )
    heartbeat_interval_sec: int = Field(
        default=30,
        description="Default heartbeat interval requested from adapters.",
    )

    def prepare(self) -> None:
        """Prepare directories and any derived settings."""
        self.paths.ensure()
        if self.transport.mode == "unix":
            # Remove stale socket if present.
            if self.transport.socket_path.exists():
                self.transport.socket_path.unlink()
