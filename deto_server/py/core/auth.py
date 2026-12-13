"""Bearer token check shared by the detonator service and endpoint agent."""

import hmac

from fastapi import HTTPException, Request


def check_bearer(request: Request, expected: str) -> None:
    """Reject a request that does not carry the expected bearer token.

    Args:
        request (Request): The incoming request.
        expected (str): The token it must carry; empty accepts any call.

    Returns:
        None.

    Raises:
        HTTPException: 401 when the token is missing or wrong.
    """
    if not expected:
        return
    sent = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not hmac.compare_digest(sent, expected):
        raise HTTPException(status_code=401, detail="bad or missing token")
