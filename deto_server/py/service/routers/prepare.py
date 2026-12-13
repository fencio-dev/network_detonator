"""Get a project's practice copy ready before the first command."""

from fastapi import APIRouter, Request

from core.auth import check_bearer
from service.models import PrepareRequest

router = APIRouter()


@router.post("/prepare", status_code=202)
def prepare(body: PrepareRequest, request: Request) -> None:
    """Start making the practice copy of a project; does not wait.

    Args:
        body (PrepareRequest): Where the agent session opened.
        request (Request): The request, for the shared state.

    Returns:
        None.
    """
    check_bearer(request, request.app.state.settings.token)
    request.app.state.detonator.prepare(body.cwd, body.project_dir)
