"""
Lock file management for Halcyon core and tool versions.

The lock file tracks installed versions of Halcyon core and tool capsules
to ensure reproducibility and prevent version mismatches.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

import yaml


@dataclass
class ToolLockEntry:
    """Lock entry for a single tool capsule."""

    version: str
    checksum: Optional[str] = None
    installed_at: Optional[str] = None
    source: Optional[str] = None  # URL or path where tool was installed from

    def to_dict(self) -> Dict[str, object]:
        result: Dict[str, object] = {"version": self.version}
        if self.checksum:
            result["checksum"] = self.checksum
        if self.installed_at:
            result["installed_at"] = self.installed_at
        if self.source:
            result["source"] = self.source
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "ToolLockEntry":
        return cls(
            version=str(data["version"]),
            checksum=data.get("checksum") if data.get("checksum") else None,
            installed_at=data.get("installed_at") if data.get("installed_at") else None,
            source=data.get("source") if data.get("source") else None,
        )


@dataclass
class HalcyonLock:
    """Represents the halcyon.lock file structure."""

    core_version: str
    tools: Dict[str, ToolLockEntry] = field(default_factory=dict)
    last_upgrade_at: Optional[str] = None
    registry_url: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        result: Dict[str, object] = {
            "core_version": self.core_version,
            "tools": {name: entry.to_dict() for name, entry in self.tools.items()},
        }
        if self.last_upgrade_at:
            result["last_upgrade_at"] = self.last_upgrade_at
        if self.registry_url:
            result["registry_url"] = self.registry_url
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "HalcyonLock":
        tools_data = data.get("tools", {})
        if not isinstance(tools_data, dict):
            raise ValueError("'tools' must be a dictionary")

        tools = {}
        for name, entry_data in tools_data.items():
            if isinstance(entry_data, dict):
                tools[name] = ToolLockEntry.from_dict(entry_data)

        return cls(
            core_version=str(data["core_version"]),
            tools=tools,
            last_upgrade_at=data.get("last_upgrade_at") if data.get("last_upgrade_at") else None,
            registry_url=data.get("registry_url") if data.get("registry_url") else None,
        )


class LockFileManager:
    """Manages reading and writing the halcyon.lock file."""

    def __init__(self, lock_path: Path = Path("halcyon.lock")) -> None:
        self.lock_path = lock_path

    def exists(self) -> bool:
        """Check if the lock file exists."""
        return self.lock_path.exists()

    def read(self) -> HalcyonLock:
        """Read and parse the lock file."""
        if not self.exists():
            raise FileNotFoundError(f"Lock file not found: {self.lock_path}")

        content = self.lock_path.read_text(encoding="utf-8")
        data = yaml.safe_load(content)

        if not isinstance(data, dict):
            raise ValueError("Lock file must contain a YAML dictionary")

        return HalcyonLock.from_dict(data)

    def write(self, lock: HalcyonLock) -> None:
        """Write the lock file."""
        data = lock.to_dict()
        content = yaml.dump(data, default_flow_style=False, sort_keys=False)
        self.lock_path.write_text(content, encoding="utf-8")

    def update_core_version(self, version: str) -> None:
        """Update the core version in the lock file."""
        if self.exists():
            lock = self.read()
        else:
            lock = HalcyonLock(core_version=version)

        lock.core_version = version
        lock.last_upgrade_at = datetime.now(timezone.utc).isoformat()
        self.write(lock)

    def add_tool(
        self,
        tool_name: str,
        version: str,
        checksum: Optional[str] = None,
        source: Optional[str] = None,
    ) -> None:
        """Add or update a tool in the lock file."""
        if self.exists():
            lock = self.read()
        else:
            # Create a new lock file with placeholder version
            lock = HalcyonLock(core_version="0.1.0")

        lock.tools[tool_name] = ToolLockEntry(
            version=version,
            checksum=checksum,
            installed_at=datetime.now(timezone.utc).isoformat(),
            source=source,
        )
        self.write(lock)

    def remove_tool(self, tool_name: str) -> bool:
        """Remove a tool from the lock file. Returns True if removed, False if not found."""
        if not self.exists():
            return False

        lock = self.read()
        if tool_name in lock.tools:
            del lock.tools[tool_name]
            self.write(lock)
            return True
        return False

    def get_tool_version(self, tool_name: str) -> Optional[str]:
        """Get the locked version of a specific tool."""
        if not self.exists():
            return None

        lock = self.read()
        entry = lock.tools.get(tool_name)
        return entry.version if entry else None

    def validate_integrity(self) -> Dict[str, object]:
        """
        Validate the integrity of the lock file and installed tools.

        Returns a dictionary with validation results.
        """
        if not self.exists():
            return {
                "valid": False,
                "errors": ["Lock file does not exist"],
                "warnings": [],
            }

        errors: list[str] = []
        warnings: list[str] = []

        try:
            lock = self.read()
        except Exception as exc:
            return {
                "valid": False,
                "errors": [f"Failed to parse lock file: {exc}"],
                "warnings": [],
            }

        # Validate core version is set
        if not lock.core_version:
            errors.append("Core version not specified in lock file")

        # Validate tool entries
        for tool_name, entry in lock.tools.items():
            if not entry.version:
                errors.append(f"Tool '{tool_name}' has no version specified")

            if entry.checksum:
                # TODO: Validate checksum against actual tool files
                # This would require knowing where the tool is installed
                pass

        return {
            "valid": len(errors) == 0,
            "errors": errors,
            "warnings": warnings,
            "core_version": lock.core_version,
            "tool_count": len(lock.tools),
        }


def compute_directory_checksum(directory: Path) -> str:
    """
    Compute a checksum for a directory by hashing all file contents.

    This is useful for verifying tool integrity.
    """
    hasher = hashlib.sha256()

    if not directory.exists():
        raise FileNotFoundError(f"Directory not found: {directory}")

    # Sort files for deterministic hashing
    files = sorted(directory.rglob("*"))

    for file_path in files:
        if file_path.is_file():
            # Include relative path in hash
            rel_path = file_path.relative_to(directory)
            hasher.update(str(rel_path).encode("utf-8"))

            # Include file contents
            hasher.update(file_path.read_bytes())

    return hasher.hexdigest()
