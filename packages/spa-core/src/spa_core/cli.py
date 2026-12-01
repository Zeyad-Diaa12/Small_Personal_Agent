"""``spa-core``: the command-line entry point that starts the agent core (ADR-0024 §6)."""

from __future__ import annotations

import argparse
import asyncio

from spa_core import __version__
from spa_core.app import Application
from spa_core.config import data_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spa-core", description="Run the SPA agent core.")
    parser.add_argument("--version", action="version", version=f"spa-core {__version__}")
    parser.add_argument("--port", type=int, default=0, help="port (default: a random free one)")
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev origin")
    args = parser.parse_args(argv)
    app = Application(data_dir(), dev=args.dev)
    asyncio.run(app.run(args.port))
    return 0
