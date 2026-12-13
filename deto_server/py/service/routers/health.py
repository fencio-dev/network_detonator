"""Liveness route."""

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    """Report that the service is up.

    Returns:
        dict[str, str]: A fixed ok status.
    """
    return {"status": "ok"}
