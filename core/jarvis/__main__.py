"""Run the core: `uv run jarvis` (or `uv run python -m jarvis`)."""

from __future__ import annotations

import argparse
import logging
import os

import uvicorn

from .config import data_dir

DEFAULT_PORT = 8765


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis Jr. Pro Max core service")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-hotkey", action="store_true", help="don't register Ctrl+Alt+J")
    parser.add_argument("--no-voice", action="store_true", help="no mic, clap wake or speech")
    parser.add_argument("--no-daily", action="store_true", help="no 10:00 brief or 21:00 summary")
    parser.add_argument("--window", action="store_true",
                        help="run as the desktop app: open the HUD in an Edge app window, log to Documents\\Jarvis\\logs")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if args.window:
        from logging.handlers import RotatingFileHandler

        logs = data_dir() / "logs"
        logs.mkdir(exist_ok=True)
        handlers.append(RotatingFileHandler(logs / "core.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"))
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )
    # httpx logs every request URL at INFO, and Telegram URLs carry the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("jarvis").info("data folder: %s", data_dir())

    from .server import create_app

    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    app = create_app(enable_hotkey=not args.no_hotkey, enable_voice=not args.no_voice,
                     enable_daily=not args.no_daily,
                     window_url=f"http://127.0.0.1:{args.port}/" if args.window else None)
    # Bind to loopback only: the core is never reachable from the network.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
