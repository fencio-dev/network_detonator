"""What every agent integration sends to the detonator server and reads
back. Standard library only, so an integration can run anywhere."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

Json = dict[str, Any]


@dataclass(frozen=True)
class AgentCall:
    """One tool call, as an agent's hook sees it.

    Attributes:
        tool: The tool's name.
        input: What the tool was asked to do, as the agent sent it.
        session: The agent session.
        tool_use: The agent's id for the call.
        cwd: The folder the agent works in.
        mode: The agent's permission mode, when it has one.
        project: The folder name the agent keeps this session's own
            transcript in, so the detonator's trace can use the same one.
        project_dir: The agent's project folder, if it has one.
    """

    tool: str
    input: Json = field(default_factory=dict)
    session: str = ""
    tool_use: str = ""
    cwd: str = ""
    mode: str = ""
    project: str = ""
    project_dir: str = ""


@dataclass(frozen=True)
class Verdict:
    """The server's answer to a judged call.

    Attributes:
        decision: ALLOW or HOLD.
        reason: Why.
        call: The id of the judged call.
        notices: Warnings about earlier web results, to show the person and
            give the model.
    """

    decision: str
    reason: str = ""
    call: str = ""
    notices: list[str] = field(default_factory=list)
