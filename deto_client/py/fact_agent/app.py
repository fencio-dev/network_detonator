"""The fact agent: answers fact requests from the real environment.

Run it on the machine where the AI agent works, from deto_client/py:

    uvicorn fact_agent.app:app --port 8765

The detonator server asks it for facts a rehearsal could not know (the
variables of a compose service, one variable of the project's .env). It
shares facts only: the value of a secret-looking variable never leaves, a
canary stands in for it.

Environment:
    DETONATOR_FACT_AGENT_TOKEN  Bearer token callers must send (optional).
    DETONATOR_ALLOWED_ROOTS     Comma separated folders it may read from.
                                With none, it answers nothing.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI

from fact_agent.router import router


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Read the settings at start-up.

    Args:
        app (FastAPI): The application.

    Yields:
        None: The agent runs while this is suspended.
    """
    app.state.token = os.environ.get("DETONATOR_FACT_AGENT_TOKEN", "")
    roots = os.environ.get("DETONATOR_ALLOWED_ROOTS", "").split(",")
    app.state.allowed = [Path(p).resolve() for p in roots if p]
    yield


app = FastAPI(title="Detonator fact agent", lifespan=lifespan)
app.include_router(router)
