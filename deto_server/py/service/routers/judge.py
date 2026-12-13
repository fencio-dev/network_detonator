"""Judge a tool call."""

from fastapi import APIRouter, Request

from core.auth import check_bearer
from core.models import JudgeRequest, Verdict

router = APIRouter()


@router.post("/judge", response_model=Verdict)
def judge(body: JudgeRequest, request: Request) -> Verdict:
    """Judge one tool call the agent is about to make.

    Args:
        body (JudgeRequest): The tool, its input, the folder and person.
        request (Request): The request, for the shared state.

    Returns:
        Verdict: ALLOW or HOLD, with the reason.
    """
    check_bearer(request, request.app.state.settings.token)
    verdict: Verdict = request.app.state.detonator.judge(body)
    return verdict
