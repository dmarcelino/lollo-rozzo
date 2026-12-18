"""Entry point: python -m lollo_mail_screen"""

from __future__ import annotations

import logging
import sys

import httpx
import uvicorn

from . import logs
from .app import create_app
from .config import JUDGE_TIMEOUT_SECONDS, ConfigError, Settings
from .judge import Judge
from .screen import Screener


def main() -> None:
    logs.setup()
    try:
        settings = Settings.from_env()
    except ConfigError as e:
        print(f"mail-screen: {e}", file=sys.stderr)
        sys.exit(2)
    log = logging.getLogger("lollo_mail_screen")
    if not settings.tokens:
        log.warning("no caller has a token: every check is refused")
    if not settings.model_configured:
        log.warning("no model configured (MAIL_SCREEN_URL, MAIL_SCREEN_MODEL): verdicts are incomplete")
    # Straight to the operator's endpoint: never a proxy from the environment
    # (pipelock is not on this path), never a redirect.
    client = httpx.AsyncClient(timeout=httpx.Timeout(JUDGE_TIMEOUT_SECONDS), follow_redirects=False, trust_env=False)
    screener = Screener(Judge(settings, client))
    app = create_app(settings, screener, on_shutdown=client.aclose)
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_config=None,
        # No access log: nothing here needs paths or callers' addresses.
        access_log=False,
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
