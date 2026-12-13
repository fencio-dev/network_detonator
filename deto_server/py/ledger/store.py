"""The ledger: write every call and what happened to it to the trace files.

It keeps just enough in memory to tell which call a later report is about.
After a restart that memory is rebuilt from the recently written files.
Reports are matched by the agent's tool id when there is one, otherwise by
session, tool and a hash of the whole input, oldest first, within a time
window.
"""

import hashlib
import json
import threading
import time
from collections import deque
from datetime import datetime, timezone

from actions.models import ToolInput
from ledger.files import Record, TraceFiles
from ledger.models import (ActionLine, CallLine, Checked, Entry, Judgement,
                           Report, ReportLine, ResultLine, UnjudgedLine)
from ledger.tags import tag_for

WINDOW_S = 600.0
MAX_ENTRIES = 5000


def input_key(tool_input: ToolInput) -> str:
    """Hash a tool input so the same call is recognised later.

    Args:
        tool_input (ToolInput): The tool's input.

    Returns:
        str: A hex digest of the whole input.
    """
    text = json.dumps(tool_input, sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def stamp(at: float) -> str:
    """Write a time the way trace lines carry it.

    Args:
        at (float): Epoch seconds.

    Returns:
        str: ISO 8601 in UTC, to the millisecond.
    """
    moment = datetime.fromtimestamp(at, timezone.utc)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class Ledger:
    """Records calls and matches the reports about them."""

    def __init__(self, files: TraceFiles | None = None) -> None:
        """Start empty, or pick up the recent calls from the files.

        Args:
            files (TraceFiles | None): Where to write; None keeps nothing
                on disk.
        """
        self._files = files
        self._entries: deque[Entry] = deque(maxlen=MAX_ENTRIES)
        self._lock = threading.Lock()
        if files is not None:
            for record in files.recent(WINDOW_S):
                self._recall(record)

    def _recall(self, record: Record) -> None:
        """Rebuild the memory of one call from a line written earlier.

        Args:
            record (Record): A trace line.

        Returns:
            None.
        """
        kind = record.get("type")
        try:
            if kind == "call":
                at = datetime.fromisoformat(
                    str(record["ts"]).replace("Z", "+00:00")).timestamp()
                self._entries.append(Entry.model_validate({
                    "call": record["call"],
                    "tool_use": record["tool_use_id"],
                    "session": record["sessionId"], "cwd": record["cwd"],
                    "tool": record["tool"], "key": record["input_sha256"],
                    "decision": record["decision"], "judged_at": at}))
            elif kind in ("prompted", "executed"):
                for entry in self._entries:
                    if entry.call == record.get("call"):
                        if kind == "prompted":
                            entry.prompted = True
                        else:
                            entry.executed = True
                            entry.mode = str(record.get("mode", ""))
        except (KeyError, ValueError):
            return

    def judged(self, call: str, tool: str, session: str, cwd: str,
               tool_use: str, judgement: Judgement,
               project: str = "") -> Entry:
        """Record a freshly judged call.

        Args:
            call (str): The id of the judged call.
            tool (str): The tool's name.
            session (str): The agent session.
            cwd (str): The folder the agent works in.
            tool_use (str): The agent's id for the call.
            judgement (Judgement): Everything known about the call.
            project (str): The agent's own transcript folder name.

        Returns:
            Entry: What is now remembered about it.
        """
        now = time.time()
        entry = Entry(
            call=call, tool_use=tool_use, session=session, cwd=cwd,
            tool=tool, key=judgement.input_sha256,
            decision=judgement.decision, judged_at=now)
        line = CallLine(
            type="call", ts=stamp(now), sessionId=session, cwd=cwd,
            tool=tool, tool_use_id=tool_use, call=call,
            tag=tag_for(entry), **dict(judgement))
        with self._lock:
            self._entries.append(entry)
            if self._files is not None:
                self._files.append(session, cwd, line, project)
        return entry

    def checked(self, report: Report, call: str, found: Checked) -> None:
        """Record the check of a web result. It does not change who the
        call is attributed to.

        Args:
            report (Report): The hook's report the check came from.
            call (str): The id of the judged call; empty if unknown.
            found (Checked): What the check found.

        Returns:
            None.
        """
        line = ResultLine(
            type="result", ts=stamp(time.time()), sessionId=report.session,
            cwd=report.cwd, tool=report.tool, tool_use_id=report.tool_use,
            call=call, **dict(found))
        with self._lock:
            if self._files is not None:
                self._files.append(report.session, report.cwd, line,
                                   report.project)

    def _find(self, report: Report) -> Entry | None:
        """Find the call a report is about.

        Args:
            report (Report): A prompted or executed report.

        Returns:
            Entry | None: The matching entry, oldest first.
        """
        if report.tool_use:
            for entry in self._entries:
                if entry.tool_use == report.tool_use:
                    return entry
        flag = report.stage
        key, now = input_key(report.input), time.time()
        for entry in self._entries:
            if (entry.decision is not None and not getattr(entry, flag)
                    and (flag != "prompted" or entry.decision == "HOLD")
                    and entry.session == report.session
                    and entry.tool == report.tool and entry.key == key
                    and now - entry.judged_at < WINDOW_S):
                return entry
        return None

    def report(self, report: Report, action: ActionLine) -> Entry | None:
        """Record what a hook saw happen to a call.

        A report that matches no call is still written, with no tag.

        Args:
            report (Report): The report.
            action (ActionLine): The call described, for unjudged reports.

        Returns:
            Entry | None: The entry it changed or added, if any.
        """
        at = report.at or time.time()
        with self._lock:
            line: ReportLine | UnjudgedLine
            entry: Entry | None
            if report.stage == "unjudged":
                entry = added = Entry(
                    tool_use=report.tool_use, session=report.session,
                    cwd=report.cwd, tool=report.tool,
                    key=input_key(report.input), judged_at=at,
                    executed=True, mode=report.mode)
                self._entries.append(added)
                line = UnjudgedLine(
                    type="unjudged", ts=stamp(at), action=action,
                    input_sha256=added.key, mode=report.mode,
                    error=report.error)
            else:
                entry = self._find(report)
                if entry is not None and report.stage == "prompted":
                    entry.prompted = True
                elif entry is not None:
                    entry.executed, entry.mode = True, report.mode
                line = ReportLine(
                    type=report.stage, ts=stamp(at), mode=report.mode,
                    failed=report.failed)
            line.sessionId, line.tool = report.session, report.tool
            line.cwd = report.cwd or (entry.cwd if entry else "")
            line.tool_use_id = report.tool_use or (
                entry.tool_use if entry else "")
            if entry is not None:
                line.call, line.tag = entry.call, tag_for(entry)
            if self._files is not None:
                self._files.append(line.sessionId, line.cwd, line,
                                   report.project)
        return entry

    def entries(self) -> list[Entry]:
        """List the calls currently remembered, oldest first.

        Returns:
            list[Entry]: The entries.
        """
        with self._lock:
            return list(self._entries)
