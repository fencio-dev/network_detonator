"""Models of the ledger: what is reported, what is kept, what is written.

A trace file holds one JSON object per line. Every line has the fields of
Line; `type` says which of the shapes below it is.
"""

from typing import Literal

from pydantic import BaseModel, Field

from actions.models import ToolInput
from connectors.models import CheckStage, ConnectorAnswer, Decision
from room.models import Profile, Rehearsal

SCHEMA = 1
Identity = Literal["A", "U"]
Status = Literal["allowed", "approved", "held", "unconfirmed", "not_judged"]
Stage = Literal["prompted", "executed", "unjudged"]


class Report(BaseModel):
    """A fact about a call, reported by the agent's hooks after the verdict.

    Fields:
        stage: prompted (a person was shown a permission prompt), executed
            (the call ran) or unjudged (the call ran without being judged,
            because the detonator could not be reached).
        tool: The tool's name.
        input: The tool's input, exactly as the agent sent it.
        session: The agent session.
        cwd: The folder the agent works in.
        project: The folder name of the agent's own transcript.
        tool_use: The agent's id for the call, when the event carries one.
        mode: The agent's permission mode, for executed events.
        failed: Whether the call ran and failed.
        at: When it happened, in epoch seconds; set for unjudged calls
            that were recorded locally and sent later.
        error: Why the call was not judged, for unjudged events.
        result: What a web call gave the agent, for executed events. It
            is checked, and only its size and hash are recorded.
    """

    stage: Stage
    tool: str
    input: ToolInput
    session: str = ""
    cwd: str = ""
    project: str = ""
    tool_use: str = ""
    mode: str = ""
    failed: bool = False
    at: float = 0.0
    error: str = ""
    result: str = ""


class Entry(BaseModel):
    """What is held in memory about a call, to match later reports to it.

    Fields:
        call: The id of the judged call; empty for an unjudged call.
        tool_use: The agent's id for the call.
        session: The agent session.
        cwd: The folder the call worked in.
        tool: The tool's name.
        key: A hash of the whole tool input.
        decision: ALLOW or HOLD; None when the call was not judged.
        judged_at: When the call was judged, in epoch seconds.
        prompted: Whether a person was shown a permission prompt.
        executed: Whether the call ran.
        mode: The permission mode it ran under.
    """

    call: str = ""
    tool_use: str = ""
    session: str = ""
    cwd: str = ""
    tool: str
    key: str
    decision: Decision | None = None
    judged_at: float
    prompted: bool = False
    executed: bool = False
    mode: str = ""


class Tag(BaseModel):
    """Who a call is attributed to, and how sure we are.

    Fields:
        identity: A (the agent) or U (the user approved a held call).
        status: allowed, approved, held, unconfirmed or not_judged.
    """

    identity: Identity
    status: Status


class ActionLine(BaseModel):
    """What the call asked to do, cut to a safe size.

    Fields:
        origin: builtin, or mcp:<server>.
        kind: shell, file, network, remote or unknown.
        verb: read, write or execute.
        target: The command, path, address or search text.
        payload: What would be written or sent; empty for secret files.
        truncated: Whether target or payload was cut.
    """

    origin: str
    kind: str
    verb: str
    target: str
    payload: str = ""
    truncated: bool = False


class WebTrace(BaseModel):
    """What was checked for a web call. The content itself is not stored.

    Fields:
        pages: The addresses fetched by the detonator, for a raw check.
        content_chars: How long the checked content was.
        content_sha256: Its hash.
    """

    pages: list[str] = Field(default_factory=list)
    content_chars: int = 0
    content_sha256: str = ""


class Timings(BaseModel):
    """How long judging took, in milliseconds.

    Fields:
        total_ms: The whole call.
        context_ms: Collecting context (room, gateway, facts).
        connectors_ms: Asking the connectors.
    """

    total_ms: int = 0
    context_ms: int = 0
    connectors_ms: int = 0


class Line(BaseModel):
    """The fields every trace line has.

    Fields:
        v: The version of this format.
        type: call, prompted, executed or unjudged.
        ts: When, as an ISO 8601 time in UTC.
        sessionId: The agent session (spelled as Claude Code spells it).
        cwd: The folder the agent works in.
        tool: The tool's name.
        tool_use_id: The agent's id for the call.
        call: The detonator's id for the call.
        tag: Who the call is attributed to after this line; None when the
            line matches no judged call.
    """

    v: int = SCHEMA
    type: str
    ts: str
    sessionId: str = ""
    cwd: str = ""
    tool: str = ""
    tool_use_id: str = ""
    call: str = ""
    tag: Tag | None = None


class Judgement(BaseModel):
    """Everything the pipeline knows about one judged call.

    Fields:
        user: Who the agent works for.
        action: What the call asked to do.
        input_sha256: A hash of the whole tool input.
        profile: The caller's rights: sudo, and variable names.
        rehearsal: What the room did and saw; None for calls with no room.
        context: The facts given to the connectors, as sentences.
        history: How many earlier calls of the session were given.
        connectors: What each consulted connector answered.
        decision: ALLOW or HOLD.
        reason: Why.
        timings: How long it took.
    """

    user: str
    action: ActionLine
    input_sha256: str
    profile: Profile
    rehearsal: Rehearsal | None = None
    context: list[str] = Field(default_factory=list)
    history: int = 0
    connectors: list[ConnectorAnswer] = Field(default_factory=list)
    decision: Decision
    reason: str
    timings: Timings = Field(default_factory=Timings)


class CallLine(Line, Judgement):
    """A judged call."""


class ReportLine(Line):
    """A person was prompted, or the call ran.

    Fields:
        mode: The permission mode.
        failed: Whether the call failed.
    """

    mode: str = ""
    failed: bool = False


class Checked(BaseModel):
    """What the check of a web result found.

    Fields:
        stage: after (the agent's copy) or raw (fetched by the detonator).
        context: The facts given to the connectors, as sentences.
        connectors: What each consulted connector answered.
        decision: ALLOW, or HOLD which warned the person and the model.
        reason: Why.
        web: The size and hash of what was checked.
    """

    stage: CheckStage
    context: list[str] = Field(default_factory=list)
    connectors: list[ConnectorAnswer] = Field(default_factory=list)
    decision: Decision
    reason: str
    web: WebTrace = Field(default_factory=WebTrace)


class ResultLine(Line, Checked):
    """A web result was checked."""


class UnjudgedLine(Line):
    """A call that ran while the detonator could not be reached.

    Fields:
        action: What the call asked to do.
        input_sha256: A hash of the whole tool input.
        mode: The permission mode.
        error: Why it was not judged.
    """

    action: ActionLine
    input_sha256: str
    mode: str = ""
    error: str = ""
