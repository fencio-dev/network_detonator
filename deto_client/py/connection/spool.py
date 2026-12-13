"""A local record of calls that could not be judged.

If the detonator server cannot be reached, the call goes ahead and is
written here. The next time the server answers, the spool is sent to it, so
every call ends up in the ledger, marked "not judged".
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from pathlib import Path

from connection.models import AgentCall, Json


FLUSH_AT_ONCE = 20


class Spool:
    """An append-only file of unjudged calls."""

    def __init__(self, path: Path) -> None:
        """Keep the file's location.

        Args:
            path (Path): The spool file.
        """
        self._path = path

    def add(self, call: AgentCall, error: str) -> None:
        """Record a call that could not be judged.

        Args:
            call (AgentCall): The call.
            error (str): Why the server could not be reached.

        Returns:
            None.
        """
        record = {
            "stage": "unjudged", "tool": call.tool, "input": call.input,
            "session": call.session, "tool_use": call.tool_use,
            "cwd": call.cwd, "project": call.project,
            "mode": call.mode, "at": time.time(), "error": error[:200]}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # it holds what was to be written to files: owner only
            fd = os.open(self._path, os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                         0o600)
            with os.fdopen(fd, "a") as handle:
                os.fchmod(fd, 0o600)
                handle.write(json.dumps(record) + "\n")
        except OSError:
            pass

    def flush(self, send: Callable[[Json], object]) -> None:
        """Send every spooled call, keeping any that fail.

        Args:
            send (Callable[[Json], object]): Posts one record to the server
                and raises OSError or ValueError on failure.

        Returns:
            None.
        """
        try:
            lines = self._path.read_text().splitlines()
        except OSError:
            return
        # only a few at a time: this runs inside a hook, and a long outage
        # must not make the agent's next tool call wait
        kept = lines[FLUSH_AT_ONCE:]
        for line in lines[:FLUSH_AT_ONCE]:
            try:
                send(json.loads(line))
            except (OSError, ValueError):
                kept.append(line)
        try:
            if kept:
                self._path.write_text("\n".join(kept) + "\n")
            else:
                self._path.unlink()
        except OSError:
            pass
