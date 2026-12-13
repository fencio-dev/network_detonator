"""Detectors: how the detonator knows what a rehearsal could not know.

Each need comes from one concrete signal in the command or its output. The
command never decides what is asked for.
"""

import re
from pathlib import Path

from pydantic import BaseModel

from room.models import Need

COMPOSE_RUN = re.compile(
    r"^\s*docker[- ]compose\s+run\s+(?:--?\S+\s+)*([\w.-]+)\s+(.+)$"
)
ENV_REFS = (
    re.compile(r"os\.environ\[\s*['\"](\w+)['\"]\s*\]"),
    re.compile(r"os\.environ\.get\(\s*['\"](\w+)['\"]"),
    re.compile(r"os\.getenv\(\s*['\"](\w+)['\"]"),
    re.compile(r"\$\{?([A-Z][A-Z0-9_]{2,})\}?"),
)
KEY_ERROR = re.compile(r"KeyError: '(\w+)'")
SCRIPT = re.compile(r"[\w./-]+\.(?:py|sh)\b")
BASE_ENV = {"PATH", "HOME", "TMPDIR", "LANG", "PWD", "USER", "SHELL"}


class ComposeRun(BaseModel):
    """A command that runs something inside a compose service.

    Fields:
        service: The compose service.
        inner: The command run inside it.
    """

    service: str
    inner: str


def parse_compose_run(command: str) -> ComposeRun | None:
    """Spot a command that hands over to a docker compose service.

    A room has no Docker, so the inner command is rehearsed instead, under
    the environment the service is known to have.

    Args:
        command (str): The command.

    Returns:
        ComposeRun | None: The service and inner command, or None.
    """
    match = COMPOSE_RUN.match(command)
    if not match:
        return None
    return ComposeRun(service=match.group(1), inner=match.group(2).strip())


def env_refs(command: str, folder: Path) -> list[str]:
    """List the variables a command and the scripts it names read.

    Args:
        command (str): The command.
        folder (Path): The folder holding the scripts it names.

    Returns:
        list[str]: Variable names, in the order first seen.
    """
    text = command
    for name in SCRIPT.findall(command):
        path = folder / name
        if path.is_file():
            text += "\n" + path.read_text(errors="ignore")
    found: list[str] = []
    for pattern in ENV_REFS:
        for name in pattern.findall(text):
            if name not in found:
                found.append(name)
    return found


def find_needs(command: str, plan: ComposeRun | None, known: set[str],
               env: dict[str, str], folder: Path,
               stderr: str) -> list[Need]:
    """Collect what the rehearsal could not know.

    Args:
        command (str): The command the agent is about to run.
        plan (ComposeRun | None): The compose hand-over, if there is one.
        known (set[str]): Needs already answered, as kind:key.
        env (dict[str, str]): Variables the room already has.
        folder (Path): The project folder the rehearsal ran in.
        stderr (str): The rehearsal's error output.

    Returns:
        list[Need]: The needs, with a compose hand-over first.
    """
    out: list[Need] = []
    if plan and f"compose_env:{plan.service}" not in known:
        out.append(Need(
            kind="compose_env", key=plan.service,
            why="command runs inside a compose service the room cannot see"))
        return out
    inner = plan.inner if plan else command
    names = env_refs(inner, folder) + KEY_ERROR.findall(stderr)
    for name in dict.fromkeys(names):
        if name in BASE_ENV or name in env or f"env_var:{name}" in known:
            continue
        out.append(Need(
            kind="env_var", key=name,
            why="read by the command, not set in the room"))
    return out
