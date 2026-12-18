"""Logging to stdout. App code, record values and people's emails are never logged:
only app ids, routes and short reasons."""

from __future__ import annotations

import logging
import sys


def setup() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    for name in ("httpcore", "httpx", "jwt", "uvicorn.access", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
