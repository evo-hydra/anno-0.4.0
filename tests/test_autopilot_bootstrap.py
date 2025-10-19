import os
from pathlib import Path
from unittest.mock import MagicMock, patch

from autopilot.bootstrap import AdapterSession, ensure_halcyon_config, start_adapter


def test_ensure_halcyon_config_creates_file(tmp_path: Path):
    config_path = ensure_halcyon_config(tmp_path, "demo-project")
    assert config_path.exists()
    assert "demo-project" in config_path.read_text(encoding="utf-8")

    # Second call should preserve existing content.
    config_path.write_text("custom", encoding="utf-8")
    ensure_halcyon_config(tmp_path, "demo-project")
    assert config_path.read_text(encoding="utf-8") == "custom"


def test_start_adapter_stub(monkeypatch, tmp_path: Path):
    adapter_stub = tmp_path / "adapter_stub.py"
    adapter_stub.write_text(
        """
import sys
import time
from pathlib import Path

root_index = sys.argv.index("--project-root") + 1
root = Path(sys.argv[root_index]).resolve()
manifest = root / ".halcyon" / "manifest.json"
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text("{}", encoding="utf-8")
time.sleep(0.5)
"""
    ,
        encoding="utf-8",
    )

    from autopilot import bootstrap

    monkeypatch.setattr(bootstrap, "_find_adapter_entrypoint", lambda: adapter_stub)

    session = start_adapter(tmp_path, "demo", timeout=2.0)
    assert session is not None
    assert isinstance(session, AdapterSession)
    assert session.manifest_path.exists()
    session.stop()


def test_start_adapter_sets_pythonpath(monkeypatch, tmp_path: Path):
    """
    Test that start_adapter correctly sets PYTHONPATH to include Halcyon root.
    This ensures the adapter subprocess can import halcyon_adapter modules.
    """
    adapter_stub = tmp_path / "adapter_stub.py"
    adapter_stub.write_text(
        """import os, sys, time
from pathlib import Path
pythonpath = os.environ.get("PYTHONPATH", "")
root = Path(sys.argv[sys.argv.index("--project-root") + 1]).resolve()
manifest = root / ".halcyon" / "manifest.json"
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text('{"pythonpath":"' + pythonpath + '"}', encoding="utf-8")
time.sleep(0.5)
""",
        encoding="utf-8",
    )

    from autopilot import bootstrap

    monkeypatch.setattr(bootstrap, "_find_adapter_entrypoint", lambda: adapter_stub)

    # Clear PYTHONPATH to test from clean state
    original_pythonpath = os.environ.get("PYTHONPATH")
    if "PYTHONPATH" in os.environ:
        del os.environ["PYTHONPATH"]

    try:
        session = start_adapter(tmp_path, "demo", timeout=3.0)
        assert session is not None, "Adapter session should start successfully"
        assert session.manifest_path.exists()

        # Verify PYTHONPATH was set in subprocess
        manifest_content = session.manifest_path.read_text(encoding="utf-8")
        assert "pythonpath" in manifest_content
        # Should contain path to halcyon root
        halcyon_root = Path(__file__).resolve().parents[1]
        assert str(halcyon_root) in manifest_content

        session.stop()
    finally:
        # Restore original PYTHONPATH
        if original_pythonpath is not None:
            os.environ["PYTHONPATH"] = original_pythonpath
        elif "PYTHONPATH" in os.environ:
            del os.environ["PYTHONPATH"]


def test_start_adapter_preserves_existing_pythonpath(monkeypatch, tmp_path: Path):
    """
    Test that start_adapter preserves existing PYTHONPATH entries.
    """
    adapter_stub = tmp_path / "adapter_stub.py"
    adapter_stub.write_text(
        """import os, sys, time
from pathlib import Path
pythonpath = os.environ.get("PYTHONPATH", "")
root = Path(sys.argv[sys.argv.index("--project-root") + 1]).resolve()
manifest = root / ".halcyon" / "manifest.json"
manifest.parent.mkdir(parents=True, exist_ok=True)
manifest.write_text('{"pythonpath":"' + pythonpath + '"}', encoding="utf-8")
time.sleep(0.5)
""",
        encoding="utf-8",
    )

    from autopilot import bootstrap

    monkeypatch.setattr(bootstrap, "_find_adapter_entrypoint", lambda: adapter_stub)

    # Set an existing PYTHONPATH
    original_pythonpath = os.environ.get("PYTHONPATH")
    test_path = "/custom/path/to/module"
    os.environ["PYTHONPATH"] = test_path

    try:
        session = start_adapter(tmp_path, "demo", timeout=3.0)
        assert session is not None, "Adapter session should start successfully"

        # Verify both custom path and halcyon root are in PYTHONPATH
        manifest_content = session.manifest_path.read_text(encoding="utf-8")
        assert test_path in manifest_content
        halcyon_root = Path(__file__).resolve().parents[1]
        assert str(halcyon_root) in manifest_content

        session.stop()
    finally:
        # Restore original PYTHONPATH
        if original_pythonpath is not None:
            os.environ["PYTHONPATH"] = original_pythonpath
        elif "PYTHONPATH" in os.environ:
            del os.environ["PYTHONPATH"]
