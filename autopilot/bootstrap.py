"""
Adapter bootstrap utilities for Halcyon Autopilot.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass
class AdapterSession:
    """
    Handle for a background adapter process started by the autopilot.
    """

    process: subprocess.Popen[str]
    manifest_path: Path

    def stop(self, timeout: float = 5.0) -> None:
        """
        Stop the adapter process gracefully.
        """

        if self.process.poll() is not None:
            return
        self.process.terminate()
        try:
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()


def ensure_halcyon_config(project_path: Path, project_id: str) -> Path:
    """
    Ensure `.halcyon_config.yaml` exists with minimal defaults needed by the adapter.
    """

    config_path = project_path / ".halcyon_config.yaml"
    if config_path.exists():
        return config_path
    content = (
        "project:\n"
        f"  id: {project_id}\n"
        "phases: {}\n"
    )
    config_path.write_text(content, encoding="utf-8")
    return config_path


def start_adapter(
    project_path: Path,
    project_id: str,
    transport_args: Optional[list[str]] = None,
    timeout: float = 10.0,
) -> Optional[AdapterSession]:
    """
    Attempt to start the Halcyon adapter for the cloned project.

    Returns an AdapterSession if the adapter attached successfully, otherwise None.
    """

    ensure_halcyon_config(project_path, project_id)
    halcyon_dir = project_path / ".halcyon"
    logs_dir = halcyon_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    adapter_script = _find_adapter_entrypoint()
    if not adapter_script:
        return None

    log_file = logs_dir / "autopilot_adapter.log"
    argv = [sys.executable, str(adapter_script), "--project-root", str(project_path)]
    if transport_args:
        argv.extend(transport_args)

    # Prepare environment with Halcyon root in PYTHONPATH so adapter can import modules
    env = os.environ.copy()
    halcyon_root = Path(__file__).resolve().parents[1]
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(halcyon_root) + os.pathsep + existing_pythonpath
        if existing_pythonpath
        else str(halcyon_root)
    )

    stdout = log_file.open("a", encoding="utf-8")
    process = subprocess.Popen(
        argv,
        stdout=stdout,
        stderr=subprocess.STDOUT,
        env=env,
        text=True,
    )

    manifest_path = halcyon_dir / "manifest.json"
    start_time = time.time()
    while time.time() - start_time < timeout:
        if process.poll() is not None:
            stdout.close()
            return None
        if manifest_path.exists():
            stdout.close()
            return AdapterSession(process=process, manifest_path=manifest_path)
        time.sleep(0.5)

    stdout.close()
    process.terminate()
    return None


def _find_adapter_entrypoint() -> Optional[Path]:
    """
    Locate the adapter entrypoint script to launch.
    """

    candidates = [
        Path(__file__).resolve().parents[1] / ".halcyon" / "adapter.py",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return None
