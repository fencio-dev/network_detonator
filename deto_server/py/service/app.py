"""The detonator service.

Run it:

    uvicorn service.app:app --port 8800

It judges tool calls (POST /judge), takes the agent's later reports about
them (POST /report), and writes everything to one JSONL trace file per
session under DETONATOR_DATA_DIR/traces.
"""

import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from core.detonator import Detonator
from service.routers import health, judge, prepare, report
from core.settings import Settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Build the detonator at start-up.

    Args:
        app (FastAPI): The application.

    Yields:
        None: The service runs while this is suspended.
    """
    settings = Settings.from_env()
    app.state.settings = settings
    app.state.detonator = Detonator.from_settings(settings)
    threading.Thread(target=app.state.detonator.snapshots.start_up,
                     daemon=True).start()
    yield
    app.state.detonator.close()


app = FastAPI(title="Network detonator", lifespan=lifespan)
for module in (health, judge, report, prepare):
    app.include_router(module.router)
