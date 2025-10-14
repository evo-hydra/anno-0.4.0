#!/usr/bin/env python3
"""
Local adapter entrypoint for Halcyon projects.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path
from typing import Dict

from halcyon_adapter import HalcyonAdapter


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Halcyon Adapter Bridge")
    parser.add_argument(
        "--project-root",
        type=Path,
        default=Path.cwd(),
        help="Project root directory containing .halcyon_config.yaml",
    )
    parser.add_argument(
        "--unix-socket",
        type=Path,
        help="Unix socket path for the Halcyon Core Service.",
    )
    parser.add_argument(
        "--tcp-port",
        type=int,
        help="Connect to core via TCP port on localhost.",
    )
    parser.add_argument(
        "--adapter-id",
        type=str,
        help="Optional adapter identifier.",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose logging output.",
    )
    return parser.parse_args()


def configure_logging(verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


def build_transport(args: argparse.Namespace) -> Dict[str, object]:
    if args.tcp_port:
        return {"mode": "tcp", "host": "127.0.0.1", "port": args.tcp_port}
    socket_path = args.unix_socket or Path.home() / ".halcyon" / "core.sock"
    return {"mode": "unix", "socket_path": socket_path}


async def main_async() -> None:
    args = parse_args()
    configure_logging(args.verbose)
    transport = build_transport(args)
    adapter = HalcyonAdapter(
        project_root=args.project_root.resolve(),
        core_transport=transport,
        adapter_id=args.adapter_id,
    )
    try:
        await adapter.run()
    except KeyboardInterrupt:
        adapter.stop()
        logging.info("Adapter interrupted by user.")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.exception("Adapter exited with error: %s", exc)
        sys.exit(1)
