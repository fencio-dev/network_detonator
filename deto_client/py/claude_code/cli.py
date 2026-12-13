"""Connect Claude Code to the detonator: install, uninstall, status.

`make setup` runs the install; you can also run it by hand:

    python claude_code/cli.py install [--project] [--url URL] [--token T]
    python claude_code/cli.py uninstall [--project]
    python claude_code/cli.py status

By default the hook goes in ~/.claude/settings.json (every project). With
--project it goes in ./.claude/settings.json (this project only).
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from claude_code import settings  # noqa: E402
from connection.config import load_config, save_config  # noqa: E402

OFF = Path.home() / ".detonator-off"


def parser() -> argparse.ArgumentParser:
    """Describe the command line.

    Returns:
        argparse.ArgumentParser: The parser.
    """
    top = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = top.add_subparsers(dest="command", required=True)
    for name in ("install", "uninstall", "status"):
        one = sub.add_parser(name)
        if name != "status":
            one.add_argument("--project", action="store_true",
                             help="use ./.claude instead of ~/.claude")
        if name == "install":
            one.add_argument("--url", help="the detonator server's address")
            one.add_argument("--token", help="its bearer token, if any")
    return top


def policy_warning() -> list[str]:
    """Warn when an administrator's policy would ignore a user's hook.

    Returns:
        list[str]: Lines of warning; empty when there is no problem.
    """
    if not settings.hooks_only_managed():
        return []
    return ["",
            "WARNING: this machine's managed settings allow managed hooks "
            "only",
            f"({settings.managed_path()}),",
            "so Claude Code will ignore this hook. Ask your administrator "
            "to allow it."]


def install_command(project: bool, url: str | None, token: str | None,
                    cwd: Path) -> list[str]:
    """Install the hook.

    Args:
        project (bool): Install for this project only.
        url (str | None): The server's address to save, if given.
        token (str | None): The bearer token to save, if given.
        cwd (Path): The current folder.

    Returns:
        list[str]: Lines to print.
    """
    saved = {k: v for k, v in (("url", url), ("token", token)) if v}
    if saved:
        save_config(saved)
    done = settings.install(
        settings.settings_path("project" if project else "user", cwd),
        settings.hook_command())
    lines = [f"Installed the hook in {done.file}" if done.changed
             else f"The hook is already installed in {done.file}"]
    if done.backup:
        lines.append(f"Backup of the old settings: {done.backup}")
    lines.append(f"Server: {load_config().url}")
    return lines + policy_warning()


def uninstall_command(project: bool, cwd: Path) -> list[str]:
    """Remove the hook.

    Args:
        project (bool): Remove it from this project only.
        cwd (Path): The current folder.

    Returns:
        list[str]: Lines to print.
    """
    done = settings.uninstall(
        settings.settings_path("project" if project else "user", cwd))
    return [f"Removed the hook from {done.file}" if done.changed
            else f"No detonator hook found in {done.file}"]


def status_command(cwd: Path) -> list[str]:
    """Report where the hook is installed and whether the server answers.

    Args:
        cwd (Path): The current folder.

    Returns:
        list[str]: Lines to print.
    """
    lines = []
    for scope in ("user", "project"):
        file = settings.settings_path(scope, cwd)
        try:
            events = settings.installed_events(file)
        except settings.SettingsError as error:
            lines.append(f"{scope}: {error}")
            continue
        lines.append(f"{scope}: installed ({', '.join(events)})" if events
                     else f"{scope}: not installed ({file})")
    config = load_config()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        opener.open(config.url + "/health", timeout=3)
        lines.append(f"server {config.url}: up")
    except OSError:
        lines.append(f"server {config.url}: not reachable (calls would be "
                     "allowed and recorded locally)")
    if OFF.exists():
        lines.append(f"switched off: remove {OFF} to resume")
    return lines + policy_warning()


def main(argv: list[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv (list[str] | None): The arguments; the process's own if None.

    Returns:
        int: The exit code.
    """
    args = parser().parse_args(argv)
    cwd = Path.cwd()
    try:
        if args.command == "install":
            lines = install_command(args.project, args.url, args.token, cwd)
        elif args.command == "uninstall":
            lines = uninstall_command(args.project, cwd)
        else:
            lines = status_command(cwd)
    except settings.SettingsError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
