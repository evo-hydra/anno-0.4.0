import json
import http.server
import threading
from pathlib import Path
from textwrap import dedent

from typer.testing import CliRunner

from halcyon_cli import app


runner = CliRunner()


def read_status(storage_root: Path, tool_id: str) -> dict:
    status_path = storage_root / "tools" / tool_id / "status.json"
    return json.loads(status_path.read_text(encoding="utf-8"))


def test_tools_activate_and_status(monkeypatch, tmp_path):
    storage_root = tmp_path / "storage"
    monkeypatch.setenv("HALCYON_STORAGE_ROOT", str(storage_root))

    with runner.isolated_filesystem():
        Path(".halcyon_config.yaml").write_text(
            dedent(
                """
                tools:
                  anno:
                    enabled: true
                    port: 5310
                    env:
                      RENDERING_ENABLED: "false"
                """
            ).strip()
            + "\n",
            encoding="utf-8",
        )
        activate_result = runner.invoke(
            app,
            ["tools", "activate", "anno", "--port", "5310", "--dry-run"],
        )
        assert activate_result.exit_code == 0, activate_result.stdout
        assert "Applied config environment overrides: RENDERING_ENABLED" in activate_result.stdout
        status = read_status(storage_root, "anno")
        assert status["port"] == 5310
        assert status["dry_run"] is True
        assert status["tool_id"] == "anno"

        list_result = runner.invoke(app, ["tools", "list"])
        assert list_result.exit_code == 0
        assert "anno" in list_result.stdout

        status_result = runner.invoke(app, ["tools", "status", "anno"])
        assert status_result.exit_code == 0
        parsed = json.loads(status_result.stdout)
        assert parsed["tool_id"] == "anno"
        assert parsed["status"] == "registered"
        assert parsed["checks"]  # requirement checks should be recorded

    # system_log.md written in isolated filesystem; ensure storage artifact exists
    assert (storage_root / "tools" / "anno" / "status.json").exists()


def test_tools_health_smoke(monkeypatch, tmp_path):
    storage_root = tmp_path / "storage"
    manifest_root = tmp_path / "manifests"
    manifest_dir = manifest_root / "anno-health"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    manifest_dir.joinpath("manifest.yaml").write_text(
        dedent(
            """
            tool_id: anno
            name: Test Anno Capsule
            version: "0.0.1"
            description: Test manifest for health probe
            entrypoint:
              workdir: tools/anno
              build: []
              start: []
              health:
                type: http
                url: "http://127.0.0.1:{port}/health"
                expected_status: [200]
            defaults:
              port: 0
              env: {}
            requirements:
              node: null
              optional_services: {}
            capabilities:
              - research_ingest
            telemetry: {}
            """
        ).strip()
        + "\n",
        encoding="utf-8",
    )

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # type: ignore[override]
            if self.path == "/health":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{\"status\":\"ok\"}")
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *_):  # type: ignore[override]
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        monkeypatch.setenv("HALCYON_STORAGE_ROOT", str(storage_root))
        monkeypatch.setenv("HALCYON_TOOL_ROOT", str(manifest_root))
        result = runner.invoke(
            app,
            [
                "tools",
                "health",
                "anno",
                "--port",
                str(port),
                "--timeout",
                "1.5",
            ],
        )
        assert result.exit_code == 0, result.stdout
        payload = json.loads(result.stdout)
        assert payload["ok"] is True
        assert payload["status"] == 200
    finally:
        server.shutdown()
        thread.join()
