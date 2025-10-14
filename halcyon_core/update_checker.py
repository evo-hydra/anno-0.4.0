"""
Automatic update checker for Halcyon.

Checks for available updates periodically and displays notifications,
similar to how Claude Code and Codex notify users about updates.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .lock_file import LockFileManager
from .registry import RegistryClient


UPDATE_CHECK_FILE = Path.home() / ".halcyon" / "last_update_check.json"
UPDATE_CHECK_INTERVAL_HOURS = 24  # Check once per day


def should_check_for_updates() -> bool:
    """
    Determine if we should check for updates based on last check time.

    Returns:
        True if we should check (last check was > 24 hours ago or never checked)
    """
    if not UPDATE_CHECK_FILE.exists():
        return True

    try:
        data = json.loads(UPDATE_CHECK_FILE.read_text(encoding="utf-8"))
        last_check = datetime.fromisoformat(data["last_check"])
        now = datetime.now(timezone.utc)

        # Check if more than UPDATE_CHECK_INTERVAL_HOURS have passed
        if now - last_check > timedelta(hours=UPDATE_CHECK_INTERVAL_HOURS):
            return True

        return False
    except Exception:
        # If we can't read/parse the file, check for updates
        return True


def record_update_check() -> None:
    """Record that we checked for updates at this time."""
    UPDATE_CHECK_FILE.parent.mkdir(parents=True, exist_ok=True)

    data = {
        "last_check": datetime.now(timezone.utc).isoformat(),
    }

    UPDATE_CHECK_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def check_for_updates_silent() -> Optional[str]:
    """
    Check for updates without printing anything.

    Returns:
        Update message if update is available, None otherwise
    """
    try:
        # Get current version from lock file
        lock_manager = LockFileManager()
        if not lock_manager.exists():
            return None

        lock = lock_manager.read()
        current_version = lock.core_version

        # Fetch latest version from registry
        client = RegistryClient()
        manifest = client.fetch_manifest()
        latest_release = manifest.get_latest_core_version()

        if not latest_release:
            return None

        # Compare versions
        if current_version != latest_release.version:
            message = (
                f"\n⚠ Update available! Halcyon {latest_release.version} is available "
                f"(current: {current_version})\n"
                f"  Run 'halcyon upgrade' to update."
            )

            if latest_release.breaking_changes:
                message += "\n  ⚠ This release contains breaking changes!"

            return message

        return None

    except Exception:
        # Silently fail - don't disrupt user experience
        return None


def print_update_notification() -> None:
    """
    Check for updates and print notification if available.

    This is the main entry point that should be called when Halcyon starts.
    Uses caching to avoid checking too frequently.
    """
    # Check if we should check for updates (rate limited)
    if not should_check_for_updates():
        return

    # Perform the check
    message = check_for_updates_silent()

    # Record that we checked
    record_update_check()

    # Print notification if update is available
    if message:
        print(message)


def force_check_for_updates() -> Optional[str]:
    """
    Force an update check regardless of cache.

    Returns:
        Update message if available, None otherwise
    """
    message = check_for_updates_silent()
    record_update_check()
    return message
