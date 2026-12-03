"""``spa-core``: the command-line entry point that starts the agent core (ADR-0024 §6)."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import sys
from pathlib import Path

from spa_core import __version__
from spa_core.app import Application
from spa_core.config import data_dir
from spa_core.storage.preview_cleanup import CATEGORIES, lock_core, remove_preview_data


def _remove_windows_data(choices: list[str]) -> int:
    if sys.platform != "win32":
        return 2
    roots = [Path(os.environ.get(key, "")) for key in ("LOCALAPPDATA", "APPDATA")]
    if not all(root.is_absolute() for root in roots):
        print("Windows could not locate this user's SPA data folders.", file=sys.stderr)
        return 2
    try:
        remove_preview_data(roots[0], roots[1], set(choices))
    except OSError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="spa-core", description="Run the SPA agent core.")
    parser.add_argument("--version", action="version", version=f"spa-core {__version__}")
    parser.add_argument("--port", type=int, default=0, help="port (default: a random free one)")
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev origin")
    parser.add_argument("--managed", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--remove-local-data", nargs="+", choices=CATEGORIES, help=argparse.SUPPRESS
    )
    args = parser.parse_args(argv)
    if args.remove_local_data:
        return _remove_windows_data(args.remove_local_data)
    folder = data_dir()
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(lock_core(folder))
        except OSError as exc:  # another core (or the uninstaller) holds this data folder
            print(str(exc), file=sys.stderr)
            return 1
        # Errors while running are real failures: they keep their traceback.
        app = Application(folder, dev=args.dev)
        asyncio.run(app.run(args.port, managed=args.managed))
    return 0
