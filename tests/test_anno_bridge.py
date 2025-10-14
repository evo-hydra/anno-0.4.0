import json
from pathlib import Path

from halcyon_core.config import HalcyonSettings, HalcyonPaths, TransportConfig
from halcyon_core.service import HalcyonCoreService


def build_service(tmp_path: Path) -> HalcyonCoreService:
    transport = TransportConfig(mode="unix", socket_path=tmp_path / "core.sock")
    paths = HalcyonPaths(storage_root=tmp_path / "storage")
    settings = HalcyonSettings(transport=transport, paths=paths)
    return HalcyonCoreService(settings=settings)


def test_ingest_anno_stream_persists_capsule(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    service = build_service(tmp_path)

    events = [
        json.dumps(
            {
                "type": "metadata",
                "payload": {
                    "url": "https://example.com/article",
                    "finalUrl": "https://example.com/article",
                    "status": 200,
                    "contentType": "text/html",
                },
            }
        ),
        json.dumps(
            {
                "type": "node",
                "payload": {
                    "id": "n1",
                    "hash": "abc123",
                    "order": 1,
                    "kind": "paragraph",
                    "text": "Example paragraph for ingestion.",
                    "confidence": 0.62,
                },
            }
        ),
        json.dumps(
            {
                "type": "confidence",
                "payload": {
                    "overallConfidence": 0.68,
                },
            }
        ),
        json.dumps(
            {
                "type": "provenance",
                "payload": {
                    "extractor": "readability",
                    "checksum": "sha256:deadbeef",
                },
            }
        ),
        json.dumps({"type": "done", "payload": {"title": "Example Title", "nodes": 1}}),
    ]

    service.ingest_anno_events(
        project_id="demo-project",
        source_url="https://example.com/article",
        events=events,
        tool_status={"port": 5213},
    )

    storage_root = tmp_path / "storage"
    manifest_path = storage_root / "capsules" / "demo-project" / "manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest[0]["summary"].startswith("Anno ingest")

    anno_dir = storage_root / "capsules" / "demo-project" / "anno"
    payload_files = list(anno_dir.glob("*.json"))
    assert payload_files, "Expected capsule payload record."
    payload = json.loads(payload_files[0].read_text(encoding="utf-8"))
    assert payload["node_count"] == 1
    assert payload["confidence"] == 0.68

    telemetry_log = storage_root / "logs" / "telemetry.log"
    assert telemetry_log.exists()
    telemetry_entry = json.loads(telemetry_log.read_text(encoding="utf-8").splitlines()[0])
    assert telemetry_entry["command"] == "ANNO_INGEST"

    system_log = tmp_path / "system_log.md"
    assert system_log.exists()
    assert "anno_ingest" in system_log.read_text(encoding="utf-8")
