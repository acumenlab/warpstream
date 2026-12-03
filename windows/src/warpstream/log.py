"""Logging setup for the Windows daemon."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .config import expand_path


def setup_logging(level: str = "info", file: str | Path | None = None) -> None:
    """Configure root logging once, with console and rotating file output."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    if getattr(root, "_warpstream_configured", False):
        return

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # stdout keeps PowerShell from rendering every INFO line as a red error record.
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    if file:
        path = expand_path(file)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handler = RotatingFileHandler(
                path, maxBytes=2_000_000, backupCount=2, encoding="utf-8"
            )
            handler.setFormatter(formatter)
            root.addHandler(handler)
        except OSError:
            root.warning("Could not open log file %s; logging to console only", path)

    logging.captureWarnings(True)
    root._warpstream_configured = True  # type: ignore[attr-defined]
