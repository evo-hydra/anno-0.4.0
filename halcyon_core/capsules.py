"""
Context capsule management for Halcyon Core.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


@dataclass
class CapsuleMetadata:
    capsule_id: str
    project_id: str
    created_at: str
    summary: str
    source_paths: List[str]
    embedding_signature: Optional[str] = None
    size_bytes: Optional[int] = None
    tags: Optional[List[str]] = None


class CapsuleManager:
    """Stores and retrieves capsule metadata for projects."""

    def __init__(self, capsules_dir: Path) -> None:
        self.capsules_dir = capsules_dir

    def list_capsules(self, project_id: str) -> List[CapsuleMetadata]:
        manifest_path = self._manifest_path(project_id)
        if not manifest_path.exists():
            return []
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        return [CapsuleMetadata(**item) for item in data]

    def create_capsule(
        self,
        project_id: str,
        summary: str,
        source_paths: Iterable[str],
        embedding_signature: Optional[str] = None,
        size_bytes: Optional[int] = None,
        tags: Optional[Iterable[str]] = None,
    ) -> CapsuleMetadata:
        capsule = CapsuleMetadata(
            capsule_id=str(uuid.uuid4()),
            project_id=project_id,
            created_at=_now_iso(),
            summary=summary,
            source_paths=list(source_paths),
            embedding_signature=embedding_signature,
            size_bytes=size_bytes,
            tags=list(tags) if tags else None,
        )
        self._append_capsule(capsule)
        return capsule

    def _append_capsule(self, capsule: CapsuleMetadata) -> None:
        manifest_path = self._manifest_path(capsule.project_id)
        capsules = [asdict(capsule_item) for capsule_item in self.list_capsules(capsule.project_id)]
        capsules.append(asdict(capsule))
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(capsules, indent=2), encoding="utf-8")

    def _manifest_path(self, project_id: str) -> Path:
        return self.capsules_dir / project_id / "manifest.json"
