"""Spot files a command needs that the practice copy does not have.

Two signals: paths written in the command, and paths the room saw the
command try to open. A path counts only when it really exists in the
project and the copy left it out.
"""

import shlex
from pathlib import Path

from room.models import Effect
from snapshot.rules import SKIP_DIRS

READS = {"file_read", "file_list", "file_chmod"}
MAX_WANTED = 50


def words(command: str) -> list[str]:
    """Split a command into the words that could be paths.

    Args:
        command (str): The command.

    Returns:
        list[str]: Its words, with option names and shell signs removed.
    """
    try:
        parts = shlex.split(command, comments=True)
    except ValueError:
        parts = command.split()
    out = []
    for part in parts:
        text = part.split("=", 1)[-1].lstrip("<>@").rstrip(";|&")
        if text and not text.startswith("-") and len(text) < 500:
            out.append(text)
    return out


def left_out(path: Path, root: Path, have: set[str]) -> str:
    """Say whether an existing path is missing from the copy.

    Args:
        path (Path): An absolute path.
        root (Path): The project folder.
        have (set[str]): Relative paths the copy holds.

    Returns:
        str: The path relative to the project, or an empty string when it
            is outside it, does not exist, or is already in the copy.
    """
    try:
        real = path.resolve()
        if root not in real.parents or not real.exists():
            return ""
    except OSError:
        return ""
    relative = real.relative_to(root).as_posix()
    if real.is_file():
        return "" if relative in have else relative
    skipped = any(part in SKIP_DIRS for part in Path(relative).parts)
    filled = any(name.startswith(relative + "/") for name in have)
    return relative if skipped and not filled else ""


def named(command: str, root: Path, workdir: str,
          have: set[str]) -> list[str]:
    """Find left-out files the command names.

    Args:
        command (str): The command.
        root (Path): The project folder.
        workdir (str): The folder it runs in, relative to the project.
        have (set[str]): Relative paths the copy holds.

    Returns:
        list[str]: Relative paths to add.
    """
    found = []
    for word in words(command):
        path = Path(word) if word.startswith("/") else root / workdir / word
        relative = left_out(path, root, have)
        if relative:
            found.append(relative)
    return list(dict.fromkeys(found))[:MAX_WANTED]


def opened(effects: list[Effect], root: Path, have: set[str]) -> list[str]:
    """Find left-out files the command tried to open in the room.

    Args:
        effects (list[Effect]): What the room saw, with real paths.
        root (Path): The project folder.
        have (set[str]): Relative paths the copy holds.

    Returns:
        list[str]: Relative paths to add.
    """
    found = [left_out(Path(e.path), root, have) for e in effects
             if e.kind in READS and e.path.startswith("/")]
    return list(dict.fromkeys(p for p in found if p))[:MAX_WANTED]
