"""The client every agent integration uses to talk to the server.

An integration (the Claude Code hook, or one for another agent) turns its
agent's events into AgentCall values and uses two methods:

    prepare(call)        get ready when a session opens
    judge(call)          ask for a verdict before the call runs
    report(stage, call)  say what happened after (prompted, executed)

Both can come back with notices: warnings about a web result, which the
integration shows the person and gives the model.

If the server cannot be reached, judge returns None: the integration lets
the call go ahead, and the call is recorded locally and sent later.
"""

from __future__ import annotations

import getpass
import json
import urllib.request

from connection.config import Config
from connection.models import AgentCall, Json, Verdict
from connection.profile import caller_profile
from connection.spool import Spool

REPORT_TIMEOUT_S = 10


class DetonatorClient:
    """Talks to one detonator server."""

    def __init__(self, config: Config) -> None:
        """Set where the server is and where local state is kept.

        Args:
            config (Config): The client's settings.
        """
        self._config = config
        self._spool = Spool(config.home / "spool.jsonl")

    def post(self, path: str, body: Json, timeout: float | None = None) -> Json:
        """Post JSON to the server and read the JSON answer.

        Args:
            path (str): The route, such as /judge.
            body (Json): What to send.
            timeout (float | None): Seconds to wait; the verdict timeout
                when None.

        Returns:
            Json: The answer.

        Raises:
            OSError: When the server cannot be reached or answers badly.
            ValueError: When the answer is not JSON.
        """
        headers = {"Content-Type": "application/json"}
        if self._config.token:
            headers["Authorization"] = "Bearer " + self._config.token
        request = urllib.request.Request(
            self._config.url + path, data=json.dumps(body).encode(),
            headers=headers)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(request, timeout=timeout
                         or self._config.timeout_s) as reply:
            answer: Json = json.load(reply)
        return answer

    def judge(self, call: AgentCall) -> Verdict | None:
        """Ask the server for a verdict on a call about to run.

        Args:
            call (AgentCall): The call.

        Returns:
            Verdict | None: The verdict, or None when the server could not
                be reached (the call is then spooled).
        """
        body = {
            "tool": call.tool, "input": call.input,
            "user": getpass.getuser(), "cwd": call.cwd,
            "session": call.session, "tool_use": call.tool_use,
            "project": call.project, "project_dir": call.project_dir,
            "profile": caller_profile(self._config.home / "sudo.json")}
        try:
            answer = self.post("/judge", body)
        except (OSError, ValueError) as error:
            self._spool.add(call, str(error))
            return None
        self._spool.flush(lambda rec: self.post("/report", rec,
                                                REPORT_TIMEOUT_S))
        return Verdict(
            decision=answer["decision"], reason=answer.get("reason", ""),
            call=answer.get("call", ""), notices=answer.get("notices", []))

    def prepare(self, call: AgentCall) -> None:
        """Ask the server to get the project's practice copy ready. Never
        blocks anything.

        Args:
            call (AgentCall): Where the session opened.

        Returns:
            None.
        """
        try:
            self.post("/prepare", {"cwd": call.cwd,
                                   "project_dir": call.project_dir},
                      REPORT_TIMEOUT_S)
        except (OSError, ValueError):
            pass

    def report(self, stage: str, call: AgentCall, failed: bool = False,
               result: str = "") -> list[str]:
        """Tell the server what the agent did. Never blocks anything.

        Args:
            stage (str): prompted (a person was asked) or executed.
            call (AgentCall): The call.
            failed (bool): Whether the call ran and failed.
            result (str): What a web call gave the agent, to be checked.

        Returns:
            list[str]: Warnings from the server; empty if it has none or
                cannot be reached.
        """
        # a result is checked while the agent waits, so give it the time a
        # verdict gets
        wait = None if result else REPORT_TIMEOUT_S
        try:
            answer = self.post("/report", {
                "stage": stage, "tool": call.tool, "input": call.input,
                "session": call.session, "tool_use": call.tool_use,
                "cwd": call.cwd, "mode": call.mode,
                "project": call.project,
                "failed": failed, "result": result}, wait)
        except (OSError, ValueError):
            return []
        notices: list[str] = answer.get("notices", [])
        return notices
