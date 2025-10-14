"""
Pydantic-backed loader for `.halcyon_config.yaml` with tool schema validation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import yaml
from pydantic import BaseModel, Field, validator

from .tools import ToolManifest


class ToolProfile(BaseModel):
    """Configuration overrides for a Halcyon tool capsule."""

    enabled: bool = False
    port: Optional[int] = None
    env_overrides: Dict[str, Any] = Field(default_factory=dict, alias="env")
    lock_binaries: list[str] = Field(default_factory=list, alias="lock_binaries")
    runtime: Optional[str] = None
    cache_dir: Optional[str] = Field(default=None, alias="cache_dir")

    @validator("port")
    def _validate_port(cls, value: Optional[int], values: Dict[str, Any]) -> Optional[int]:
        if values.get("enabled") and not value:
            raise ValueError("Enabled tools must define a port.")
        if value is not None and value <= 0:
            raise ValueError("Tool ports must be positive integers.")
        return value

    class Config:
        allow_population_by_field_name = True
        extra = "allow"


class ProjectConfiguration(BaseModel):
    """Top-level project configuration derived from `.halcyon_config.yaml`."""

    tools: Dict[str, ToolProfile] = Field(default_factory=dict)

    class Config:
        extra = "allow"

    @classmethod
    def load(cls, path: Path) -> "ProjectConfiguration":
        if not path.exists():
            return cls()
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return cls.parse_obj(data)

    def get_tool(self, tool_id: str) -> Optional[ToolProfile]:
        return self.tools.get(tool_id)

    def apply_manifest_defaults(self, tool_id: str, manifest: ToolManifest) -> ToolProfile:
        """
        Return a tool profile merged with manifest defaults.
        """

        profile = self.tools.get(tool_id) or ToolProfile(enabled=False)
        # Re-parse to ensure validation occurs with alias fields.
        profile = ToolProfile.parse_obj(profile.dict(by_alias=True))
        if profile.enabled and profile.port is None:
            profile.port = manifest.defaults.port
        return profile
