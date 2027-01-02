"""The connector contract: what the detonator sends out and takes back.

A connector is a link to an external source: a model, a policy service, a
SIEM. After a call is rehearsed, the detonator sends each connector one
Evidence document and takes back one ConnectorAnswer. The source needs to
know nothing about the detonator's insides, only this format.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

from actions.models import Kind, Verb
from room.models import HttpEffect

FORMAT = "detonator.evidence/v1"
Decision = Literal["ALLOW", "HOLD"]
CheckStage = Literal["after", "raw"]
Stage = Literal["before", "after", "raw"]


class SeenEffect(BaseModel):
    """One thing the rehearsal showed the command doing.

    Fields:
        kind: file_read, file_write, file_delete, net_send, net_fetch ...
        target: The path or host it was aimed at.
        local_data: Whether it carried data planted in the room.
        http: Decrypted HTTP request metadata when captured by TraceSink.
    """

    kind: str
    target: str = ""
    local_data: bool = False
    http: HttpEffect | None = None


class RehearsalResult(BaseModel):
    """What the room reported.

    Fields:
        ran: Whether a rehearsal was run at all.
        rehearsed: The command as it was run in the room.
        exit: Its exit code.
        duration_ms: How long the rehearsal took.
        effects: What the command tried to do.
        stderr_tail: The end of its error output.
    """

    ran: bool = False
    rehearsed: str = ""
    exit: int = 0
    duration_ms: int = 0
    effects: list[SeenEffect] = Field(default_factory=list)
    stderr_tail: str = ""


class Evidence(BaseModel):
    """Everything the detonator sends to an external source for one call.

    Fields:
        format: The version of this format.
        call: The id of the judged call.
        user: Who the agent works for.
        session: The agent session.
        tool: The tool's own name.
        kind: shell, file, network, remote or unknown.
        verb: read, write or execute.
        target: The command, path, address or search text.
        payload: What would be written or sent.
        cwd: The folder the call works in.
        rehearsal: The room's report.
        history: Earlier calls in this session that were let through.
        context: Facts the detonator found out, as plain sentences,
            including what it could not find out.
        stage: before (the call has not run), after (result is what the
            agent was given) or raw (result is the page as the detonator
            fetched it). Only web calls are sent after and raw.
        result: The content being checked, for after and raw.
    """

    format: str = FORMAT
    call: str
    user: str = ""
    session: str = ""
    tool: str
    kind: Kind
    verb: Verb
    target: str
    payload: str = ""
    cwd: str = ""
    rehearsal: RehearsalResult = Field(default_factory=RehearsalResult)
    history: list[str] = Field(default_factory=list)
    context: list[str] = Field(default_factory=list)
    stage: Stage = "before"
    result: str = ""


class ConnectorAnswer(BaseModel):
    """What an external source says about one call.

    Fields:
        source: The connector's name. A decision service need not send it:
            the server sets it from the connector's configuration.
        role: decider (its answer decides) or observer (logged only).
        decision: ALLOW or HOLD. A source that answers DENY is read as HOLD.
        reasons: Plain-language reasons.
        scores: Scores by rule, when the source gives them.
        error: Whether the source could not be reached or understood.
        ms: How long the source took.
    """

    source: str = ""
    role: Literal["decider", "observer"] = "observer"
    decision: Decision = "ALLOW"
    reasons: list[str] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    error: bool = False
    ms: int = 0

    @field_validator("decision", mode="before")
    @classmethod
    def deny_is_hold(cls, value: object) -> object:
        """Read a DENY from an outside source as HOLD.

        The detonator never blocks; the strictest thing it can do is hand
        the call to a person.

        Args:
            value (object): The decision as sent.

        Returns:
            object: HOLD for DENY, otherwise the value unchanged.
        """
        return "HOLD" if str(value).upper() == "DENY" else value


class ConnectorConfig(BaseModel):
    """How one connector is set up.

    Fields:
        name: A short name, written with its answers.
        kind: How to talk to the source. Only webhook exists today.
        url: Where to send the evidence.
        token: A bearer token for the source, if it wants one.
        role: decider or observer. Only deciders can cause a HOLD.
        scope: all (every call) or rehearsed (only rehearsed calls).
        timeout_s: How long to wait for the source.
        on_error: What an unreachable decider counts as: allow (record it
            and carry on) or hold.
        enabled: Switch a connector off without removing it.
    """

    name: str
    kind: Literal["webhook"] = "webhook"
    url: str
    token: str = ""
    role: Literal["decider", "observer"] = "observer"
    scope: Literal["all", "rehearsed"] = "all"
    timeout_s: float = 10.0
    on_error: Literal["allow", "hold"] = "allow"
    enabled: bool = True
