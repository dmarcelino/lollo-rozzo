"""Logging to stdout. Per screened email only the caller, the level, the codes,
whether the verdict is complete and the time taken: never a sender, a subject,
any email text or anything the model answered. Libraries that could log a
request or a URL stay quiet, and there is no access log (__main__)."""

from __future__ import annotations

import logging
import sys


def setup() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    # httpx logs every request URL at INFO, and could log more at DEBUG.
    for name in ("httpcore", "httpx", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.WARNING)
