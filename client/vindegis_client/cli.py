"""Command-line entry point for the Vindegis client bridge."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Sequence

from . import __version__
from .bridge import TunnelServer
from .config import BridgeConfig


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vindegis-client",
        description=(
            "Listen on local TCP ports and relay each connection to a Vindegis "
            "WebSocket tunnel. Configuration is read from the environment."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return parser


async def _run(config: BridgeConfig) -> None:
    tunnel = TunnelServer(config)
    await tunnel.start()
    try:
        await tunnel.wait_closed()
    finally:
        await tunnel.close()


def main(argv: Sequence[str] | None = None) -> None:
    _parser().parse_args(argv)
    try:
        config = BridgeConfig.from_env()
    except ValueError as exc:
        sys.exit(str(exc))

    level = getattr(logging, config.log_level, logging.INFO)
    if not isinstance(level, int):
        level = logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    try:
        asyncio.run(_run(config))
    except KeyboardInterrupt:
        return
    except RuntimeError as exc:
        sys.exit(f"client bridge: {exc}")
