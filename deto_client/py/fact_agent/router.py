"""HTTP routes of the fact agent."""

from fastapi import APIRouter, Request

from fact_agent.auth import check_bearer
from fact_agent.models import ProbeAnswer, ProbeRequest
from fact_agent.probes import answer_probe

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    """Report that the agent is up.

    Returns:
        dict[str, str]: A fixed ok status.
    """
    return {"status": "ok"}


@router.post("/context", response_model=ProbeAnswer)
def context(probe: ProbeRequest, request: Request) -> ProbeAnswer:
    """Answer one request for a fact from the real environment.

    Args:
        probe (ProbeRequest): What is asked for.
        request (Request): The request, for the agent's shared state.

    Returns:
        ProbeAnswer: The fact, or why it cannot be shared.
    """
    check_bearer(request, request.app.state.token)
    return answer_probe(probe, request.app.state.allowed)
