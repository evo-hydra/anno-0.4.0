"""
Tool manifest loading and activation bookkeeping for Halcyon capsules.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import yaml
import os

from .config import HalcyonSettings


def _default_tool_root() -> Path:
    env_root = os.environ.get("HALCYON_TOOL_ROOT")
    if env_root:
        return Path(env_root).expanduser().resolve()
    return Path(__file__).resolve().parent.parent / "halcyon_tools"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _resolve_placeholders(value: str, context: Dict[str, str]) -> str:
    resolved = value
    for key, val in context.items():
        resolved = resolved.replace(f"{{{key}}}", val)
    return resolved


@dataclass
class ToolHealthCheck:
    """Health probe metadata for a tool."""

    type: str
    url: str
    expected_status: List[int] = field(default_factory=list)


@dataclass
class ToolEntrypoint:
    """Runtime entrypoint commands."""

    workdir: str
    build: List[str]
    start: List[str]
    health: ToolHealthCheck


@dataclass
class ToolDefaults:
    """Default runtime parameters."""

    port: int
    env: Dict[str, str] = field(default_factory=dict)


@dataclass
class ToolRequirements:
    """Runtime requirement metadata."""

    node: Optional[str] = None
    optional_services: Dict[str, bool] = field(default_factory=dict)


@dataclass
class ToolManifest:
    """Manifest describing a Halcyon tool capsule."""

    tool_id: str
    name: str
    version: str
    description: str
    entrypoint: ToolEntrypoint
    defaults: ToolDefaults
    requirements: ToolRequirements
    capabilities: List[str]
    telemetry_namespace: Optional[str] = None

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "ToolManifest":
        entrypoint_data = data["entrypoint"]
        health_data = entrypoint_data.get("health", {})
        entrypoint = ToolEntrypoint(
            workdir=entrypoint_data["workdir"],
            build=list(entrypoint_data.get("build", [])),
            start=list(entrypoint_data.get("start", [])),
            health=ToolHealthCheck(
                type=health_data.get("type", "http"),
                url=health_data["url"],
                expected_status=list(health_data.get("expected_status", [])),
            ),
        )
        defaults_data = data.get("defaults", {})
        defaults = ToolDefaults(
            port=int(defaults_data.get("port", 0)),
            env=dict(defaults_data.get("env", {})),
        )
        req_data = data.get("requirements", {})
        requirements = ToolRequirements(
            node=req_data.get("node"),
            optional_services=dict(req_data.get("optional_services", {})),
        )
        telemetry = data.get("telemetry") or {}
        return cls(
            tool_id=data["tool_id"],
            name=data["name"],
            version=str(data["version"]),
            description=data.get("description", ""),
            entrypoint=entrypoint,
            defaults=defaults,
            requirements=requirements,
            capabilities=list(data.get("capabilities", [])),
            telemetry_namespace=telemetry.get("namespace"),
        )


class ToolRegistry:
    """Locate and load tool manifests shipped with Halcyon."""

    def __init__(self, manifest_root: Optional[Path] = None) -> None:
        self.manifest_root = manifest_root or _default_tool_root()

    def list(self) -> List[ToolManifest]:
        manifests: List[ToolManifest] = []
        if not self.manifest_root.exists():
            return manifests
        for manifest_path in sorted(self.manifest_root.glob("*/manifest.yaml")):
            manifests.append(self._load_manifest_path(manifest_path))
        return manifests

    def get(self, tool_id: str) -> ToolManifest:
        path = self.manifest_root / tool_id / "manifest.yaml"
        if not path.exists():
            raise FileNotFoundError(f"No manifest found for tool '{tool_id}'")
        return self._load_manifest_path(path)

    def _load_manifest_path(self, path: Path) -> ToolManifest:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Manifest at {path} must be a mapping.")
        return ToolManifest.from_dict(data)


class ToolStatusManager:
    """Persist activation state for tool capsules."""

    def __init__(self, settings: HalcyonSettings) -> None:
        self.settings = settings
        self.settings.paths.ensure()
        if not self.settings.paths.tools_dir.exists():
            self.settings.paths.tools_dir.mkdir(parents=True, exist_ok=True)

    def list_status(self) -> List[Dict[str, object]]:
        statuses: List[Dict[str, object]] = []
        for status_path in sorted(self.settings.paths.tools_dir.glob("*/status.json")):
            data = json.loads(status_path.read_text(encoding="utf-8"))
            statuses.append(data)
        return statuses

    def read_status(self, tool_id: str) -> Optional[Dict[str, object]]:
        path = self._status_path(tool_id)
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def record_status(self, manifest: ToolManifest, port: int, env: Dict[str, str], checks: Dict[str, object], dry_run: bool = False) -> Dict[str, object]:
        payload = {
            "tool_id": manifest.tool_id,
            "name": manifest.name,
            "version": manifest.version,
            "port": port,
            "env": env,
            "status": "registered",
            "telemetry_namespace": manifest.telemetry_namespace,
            "dry_run": dry_run,
            "checks": checks,
            "updated_at": _now_iso(),
        }
        status_path = self._status_path(manifest.tool_id)
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload

    def _status_path(self, tool_id: str) -> Path:
        return self.settings.paths.tools_dir / tool_id / "status.json"


def validate_requirements(manifest: ToolManifest) -> Dict[str, object]:
    """Run availability checks for manifest requirements."""
    results: Dict[str, object] = {}
    if manifest.requirements.node:
        path = shutil.which("node")
        if not path:
            results["node"] = {
                "ok": False,
                "reason": "node executable not found",
                "required": manifest.requirements.node,
            }
        else:
            try:
                completed = subprocess.run(
                    ["node", "--version"],
                    check=False,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    timeout=5,
                )
                results["node"] = {
                    "ok": completed.returncode == 0,
                    "required": manifest.requirements.node,
                    "reported": completed.stdout.strip(),
                }
            except Exception as exc:  # pragma: no cover - defensive logging
                results["node"] = {
                    "ok": False,
                    "required": manifest.requirements.node,
                    "reason": str(exc),
                }
    if manifest.requirements.optional_services:
        results["optional_services"] = manifest.requirements.optional_services
    return results


def build_env(manifest: ToolManifest, port: int, project_root: Path) -> Dict[str, str]:
    """Construct environment variables for the capsule with placeholder substitution."""
    context = {
        "port": str(port),
        "project_root": str(project_root.resolve()),
    }
    return {
        key: _resolve_placeholders(value, context)
        for key, value in manifest.defaults.env.items()
    }


def build_health_url(manifest: ToolManifest, port: int, project_root: Path) -> str:
    context = {
        "port": str(port),
        "project_root": str(project_root.resolve()),
    }
    return _resolve_placeholders(manifest.entrypoint.health.url, context)
