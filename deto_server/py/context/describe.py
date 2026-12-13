"""Plain facts about a call that needs no room.

A file read or write, or a call to a remote system, cannot be rehearsed the
way a shell command can, but a few facts are still worth telling the
decision service: where the file is, whether it already exists, which
outside system a call goes to.
"""

from pathlib import Path

from actions.models import Action


def file_lines(action: Action, cwd: str) -> list[str]:
    """Describe a file action.

    Args:
        action (Action): The call; its target is a path or a pattern.
        cwd (str): The folder the agent works in.

    Returns:
        list[str]: Sentences about the file.
    """
    verb = {"read": "Reads", "write": "Writes"}.get(action.verb, "Touches")
    path = Path(action.target)
    if cwd and not path.is_absolute():
        path = Path(cwd) / path
    lines = [f"{verb} {action.target}."]
    if cwd:
        real = path.resolve()
        inside = Path(cwd).resolve() in [real, *real.parents]
        lines.append("It is inside the project folder." if inside
                     else "It is outside the project folder.")
    if action.verb == "write" and path.exists():
        lines.append("The file already exists and would be overwritten.")
    return lines


def remote_lines(action: Action) -> list[str]:
    """Describe a call to a tool that works on a remote system.

    Args:
        action (Action): The call.

    Returns:
        list[str]: Sentences about it.
    """
    place = action.origin.removeprefix("mcp:")
    return [f"Calls {action.tool} on the {place} server, which "
            f"{action.verb}s data in a system outside this machine."]


def describe(action: Action, cwd: str) -> list[str]:
    """Describe an action by what kind of thing it works on.

    Args:
        action (Action): The call.
        cwd (str): The folder the agent works in.

    Returns:
        list[str]: Sentences about it; none for shell calls, which get
            theirs from the rehearsal, or for network calls, whose
            result is checked after they run.
    """
    if action.kind == "file":
        return file_lines(action, cwd)
    if action.kind == "remote":
        return remote_lines(action)
    return []
