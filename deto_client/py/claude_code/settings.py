"""Put the detonator hook into Claude Code's settings, and take it out.

Install merges four hook entries into a settings file and touches nothing
else: other hooks and other settings stay as they were, and a backup is
written first. Entries are recognised as ours by their command, so
installing twice adds nothing and uninstalling removes only ours.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

EVENTS = ["SessionStart", "PreToolUse", "PermissionRequest",
          "PostToolUse", "PostToolUseFailure"]
HOOK = Path(__file__).resolve().with_name("hook.py")
Json = dict[str, Any]


class SettingsError(Exception):
    """A settings file could not be read, so nothing was changed."""


@dataclass(frozen=True)
class Change:
    """What an install or uninstall did.

    Attributes:
        file: The settings file.
        changed: Whether the file was changed.
        backup: The backup of the old file; empty when there was none.
    """

    file: Path
    changed: bool
    backup: str = ""


def hook_command(python: str = sys.executable, hook: Path = HOOK) -> str:
    """Write the command Claude Code runs for every event.

    Args:
        python (str): The Python that runs the hook.
        hook (Path): The hook script.

    Returns:
        str: The command.
    """
    return f'"{python}" "{hook}"'


def is_ours(command: str | None) -> bool:
    """Say whether a hook command is the detonator's.

    Args:
        command (str | None): A hook command from a settings file.

    Returns:
        bool: True when it runs claude_code/hook.py.
    """
    text = (command or "").rstrip('" ')
    return text.endswith("claude_code/hook.py") or text.endswith(
        "claude_code\\hook.py")


def settings_path(scope: str, cwd: Path, home: Path | None = None) -> Path:
    """Find a settings file.

    Args:
        scope (str): user (~/.claude) or project (./.claude).
        cwd (Path): The project folder.
        home (Path | None): The user's home folder; the real one if None.

    Returns:
        Path: The file's path.
    """
    base = cwd if scope == "project" else (home or Path.home())
    return base / ".claude" / "settings.json"


def without_ours(entries: list[Json] | None) -> list[Json]:
    """Drop our entries from a list of hook entries.

    Args:
        entries (list | None): The entries for one event.

    Returns:
        list: The entries without ours; an entry whose hooks were all ours
            is dropped.
    """
    kept = []
    for entry in entries or []:
        hooks = [h for h in entry.get("hooks", [])
                 if not is_ours(h.get("command"))]
        if hooks:
            kept.append({**entry, "hooks": hooks})
    return kept


def add_hooks(settings: Json, command: str) -> Json:
    """Add our hook to every event, once.

    Args:
        settings (Json): A settings object.
        command (str): The hook command.

    Returns:
        Json: New settings with our entries added.
    """
    hooks = dict(settings.get("hooks") or {})
    for event in EVENTS:
        hooks[event] = [*without_ours(hooks.get(event)), {
            "matcher": ".*", "hooks": [{"type": "command",
                                        "command": command}]}]
    return {**settings, "hooks": hooks}


def remove_hooks(settings: Json) -> Json:
    """Remove our hook from every event.

    Args:
        settings (Json): A settings object.

    Returns:
        Json: New settings without our entries; events left empty are
            removed, and so is "hooks" itself when nothing remains.
    """
    hooks = {}
    for event, entries in (settings.get("hooks") or {}).items():
        kept = without_ours(entries)
        if kept:
            hooks[event] = kept
    out = {k: v for k, v in settings.items() if k != "hooks"}
    return {**out, "hooks": hooks} if hooks else out


def read_settings(file: Path) -> Json:
    """Read a settings file.

    Args:
        file (Path): The file.

    Returns:
        Json: The settings; empty when the file does not exist.

    Raises:
        SettingsError: When the file exists but is not valid JSON, so it
            is never overwritten.
    """
    if not file.exists():
        return {}
    try:
        settings: Json = json.loads(file.read_text())
        return settings
    except ValueError as error:
        raise SettingsError(f"{file} is not valid JSON; fix it first, "
                            "nothing was changed") from error


def write_settings(file: Path, settings: Json) -> str:
    """Write a settings file, keeping a backup of what was there.

    Args:
        file (Path): The file.
        settings (Json): The new settings.

    Returns:
        str: The backup's path, or an empty string if the file was new.
    """
    backup = ""
    if file.exists():
        backup = f"{file}.detonator-backup"
        shutil.copyfile(file, backup)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(settings, indent=2) + "\n")
    return backup


def install(file: Path, command: str) -> Change:
    """Install the hook.

    Args:
        file (Path): The settings file.
        command (str): The hook command.

    Returns:
        Change: What was done.
    """
    before = read_settings(file)
    after = add_hooks(before, command)
    if before == after:
        return Change(file, False)
    return Change(file, True, write_settings(file, after))


def uninstall(file: Path) -> Change:
    """Remove the hook.

    Args:
        file (Path): The settings file.

    Returns:
        Change: What was done.
    """
    before = read_settings(file)
    after = remove_hooks(before)
    if before == after:
        return Change(file, False)
    return Change(file, True, write_settings(file, after))


def installed_events(file: Path) -> list[str]:
    """Say which events run our hook.

    Args:
        file (Path): The settings file.

    Returns:
        list[str]: The events that run our hook; empty when none do.
    """
    hooks = read_settings(file).get("hooks") or {}
    return [e for e in EVENTS if any(
        is_ours(h.get("command")) for entry in hooks.get(e, [])
        for h in entry.get("hooks", []))]


def managed_path(platform: str = sys.platform) -> Path:
    """Find the managed settings file an administrator may have set up.

    Args:
        platform (str): The operating system, as sys.platform.

    Returns:
        Path: The file's path on that system.
    """
    if platform == "darwin":
        return Path("/Library/Application Support/ClaudeCode/"
                    "managed-settings.json")
    if platform == "win32":
        return Path("C:/Program Files/ClaudeCode/managed-settings.json")
    return Path("/etc/claude-code/managed-settings.json")


def hooks_only_managed(file: Path | None = None) -> bool:
    """Say whether an administrator only allows managed hooks, which would
    make a hook the user installs be ignored.

    Args:
        file (Path | None): The managed settings file; this system's if
            None.

    Returns:
        bool: True when the managed settings say so.
    """
    try:
        policy = json.loads((file or managed_path()).read_text())
    except (OSError, ValueError):
        return False
    return policy.get("allowManagedHooksOnly") is True
