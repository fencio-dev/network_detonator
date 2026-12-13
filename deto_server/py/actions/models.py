"""What a tool call is, whatever tool made it."""

from typing import Literal

from pydantic import BaseModel, JsonValue

Kind = Literal["shell", "file", "network", "remote", "unknown"]
Verb = Literal["read", "write", "execute"]
ToolInput = dict[str, JsonValue]


class Action(BaseModel):
    """One tool call, described the same way for every tool.

    Fields:
        tool: The tool's own name, such as Bash or mcp__github__get_issue.
        origin: builtin, or mcp:<server> for a tool from an MCP server.
        kind: What it works on: shell, file, network, remote or unknown.
        verb: What it does: read, write or execute.
        target: The command, path, address or search text.
        payload: What it would write or send, cut to a safe length.
    """

    tool: str
    origin: str = "builtin"
    kind: Kind = "unknown"
    verb: Verb = "execute"
    target: str = ""
    payload: str = ""


class CatalogEntry(BaseModel):
    """One line of the tool catalog: how to describe a family of tools.

    Fields:
        tool: A regular expression matched against the tool name.
        kind: What the tools work on.
        verb: What they do.
        target: Input field names to read the target from, comma
            separated; the first one present wins. Empty means the tool
            name is the target and the whole input is the payload.
        payload: The input field holding what is written or sent.
    """

    tool: str
    kind: Kind
    verb: Verb
    target: str = ""
    payload: str = ""
