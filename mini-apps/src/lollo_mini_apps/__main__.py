"""Entry point: python -m lollo_mini_apps

Two listeners in one process, sharing the service and its database: the apps
listener on 8000 (the apps host, and /mcp for agents) and the owner listener on
8001 (the owner pages under /mini-apps/ on the lollo host). Each has its own
Authenticator, for its own Access application."""

from __future__ import annotations

import asyncio
import sys

import uvicorn
from lollo_common.auth import Authenticator
from lollo_common.notify import Notifier

from . import logs
from .app import create_app, create_owner_app
from .config import ConfigError, Settings
from .document import Libraries
from .service import Service
from .store import Store

APPS_PORT = 8000
OWNER_PORT = 8001


def server(app: object, port: int) -> uvicorn.Server:
    return uvicorn.Server(
        uvicorn.Config(
            app,
            host="0.0.0.0",
            port=port,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            server_header=False,
        )
    )


async def serve(*servers: uvicorn.Server) -> None:
    # If one listener stops, stop the other too, so the container exits and
    # Docker restarts it whole.
    tasks = [asyncio.create_task(s.serve()) for s in servers]
    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for s in servers:
        s.should_exit = True
    await asyncio.gather(*tasks, return_exceptions=True)


def main() -> None:
    logs.setup()
    try:
        settings = Settings.from_env()
        libs = Libraries(settings.libs_dir)
        # Access requests reach the owner through lollo-notifications, with this
        # service's own token (NOTIFY_TOKEN).
        notifier = Notifier.from_env("mini-apps")
    except (ConfigError, ValueError, OSError) as e:
        print(f"mini-apps: {e}", file=sys.stderr)
        sys.exit(2)
    service = Service(Store(settings.db_path), settings)
    # Any email the apps audience's token carries: its Access application lets in
    # anyone who signs in, and the service decides per app (service.py).
    apps = create_app(service, Authenticator(settings, any_email=True), libs, notifier)
    # Only ALLOWED_USERS, with the lollo's audience and origin.
    owner = create_owner_app(service, Authenticator(settings.owner_access))
    asyncio.run(serve(server(apps, APPS_PORT), server(owner, OWNER_PORT)))


if __name__ == "__main__":
    main()
