"""Describe any tool call as an Action, using the tool catalog.

The catalog is a list of patterns, first match wins. It is data, not code:
a new tool or MCP server is covered by adding a line, not by a new handler.
A tool nothing matches is described as an unknown, executing call, so it is
still recorded and still reaches the decision service.
"""

import json
import re
from functools import lru_cache
from pathlib import Path

from actions.models import Action, CatalogEntry, ToolInput

BUILTIN = Path(__file__).with_name("catalog.json")
MAX_PAYLOAD = 2000


def load_catalog(path: str = "") -> list[CatalogEntry]:
    """Read the tool catalog.

    Args:
        path (str): A catalog file; empty uses the built-in catalog.

    Returns:
        list[CatalogEntry]: The entries, in match order.
    """
    text = Path(path).read_text() if path else BUILTIN.read_text()
    return [CatalogEntry(**item) for item in json.loads(text)]


@lru_cache(maxsize=256)
def pattern(expression: str) -> re.Pattern[str]:
    """Compile a catalog pattern once.

    Args:
        expression (str): The regular expression.

    Returns:
        re.Pattern[str]: The compiled pattern.
    """
    return re.compile(expression)


def origin_of(tool: str) -> str:
    """Say where a tool comes from.

    Args:
        tool (str): The tool name.

    Returns:
        str: mcp:<server> for mcp__<server>__<tool>, otherwise builtin.
    """
    parts = tool.split("__")
    if tool.startswith("mcp__") and len(parts) >= 3:
        return f"mcp:{parts[1]}"
    return "builtin"


def text_of(value: object) -> str:
    """Turn an input value into text.

    Args:
        value (object): A JSON value from the tool input.

    Returns:
        str: The text; non-text values are written as JSON.
    """
    return value if isinstance(value, str) else json.dumps(value)


def first_field(tool_input: ToolInput, names: str) -> str:
    """Read the first of several input fields that is present.

    Args:
        tool_input (ToolInput): The tool's input.
        names (str): Field names, comma separated.

    Returns:
        str: The field's text, or an empty string.
    """
    for name in (n for n in names.split(",") if n):
        if tool_input.get(name):
            return text_of(tool_input[name])
    return ""


def normalise(tool: str, tool_input: ToolInput,
              catalog: list[CatalogEntry]) -> Action:
    """Describe one tool call.

    Args:
        tool (str): The tool name.
        tool_input (ToolInput): What the tool was asked to do.
        catalog (list[CatalogEntry]): How to describe each family of tools.

    Returns:
        Action: The call, described the same way for every tool.
    """
    whole = json.dumps(tool_input, sort_keys=True)[:MAX_PAYLOAD]
    for entry in catalog:
        if not pattern(entry.tool).search(tool):
            continue
        target = first_field(tool_input, entry.target)
        payload = first_field(tool_input, entry.payload)
        if not entry.target:
            target, payload = tool, whole
        return Action(
            tool=tool, origin=origin_of(tool), kind=entry.kind,
            verb=entry.verb, target=target,
            payload=payload[:MAX_PAYLOAD])
    return Action(tool=tool, origin=origin_of(tool), target=tool,
                  payload=whole)
