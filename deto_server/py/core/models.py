"""Request and answer of judging one tool call."""

from typing import Literal

from pydantic import BaseModel, Field

from actions.models import ToolInput
from connectors.models import ConnectorAnswer, SeenEffect
from room.models import Profile


class JudgeRequest(BaseModel):
    """A tool call the agent is about to make, sent for a verdict.

    Fields:
        tool: The tool's name, such as Bash, Read or mcp__db__query.
        input: What the tool was asked to do, as the agent sent it.
        user: Who the agent works for.
        cwd: The folder the call works in.
        session: The agent session.
        project: The folder name of the agent's own transcript; the trace
            uses the same name. Empty means it is made from cwd.
        project_dir: The agent's project folder; the practice copy is made
            of it, even when the command runs in a subfolder.
        tool_use: The agent's id for this call, so later reports about it
            can be matched to the verdict.
        alias: How the agent sees the project folder, such as /workspace,
            so paths in its commands can be followed in the room.
        profile: The caller's rights, which the room copies.
    """

    tool: str
    input: ToolInput = Field(default_factory=dict)
    user: str = "local"
    cwd: str = ""
    session: str = ""
    project: str = ""
    project_dir: str = ""
    tool_use: str = ""
    alias: str = ""
    profile: Profile = Field(default_factory=Profile)
    observe_only: bool = False


class Verdict(BaseModel):
    """What the detonator says about one call.

    Fields:
        decision: ALLOW, or HOLD for a person to decide.
        reason: Why.
        call: The id of this judged call.
        external: What each consulted connector said.
        notices: Warnings about earlier web results, to show the person and
            give the model.
        context: Facts found out about the call, as plain sentences,
            including what could not be found out.
        effects: What the rehearsal showed the command doing.
    """

    decision: Literal["ALLOW", "HOLD"]
    reason: str
    call: str
    context: list[str] = Field(default_factory=list)
    effects: list[SeenEffect] = Field(default_factory=list)
    external: list[ConnectorAnswer] = Field(default_factory=list)
    notices: list[str] = Field(default_factory=list)


class ReportAck(BaseModel):
    """The answer to a report.

    Fields:
        matched: Whether the report matched a judged call.
        notices: Warnings about web results, to show the person and give
            the model.
    """

    matched: bool
    notices: list[str] = Field(default_factory=list)
