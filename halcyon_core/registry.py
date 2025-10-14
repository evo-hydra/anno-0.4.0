"""
Registry integration for Halcyon core and tool package management.

Handles version manifest fetching, package downloads, and upgrade operations.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional
from urllib import request as urllib_request, error as urllib_error


DEFAULT_REGISTRY_URL = os.environ.get(
    "HALCYON_REGISTRY_URL",
    "https://raw.githubusercontent.com/halcyon-org/registry/main/manifest.json"
)


@dataclass
class PackageRelease:
    """Represents a single release of a package."""

    version: str
    release_date: str
    download_url: str
    checksum: Optional[str] = None
    changelog: Optional[str] = None
    breaking_changes: bool = False
    min_python_version: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        result: Dict[str, object] = {
            "version": self.version,
            "release_date": self.release_date,
            "download_url": self.download_url,
        }
        if self.checksum:
            result["checksum"] = self.checksum
        if self.changelog:
            result["changelog"] = self.changelog
        if self.breaking_changes:
            result["breaking_changes"] = self.breaking_changes
        if self.min_python_version:
            result["min_python_version"] = self.min_python_version
        return result

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "PackageRelease":
        return cls(
            version=str(data["version"]),
            release_date=str(data["release_date"]),
            download_url=str(data["download_url"]),
            checksum=str(data["checksum"]) if data.get("checksum") else None,
            changelog=str(data["changelog"]) if data.get("changelog") else None,
            breaking_changes=bool(data.get("breaking_changes", False)),
            min_python_version=str(data["min_python_version"]) if data.get("min_python_version") else None,
        )


@dataclass
class VersionManifest:
    """Represents the version manifest from the registry."""

    core_releases: List[PackageRelease] = field(default_factory=list)
    tool_releases: Dict[str, List[PackageRelease]] = field(default_factory=dict)
    registry_version: str = "1.0"

    def get_latest_core_version(self) -> Optional[PackageRelease]:
        """Get the latest core release."""
        if not self.core_releases:
            return None
        # Releases should be sorted by version (newest first)
        return self.core_releases[0]

    def get_core_release(self, version: str) -> Optional[PackageRelease]:
        """Get a specific core release by version."""
        for release in self.core_releases:
            if release.version == version:
                return release
        return None

    def get_tool_releases(self, tool_name: str) -> List[PackageRelease]:
        """Get all releases for a specific tool."""
        return self.tool_releases.get(tool_name, [])

    def get_latest_tool_version(self, tool_name: str) -> Optional[PackageRelease]:
        """Get the latest release for a specific tool."""
        releases = self.get_tool_releases(tool_name)
        if not releases:
            return None
        return releases[0]

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "VersionManifest":
        core_releases = []
        for release_data in data.get("core_releases", []):
            if isinstance(release_data, dict):
                core_releases.append(PackageRelease.from_dict(release_data))

        tool_releases: Dict[str, List[PackageRelease]] = {}
        tools_data = data.get("tool_releases", {})
        if isinstance(tools_data, dict):
            for tool_name, releases_list in tools_data.items():
                if isinstance(releases_list, list):
                    tool_releases[tool_name] = [
                        PackageRelease.from_dict(r) for r in releases_list if isinstance(r, dict)
                    ]

        return cls(
            core_releases=core_releases,
            tool_releases=tool_releases,
            registry_version=str(data.get("registry_version", "1.0")),
        )


class RegistryClient:
    """Client for interacting with the Halcyon package registry."""

    def __init__(self, registry_url: str = DEFAULT_REGISTRY_URL) -> None:
        self.registry_url = registry_url
        self._manifest_cache: Optional[VersionManifest] = None

    def fetch_manifest(self, force_refresh: bool = False) -> VersionManifest:
        """
        Fetch the version manifest from the registry.

        Args:
            force_refresh: If True, bypass cache and fetch fresh data

        Returns:
            VersionManifest object

        Raises:
            urllib_error.URLError: If the manifest cannot be fetched
        """
        if self._manifest_cache and not force_refresh:
            return self._manifest_cache

        try:
            req = urllib_request.Request(
                self.registry_url,
                headers={"User-Agent": "HalcyonCLI/0.1"},
            )
            with urllib_request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read().decode("utf-8"))
                manifest = VersionManifest.from_dict(data)
                self._manifest_cache = manifest
                return manifest
        except urllib_error.URLError as exc:
            raise RuntimeError(f"Failed to fetch registry manifest from {self.registry_url}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Invalid JSON in registry manifest: {exc}") from exc

    def download_package(
        self,
        download_url: str,
        dest_path: Path,
        expected_checksum: Optional[str] = None,
    ) -> None:
        """
        Download a package from the given URL.

        Args:
            download_url: URL to download from
            dest_path: Where to save the downloaded file
            expected_checksum: SHA256 checksum to verify (optional)

        Raises:
            RuntimeError: If download fails or checksum doesn't match
        """
        try:
            req = urllib_request.Request(
                download_url,
                headers={"User-Agent": "HalcyonCLI/0.1"},
            )

            with urllib_request.urlopen(req, timeout=30) as response:
                content = response.read()

            # Verify checksum if provided
            if expected_checksum:
                actual_checksum = hashlib.sha256(content).hexdigest()
                if actual_checksum != expected_checksum:
                    raise RuntimeError(
                        f"Checksum mismatch! Expected {expected_checksum}, got {actual_checksum}"
                    )

            dest_path.write_bytes(content)

        except urllib_error.URLError as exc:
            raise RuntimeError(f"Failed to download package from {download_url}: {exc}") from exc

    def install_core_package(
        self,
        release: PackageRelease,
        use_pip: bool = True,
    ) -> None:
        """
        Install a core package release.

        Args:
            release: The release to install
            use_pip: If True, use pip install (default), otherwise manual install

        Raises:
            RuntimeError: If installation fails
        """
        if use_pip:
            # Download to temp location first
            with tempfile.NamedTemporaryFile(suffix=".whl", delete=False) as tmp_file:
                tmp_path = Path(tmp_file.name)

            try:
                self.download_package(
                    release.download_url,
                    tmp_path,
                    release.checksum,
                )

                # Install using pip
                result = subprocess.run(
                    ["pip", "install", "--upgrade", str(tmp_path)],
                    capture_output=True,
                    text=True,
                    check=False,
                )

                if result.returncode != 0:
                    raise RuntimeError(
                        f"pip install failed:\n{result.stdout}\n{result.stderr}"
                    )

            finally:
                if tmp_path.exists():
                    tmp_path.unlink()
        else:
            raise NotImplementedError("Manual installation not yet supported")

    def install_tool_package(
        self,
        tool_name: str,
        release: PackageRelease,
        install_dir: Path,
    ) -> None:
        """
        Install a tool package release.

        Args:
            tool_name: Name of the tool
            release: The release to install
            install_dir: Base directory for tool installations (e.g., ~/.halcyon/tools)

        Raises:
            RuntimeError: If installation fails
        """
        # Create versioned install directory
        tool_version_dir = install_dir / tool_name / release.version
        tool_version_dir.mkdir(parents=True, exist_ok=True)

        # Download to temp location
        with tempfile.NamedTemporaryFile(suffix=".tar.gz", delete=False) as tmp_file:
            tmp_path = Path(tmp_file.name)

        try:
            self.download_package(
                release.download_url,
                tmp_path,
                release.checksum,
            )

            # Extract the archive
            with tarfile.open(tmp_path, "r:gz") as tar:
                tar.extractall(path=tool_version_dir)

            # Create/update symlink to active version
            active_link = install_dir / tool_name / "active"
            if active_link.exists() or active_link.is_symlink():
                active_link.unlink()
            active_link.symlink_to(release.version, target_is_directory=True)

        finally:
            if tmp_path.exists():
                tmp_path.unlink()

    def remove_tool_package(
        self,
        tool_name: str,
        version: str,
        install_dir: Path,
    ) -> bool:
        """
        Remove a tool package installation.

        Args:
            tool_name: Name of the tool
            version: Version to remove
            install_dir: Base directory for tool installations

        Returns:
            True if removed, False if not found
        """
        tool_version_dir = install_dir / tool_name / version

        if not tool_version_dir.exists():
            return False

        shutil.rmtree(tool_version_dir)

        # Clean up parent directory if empty
        tool_dir = install_dir / tool_name
        if tool_dir.exists() and not any(tool_dir.iterdir()):
            tool_dir.rmdir()

        return True


def create_mock_registry_manifest(output_path: Path) -> None:
    """
    Create a mock registry manifest for testing.

    Args:
        output_path: Where to save the manifest
    """
    manifest = {
        "registry_version": "1.0",
        "core_releases": [
            {
                "version": "0.2.0",
                "release_date": "2025-10-15",
                "download_url": "https://example.com/halcyon-0.2.0-py3-none-any.whl",
                "checksum": "abc123...",
                "changelog": "Added upgrade system and lock file support",
                "breaking_changes": False,
            },
            {
                "version": "0.1.0",
                "release_date": "2025-10-01",
                "download_url": "https://example.com/halcyon-0.1.0-py3-none-any.whl",
                "checksum": "def456...",
                "changelog": "Initial release",
            },
        ],
        "tool_releases": {
            "anno": [
                {
                    "version": "1.1.0",
                    "release_date": "2025-10-14",
                    "download_url": "https://example.com/anno-1.1.0.tar.gz",
                    "checksum": "ghi789...",
                    "changelog": "Performance improvements",
                },
                {
                    "version": "1.0.0",
                    "release_date": "2025-09-01",
                    "download_url": "https://example.com/anno-1.0.0.tar.gz",
                    "checksum": "jkl012...",
                    "changelog": "Initial stable release",
                },
            ]
        },
    }

    output_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
