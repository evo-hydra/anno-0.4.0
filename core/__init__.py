"""
FDMC-compliant core package entrypoint.

This namespace re-exports the primary Halcyon service constructs so that
downstream agents can import from `core` rather than the legacy module layout.
"""

from halcyon_core.config import HalcyonSettings  # noqa: F401
from halcyon_core.service import HalcyonCoreService  # noqa: F401
