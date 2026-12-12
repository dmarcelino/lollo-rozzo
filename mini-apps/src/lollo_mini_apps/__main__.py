"""Entry point: python -m lollo_mini_apps"""

from __future__ import annotations

import sys

import uvicorn
from lollo_common.auth import Authenticator

from . import logs
from .app import create_app
from .config import ConfigError, Settings
from .document import Libraries
from .service import Service
from .store import Store


def main() -> None:
    logs.setup()
    try:
        settings = Settings.from_env()
        libs = Libraries(settings.libs_dir)
    except (ConfigError, ValueError, OSError) as e:
        print(f"mini-apps: {e}", file=sys.stderr)
        sys.exit(2)
    service = Service(Store(settings.db_path), settings)
    # Any email the apps audience's token carries: its Access application lets in
    # anyone who signs in with Google, and the service decides per app (service.py).
    app = create_app(service, Authenticator(settings, any_email=True), libs)
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        log_config=None,
        access_log=False,
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
