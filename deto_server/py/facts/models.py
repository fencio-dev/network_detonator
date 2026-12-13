"""The contract with the fact agent (deto_client/py/fact_agent).

The client side keeps its own copy of these models, so the two can be
deployed apart; the JSON on the wire is the contract."""

from pydantic import BaseModel, Field


class ProbeRequest(BaseModel):
    """A request for one fact from the caller's real environment.

    Fields:
        kind: compose_env or env_var.
        key: The compose service or the variable name.
        cwd: The project folder to read.
    """

    kind: str
    key: str
    cwd: str


class ProbeAnswer(BaseModel):
    """What the endpoint agent sent back.

    Fields:
        ok: Whether the fact was found and may be shared.
        env: The variables, with secret values swapped for canaries.
        redacted: Names whose values were withheld.
        reason: Why not, when it was not.
    """

    ok: bool
    env: dict[str, str] = Field(default_factory=dict)
    redacted: list[str] = Field(default_factory=list)
    reason: str = ""
