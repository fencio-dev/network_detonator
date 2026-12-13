"""The fact agent's request and answer, as the detonator server sends them.

The server keeps its own copy (deto_server/py/facts/models.py); the JSON on
the wire is the contract, so each side can be deployed alone.
"""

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
    """What the fact agent sends back.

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
