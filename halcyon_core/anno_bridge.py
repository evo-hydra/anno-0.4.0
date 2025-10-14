"""
Utilities for ingesting Anno NDJSON streams into Halcyon capsules and telemetry.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Optional

from core.fdmc_logging import append_log

from .capsules import CapsuleManager, CapsuleMetadata
from .config import HalcyonSettings
from .telemetry import TelemetryRecorder


@dataclass
class AnnoIngestionResult:
    """Aggregated metrics describing a processed Anno stream."""

    capsule: CapsuleMetadata
    node_count: int
    confidence: Optional[float]
    metadata: Dict[str, object]
    provenance: Dict[str, object]
    raw_path: Path


class AnnoIngestionBridge:
    """
    Convert NDJSON events produced by the Anno tool into Halcyon capsules and FDMC logs.
    """

    def __init__(
        self,
        settings: HalcyonSettings,
        capsule_manager: CapsuleManager,
        telemetry: TelemetryRecorder,
        system_log_path: Path,
    ) -> None:
        self.settings = settings
        self.capsules = capsule_manager
        self.telemetry = telemetry
        self.system_log_path = system_log_path

    def ingest_stream(
        self,
        project_id: str,
        source_url: str,
        events: Iterable[str],
        tool_status: Optional[Dict[str, object]] = None,
    ) -> AnnoIngestionResult:
        """
        Persist the NDJSON stream and register capsule metadata.
        """

        capsule_dir = self.settings.paths.capsules_dir / project_id / "anno"
        capsule_dir.mkdir(parents=True, exist_ok=True)

        raw_path = capsule_dir / f"{uuid.uuid4().hex}.ndjson"
        metadata: Dict[str, object] = {}
        provenance: Dict[str, object] = {}
        nodes: Dict[str, Dict[str, object]] = {}
        confidence: Optional[float] = None

        with raw_path.open("w", encoding="utf-8") as fh:
            for raw_event in events:
                if not raw_event:
                    continue
                event = json.loads(raw_event)
                fh.write(json.dumps(event) + "\n")

                event_type = event.get("type")
                payload = event.get("payload", {})

                if event_type == "metadata":
                    metadata.update(payload)
                elif event_type == "provenance":
                    provenance.update(payload)
                elif event_type == "confidence":
                    confidence = payload.get("overallConfidence")
                elif event_type == "node":
                    # Deduplicate nodes by hash so repeated events from streaming batches collapse.
                    node_hash = payload.get("hash") or payload.get("id")
                    if node_hash:
                        nodes[node_hash] = payload
                elif event_type == "done":
                    metadata.setdefault("title", payload.get("title"))
                    metadata.setdefault("excerpt", payload.get("excerpt"))

        summary_title = metadata.get("title") or metadata.get("finalUrl") or source_url
        capsule = self.capsules.create_capsule(
            project_id=project_id,
            summary=f"Anno ingest: {summary_title}",
            source_paths=[source_url],
            embedding_signature=provenance.get("checksum"),
            size_bytes=raw_path.stat().st_size,
            tags=["anno", "research"],
        )

        manifest_path = capsule_dir / f"{capsule.capsule_id}.json"
        manifest_payload = {
            "source_url": source_url,
            "metadata": metadata,
            "provenance": provenance,
            "confidence": confidence,
            "node_count": len(nodes),
            "nodes": list(nodes.values()),
            "tool_status": tool_status or {},
            "capsule_id": capsule.capsule_id,
            "created_at": capsule.created_at,
            "raw_path": str(raw_path),
        }
        manifest_path.write_text(json.dumps(manifest_payload, indent=2), encoding="utf-8")

        self.telemetry.record_task_result(
            project_id,
            {
                "task_id": capsule.capsule_id,
                "command": "ANNO_INGEST",
                "status": "SUCCESS",
                "summary": f"{len(nodes)} nodes captured from {source_url}",
                "metrics": {
                    "node_count": len(nodes),
                    "confidence": confidence,
                },
                "provenance": {
                    "agent": "halcyon-tools",
                    "model": manifest_payload["provenance"].get("extractor", "unknown"),
                },
            },
        )

        append_log(
            self.system_log_path,
            "halcyon",
            "anno_ingest",
            f"Captured {len(nodes)} nodes from {source_url}",
            [
                ("project_id", project_id),
                ("capsule_id", capsule.capsule_id),
                ("confidence", f"{confidence:.2f}" if confidence is not None else "n/a"),
                ("checksum", provenance.get("checksum", "n/a")),
                ("raw_path", str(raw_path)),
            ],
        )

        return AnnoIngestionResult(
            capsule=capsule,
            node_count=len(nodes),
            confidence=confidence,
            metadata=metadata,
            provenance=provenance,
            raw_path=raw_path,
        )
