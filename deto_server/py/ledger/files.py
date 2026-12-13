"""Where trace lines live: one JSONL file per agent session.

    <data_dir>/traces/<project>/<session id>.jsonl

This is the layout Claude Code uses for its own transcripts, with the same
project folder name and session id, so the two can be read side by side.
Folders are readable only by their owner, and so are the files: they hold
commands and paths.
"""

import json
import os
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, JsonValue

NO_PROJECT = "_no-project"
NO_SESSION = "_no-session"
Record = dict[str, JsonValue]


def project_name(cwd: str) -> str:
    """Name a project folder as Claude Code does.

    Args:
        cwd (str): The folder the agent works in.

    Returns:
        str: The path with every character that is not a letter or digit
            turned into "-".
    """
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)[-200:] or NO_PROJECT


def safe_name(text: str) -> str:
    """Make a name that arrived over HTTP safe to use as a path part.

    Args:
        text (str): The name as sent.

    Returns:
        str: The name with everything but letters, digits, "_" and "-"
            replaced, so it cannot name another folder.
    """
    return re.sub(r"[^A-Za-z0-9_-]", "-", text)[-200:]


def session_name(session: str) -> str:
    """Make a session id safe to use as a file name.

    Args:
        session (str): The session id as sent.

    Returns:
        str: The id with unsafe characters replaced.
    """
    return safe_name(session) or NO_SESSION


class TraceFiles:
    """Appends lines to the trace files and reads recent ones back."""

    def __init__(self, root: Path) -> None:
        """Set the folder that holds the traces.

        Args:
            root (Path): The traces folder; made if missing.
        """
        self.root = root
        self._by_session: dict[str, Path] = {}
        self._lock = threading.Lock()
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root.chmod(0o700)

    def path_for(self, session: str, cwd: str, project: str = "") -> Path:
        """Find the file a session's lines go in.

        A session stays in the file it started in, even if the agent later
        changes folder, or a report does not say which folder it is in.

        Args:
            session (str): The session id.
            cwd (str): The folder the agent works in.
            project (str): The agent's own transcript folder name; used in
                place of cwd when given.

        Returns:
            Path: The file.
        """
        name = session_name(session)
        folder = safe_name(project) or project_name(cwd)
        if name == NO_SESSION:
            return self.root / folder / f"{name}.jsonl"
        if name not in self._by_session:
            found = sorted(self.root.glob(f"*/{name}.jsonl"))
            self._by_session[name] = found[0] if found else (
                self.root / folder / f"{name}.jsonl")
        return self._by_session[name]

    def append(self, session: str, cwd: str, line: BaseModel,
               project: str = "") -> None:
        """Add one line to a session's file.

        Args:
            session (str): The session id.
            cwd (str): The folder the agent works in.
            line (BaseModel): The record.
            project (str): The agent's own transcript folder name.

        Returns:
            None.
        """
        with self._lock:
            path = self.path_for(session, cwd, project)
            path.parent.mkdir(exist_ok=True, mode=0o700)
            handle = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                             0o600)
            try:
                os.write(handle, (line.model_dump_json() + "\n").encode())
            finally:
                os.close(handle)

    def recent(self, seconds: float) -> Iterator[Record]:
        """Read the lines of files written to lately, oldest first.

        Args:
            seconds (float): How far back a file's last write may be.

        Yields:
            Record: One line, as parsed JSON. Broken lines are skipped.
        """
        since = time.time() - seconds
        records: list[Record] = []
        for path in self.root.glob("*/*.jsonl"):
            if path.stat().st_mtime < since:
                continue
            for text in path.read_text().splitlines():
                try:
                    records.append(json.loads(text))
                except ValueError:
                    continue
        yield from sorted(records, key=lambda r: str(r.get("ts", "")))

    def purge(self, days: int) -> int:
        """Delete trace files not written to for a number of days.

        Args:
            days (int): Days to keep; 0 keeps everything.

        Returns:
            int: How many files were deleted.
        """
        if days <= 0:
            return 0
        oldest = time.time() - days * 86400
        removed = 0
        for path in self.root.glob("*/*.jsonl"):
            if path.stat().st_mtime < oldest:
                path.unlink()
                removed += 1
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()
        return removed
