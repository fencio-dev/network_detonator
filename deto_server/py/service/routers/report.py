"""Take the agent's hooks' reports about calls that were judged."""

from fastapi import APIRouter, Request

from core.auth import check_bearer
from core.models import ReportAck
from ledger.models import Report

router = APIRouter()


@router.post("/report", response_model=ReportAck)
def report(body: Report, request: Request) -> ReportAck:
    """Record that a permission prompt was shown, a call ran, or a call ran
    without being judged. A web result that comes with it is checked.

    A report never changes a verdict; it only completes the ledger.

    Args:
        body (Report): What the hook saw.
        request (Request): The request, for the shared state.

    Returns:
        ReportAck: Whether it matched a call, and any warnings.
    """
    check_bearer(request, request.app.state.settings.token)
    ack: ReportAck = request.app.state.detonator.report(body)
    return ack
